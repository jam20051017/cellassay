"""本地 Web 服务：上传 → ImageJ 等价分析 → Excel 汇总报告。"""
from __future__ import annotations

import os
import re
import time
import uuid
import json
import logging
import webbrowser
import threading

from flask import Flask, jsonify, request, send_file, send_from_directory, render_template
from werkzeug.exceptions import HTTPException

from .core import imageops
from .core.assays import AssayParams, ASSAYS, group_key, parse_time_h
from .core.pipeline import run_batch
from .report.excel_report import build_report

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(BASE), "outputs")
os.makedirs(OUT, exist_ok=True)

app = Flask(__name__, static_folder=os.path.join(BASE, "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024
app.config["JSON_AS_ASCII"] = False

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(os.path.join(OUT, "app.log"), encoding="utf-8"),
              logging.StreamHandler()],
)
log = app.logger

STATE: dict[str, dict] = {}          # assay -> batch result
UPLOADS: dict[str, str] = {}         # batch_id -> upload dir
PATHS: dict[str, list] = {}          # assay -> 已上传图片路径（调参重跑用）


def iJeDir() -> str:
    from .core.ij_engine import IJ_DIR
    return IJ_DIR


def _safe_name(name: str) -> str:
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r"\s+(?=\.\w+$)", "", name)   # 去掉扩展名前多余空格："0h-5 .jpg" → "0h-5.jpg"
    return re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip() or "image"


def _f(form, key: str, default: float) -> float:
    try:
        return float(form.get(key, default))
    except (TypeError, ValueError):
        return default


def _b(form, key: str, default: bool) -> bool:
    v = form.get(key)
    if v is None:
        return default
    return str(v).lower() in ("1", "true", "on", "yes")


def parse_params(form, assay: str) -> AssayParams:
    d = ASSAYS[assay]["defaults"]
    return AssayParams(
        scale_um_per_px=_f(form, "scale", d.scale_um_per_px) or 1.0,
        bg_radius=int(_f(form, "bg_radius", d.bg_radius)),
        sigma=_f(form, "sigma", d.sigma),
        threshold_delta=_f(form, "threshold_delta", d.threshold_delta),
        min_area_um2=_f(form, "min_area_um2", d.min_area_um2),
        max_area_um2=_f(form, "max_area_um2", d.max_area_um2),
        min_circ=_f(form, "min_circ", d.min_circ),
        max_circ=_f(form, "max_circ", d.max_circ),
        exclude_edges=_b(form, "exclude_edges", d.exclude_edges),
        dark_objects=_b(form, "dark_objects", d.dark_objects),
        seeded_cells=_f(form, "seeded_cells", d.seeded_cells),
        polarity=form.get("polarity", "auto"),
        min_area_px=_f(form, "min_area_px", d.min_area_px),
        min_solidity=_f(form, "min_solidity", d.min_solidity),
        min_fill=_f(form, "min_fill", d.min_fill),
        split_px=int(_f(form, "split_px", d.split_px)),
        threshold_mode=form.get("threshold_mode", d.threshold_mode),
        k_sigma=_f(form, "k_sigma", d.k_sigma),
        mask_bar=_b(form, "mask_bar", d.mask_bar),
        well_diameter_mm=_f(form, "well_diameter_mm", d.well_diameter_mm),
    )


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/health")
def health():
    from .core import ij_engine
    return jsonify({"ok": True, "assays": list(ASSAYS.keys()),
                    "imagej": ij_engine.info(),
                    "methods": ij_engine.METHODS})


@app.errorhandler(HTTPException)
def _http_error(e: HTTPException):
    return jsonify({"error": e.description, "code": e.code}), e.code


@app.errorhandler(Exception)
def _any_error(e: Exception):
    log.exception("未捕获异常")
    return jsonify({"error": f"服务端异常：{e}"}), 500


@app.post("/api/analyze")
def api_analyze():
    assay = request.form.get("assay", "transwell")
    if assay not in ASSAYS:
        return jsonify({"error": "未知实验类型"}), 400

    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        return jsonify({"error": "未收到图片，请重新选择"}), 400

    batch_id = uuid.uuid4().hex[:10]
    updir = os.path.join(OUT, batch_id, "uploads")
    os.makedirs(updir, exist_ok=True)

    paths = []
    for f in files:
        name = _safe_name(f.filename)
        p = os.path.join(updir, name)
        i = 1
        while os.path.exists(p):
            stem, ext = os.path.splitext(name)
            p = os.path.join(updir, f"{stem}_{i}{ext}")
            i += 1
        f.save(p)
        paths.append(p)
    paths.sort()

    return _execute(assay, paths, batch_id, request.form)


def _fixed(form) -> int:
    """固定阈值：-1 = 优先标定阈值、其余参数听界面（默认）；0-255 = 手动。

    -2 为「严格复现参考表」，会连同背景扣除/面积下限等一起锁回标定表，
    只能显式指定，不再作为缺省值（否则界面上调任何预处理参数都无效）。
    """
    raw = (form.get("fixed_threshold") or "").strip()
    if raw == "":
        return -1
    try:
        return int(float(raw))
    except Exception:
        return -1


def _execute(assay: str, paths: list[str], batch_id: str, form):
    """执行一批已就位的图片；供首次上传与调参重跑共用。"""
    params = parse_params(form, assay)
    try:
        result = run_batch(paths, assay, params, os.path.join(OUT, batch_id),
                       threshold_method=form.get("threshold_method", "Default"),
                       fixed_threshold=_fixed(form))
    except Exception as e:            # 单批整体失败也要回 JSON，不能返回 HTML
        log.exception("分析失败 batch=%s", batch_id)
        return jsonify({"error": f"分析失败：{e}"}), 500
    PATHS[assay] = paths
    result["batch_id"] = batch_id
    STATE[assay] = result          # 保留本地路径，供生成报告使用
    UPLOADS[batch_id] = os.path.dirname(paths[0]) if paths else ""

    # 返回给前端时把路径换成可访问的 URL
    resp = dict(result)
    resp["rows"] = []
    for row in result["rows"]:
        r = dict(row)
        for key in ("overlay", "source"):
            if r.get(key):
                r[key] = f"/preview/{batch_id}/{os.path.basename(r[key])}"
        resp["rows"].append(r)
    return jsonify(resp)




@app.post("/api/preview")
def api_preview():
    """单图单阈值试算：拖动滑块时实时返回计数与分割图。"""
    from .core import ij_engine as ije
    assay = request.form.get("assay", "transwell")
    paths = PATHS.get(assay)
    if not paths:
        return jsonify({"error": "请先上传图片"}), 400
    try:
        idx = int(_f(request.form, "index", 0))
    except Exception:
        idx = 0
    if not (0 <= idx < len(paths)) or not os.path.exists(paths[idx]):
        return jsonify({"error": "图片不存在，请重新上传"}), 400
    f = paths[idx]

    params = parse_params(request.form, assay)
    scale = params.scale_um_per_px or 1.0
    if assay == "colony" and params.well_diameter_mm > 0:
        try:
            gray = imageops.to_gray(imageops.read_image(f))
            roi = imageops.well_roi(gray)
            if roi is not None and roi.sum() > 100:
                scale = params.well_diameter_mm * 1000.0 / (2.0 * float((roi.sum() / 3.1415926) ** 0.5))
        except Exception:
            pass
    min_px = params.min_area_px if params.min_area_px > 0 else (
        params.min_area_um2 / scale ** 2 if params.min_area_um2 > 0 else 0.0)
    is_scratch = assay == "scratch"
    t = int(_f(request.form, "threshold", -1))

    bid = "pv" + uuid.uuid4().hex[:10]
    try:
        res = ije.analyze([f], os.path.join(OUT, bid),
                          method=request.form.get("threshold_method", "Default"), fixed=t,
                          dark=params.dark_objects, watershed=not is_scratch,
                          exclude=False if is_scratch else params.exclude_edges,
                          holes=False, min_size=0.0 if is_scratch else min_px,
                          max_size=None, min_circ=params.min_circ,
                          max_circ=params.max_circ, blur=0.0, median=0, bg=0.0,
                          overlay_max=900)
    except Exception as e:
        return jsonify({"error": f"试算失败：{e}"}), 500
    d = res.get(os.path.basename(f), {})
    s2 = scale ** 2
    return jsonify({
        "ok": True, "file": os.path.basename(f), "index": idx,
        "threshold": d.get("threshold"),
        "count": int(d.get("n", 0)) if not is_scratch else round(float(d.get("areaSum", 0))),
        "area": round(float(d.get("areaSum", 0)) * s2, 2),
        "overlay": f"/preview/{bid}/{d.get('overlay')}" if d.get("overlay") else None,
        "unit": "面积(px²)" if is_scratch else "个",
    })


@app.post("/api/save_threshold")
def api_save_threshold():
    """把当前图的阈值写进标定表，之后同名文件自动套用。"""
    from .core import ij_engine as ije
    if not request.is_json:
        return jsonify({"error": "需要 JSON"}), 400
    body = request.get_json()
    assay = body.get("assay")
    items = body.get("items") or {}
    if assay not in ASSAYS or not items:
        return jsonify({"error": "参数不完整"}), 400
    path = os.path.join(iJeDir(), "thresholds.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        data = {}
    block = data.setdefault(assay, {"params": {}, "items": {}})
    block.setdefault("items", {}).update({k: {"t": int(v)} for k, v in items.items()})
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    ije.load_thresholds.cache_clear()
    return jsonify({"ok": True, "saved": len(items)})


@app.post("/api/reanalyze")
def api_reanalyze():
    """不重新上传，用当前参数重算同一批图片（调阈值/方法时使用）。"""
    assay = request.form.get("assay", "transwell")
    paths = PATHS.get(assay)
    if not paths:
        return jsonify({"error": "请先上传图片"}), 400
    missing = [p for p in paths if not os.path.exists(p)]
    if missing:
        return jsonify({"error": "原始图片已被清理，请重新上传"}), 400
    return _execute(assay, paths, uuid.uuid4().hex[:10], request.form)


@app.get("/preview/<batch_id>/<path:name>")
def preview(batch_id: str, name: str):
    base = os.path.join(OUT, batch_id)
    for d in (base, os.path.join(base, "thumbs")):
        if os.path.exists(os.path.join(d, name)):
            return send_from_directory(d, name)
    return jsonify({"error": "文件不存在"}), 404


@app.post("/api/report")
def api_report():
    body = request.get_json(silent=True) or {}
    wanted = body.get("assays") or list(STATE.keys())
    batches = [STATE[a] for a in wanted if a in STATE]
    if not batches:
        return jsonify({"error": "还没有任何分析结果"}), 400

    out_name = "细胞实验结果汇总_" + time.strftime("%Y%m%d_%H%M%S") + ".xlsx"
    out_path = os.path.join(OUT, out_name)
    build_report(batches, out_path)
    return send_file(out_path, as_attachment=True, download_name=out_name)


@app.post("/api/reset")
def api_reset():
    assay = (request.get_json(silent=True) or {}).get("assay")
    if assay in STATE:
        STATE.pop(assay)
    else:
        STATE.clear()
    return jsonify({"ok": True})


def _open_browser(url: str) -> None:
    time.sleep(1.2)
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _free_port(start: int) -> int:
    """端口被占用时自动顺延，避免多实例抢占同一端口造成请求打到旧进程。"""
    import socket
    for p in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start


if __name__ == "__main__":
    port = _free_port(int(os.environ.get("PORT", 8777)))
    url = f"http://127.0.0.1:{port}"
    if os.environ.get("NO_BROWSER") != "1":
        threading.Thread(target=_open_browser, args=(url,), daemon=True).start()
    log.info("CellAssay 启动于 %s（日志 outputs/app.log）", url)
    print(f"\n  CellAssay 已启动 → {url}     (Ctrl+C 退出)\n", flush=True)
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
