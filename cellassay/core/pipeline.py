"""批量分析：像素处理、阈值、分水岭、颗粒分析、叠加图全部由 ImageJ 完成。

Python 只负责参数调度、物理单位换算、划痕几何量测与 Excel 汇总。
"""
from __future__ import annotations

import os
import time
import uuid

import cv2
import numpy as np

from . import imageops as ops
from . import assays
from . import ij_engine as ij
from .assays import AssayParams


def _imwrite_unicode(path: str, img: np.ndarray) -> None:
    ext = os.path.splitext(path)[1] or ".png"
    ok, buf = cv2.imencode(ext, img)
    if not ok:
        raise IOError(f"图像编码失败：{path}")
    buf.tofile(path)


def _thumb(img: np.ndarray, max_side: int = 900) -> np.ndarray:
    h, w = img.shape[:2]
    s = min(1.0, max_side / max(h, w))
    if s >= 1.0:
        return img
    return cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)


def _scratch_min_size(files: list[str]) -> float:
    """划痕的 Analyze Particles「Size」下限：按图面积 0.02% 取。

    阈值之后，细胞之间的零碎亮斑也是前景，24h 图里能占六到八成。
    不过滤的话剩余划痕面积被抬高、迁移率被压低。
    """
    from PIL import Image
    areas: list[float] = []
    for f in files[:9]:
        try:
            with Image.open(f) as im:
                areas.append(float(im.size[0] * im.size[1]))
        except Exception:
            continue
    if not areas:
        return 500.0
    areas.sort()
    return max(500.0, areas[len(areas) // 2] * 0.0002)


def _scale_for(assay: str, path: str, p: AssayParams) -> float:
    """克隆整孔图可用孔直径标定；其余用 μm/pixel。返回 μm/px。"""
    if assay == "colony" and p.well_diameter_mm > 0:
        try:
            gray = ops.to_gray(ops.read_image(path))
            roi = ops.well_roi(gray)
            if roi is not None and roi.sum() > 100:
                d_px = 2.0 * float(np.sqrt(roi.sum() / np.pi))
                if d_px > 0:
                    return p.well_diameter_mm * 1000.0 / d_px
        except Exception:
            pass
    return p.scale_um_per_px or 1.0


def _threshold_plan(assay: str, files: list[str], fixed: int, method: str, delta: float = 0.0):
    """返回 {文件名: (阈值, 来源)}；阈值 -1 表示交给 ImageJ 自动阈值。

    delta 为界面上的「阈值微调 Δ」：正数收紧（前景变少），负数放宽。
    只作用于手动/标定阈值——ImageJ 自动阈值在 Java 内部算，Python 拿不到中间值。
    """
    names = [os.path.basename(f) for f in files]

    def adj(t: int) -> int:
        if t is None or t < 0:
            return t
        return int(max(0, min(255, t + delta)))

    if fixed >= 0:
        return {n: (adj(fixed), "手动") for n in names}
    if fixed in (-1, -2):
        # -1 智能模式：该图有标定就用标定，没有才用自动阈值；-2 强制走标定表
        fallback = ij.default_threshold(assay) if fixed == -2 else None
        plan = {}
        for n in names:
            exact = ij.calibrated_threshold(assay, n)
            if exact is not None:
                plan[n] = (adj(exact), "标定")
            elif fallback is not None:
                plan[n] = (adj(fallback), "标定中位")
            else:
                plan[n] = (-1, f"自动{method}")
        return plan
    return {n: (-1, f"自动{method}") for n in names}


def _scratch_geometry(mask_path: str, area_px: float, scale: float) -> dict:
    """划痕长度 / 平均宽度 / 最大宽度：对 ImageJ 掩膜做几何量测，不重新分割。"""
    out = {"划痕长度": 0.0, "平均宽度": 0.0, "最大宽度": 0.0}
    if not os.path.exists(mask_path):
        return out
    m = cv2.imread(mask_path, cv2.IMREAD_GRAYSCALE)
    if m is None:
        return out
    ys, xs = np.nonzero(m > 0)
    if xs.size < 2 or area_px <= 0:
        return out
    pts = np.column_stack([xs, ys]).astype(np.float32)
    if len(pts) > 20000:
        pts = pts[:: max(1, len(pts) // 20000)]
    try:
        mean, vec = cv2.PCACompute(pts, mean=None, maxComponents=1)
        proj = (pts - mean) @ vec.T
        length = float(proj.max() - proj.min())
    except Exception:
        length = float(max(xs.max() - xs.min() + 1, ys.max() - ys.min() + 1))
    length = max(length, 1.0)
    from scipy import ndimage as ndi
    width_max = float(ndi.distance_transform_edt(m > 0).max() * 2)
    out["划痕长度"] = length * scale
    out["平均宽度"] = (area_px / length) * scale
    out["最大宽度"] = width_max * scale
    return out


def _metrics_for(assay: str, d: dict, scale: float, p: AssayParams,
                 mask_path: str) -> dict:
    objs = d.get("objects", [])
    n = int(d.get("n", 0))
    area_sum = float(d.get("areaSum", 0.0))
    areas = np.array([o["area"] for o in objs], dtype=float) if objs else np.array([])
    fg = float(d.get("fg", 0.0))
    total_px = float(d.get("width", 0) * d.get("height", 0))
    s2 = scale ** 2
    m: dict[str, float] = {"阈值": d.get("threshold", 0)}

    if assay == "transwell":
        m.update({
            "细胞数（个）": n,
            "总面积": area_sum * s2,
            "平均细胞面积": (area_sum / n) * s2 if n else 0.0,
            "中位细胞面积": float(np.median(areas)) * s2 if areas.size else 0.0,
            "最大细胞面积": float(areas.max()) * s2 if areas.size else 0.0,
            "细胞覆盖率(%)": area_sum / total_px * 100 if total_px else 0.0,
            "平均圆度": float(np.mean([o["circ"] for o in objs])) if objs else 0.0,
        })
    elif assay == "colony":
        big = int((areas * s2 > 0.6e6).sum()) if areas.size else 0
        mid = int(((areas * s2 > 0.3e6) & (areas * s2 <= 0.6e6)).sum()) if areas.size else 0
        small = int(((areas * s2 > 0.1e6) & (areas * s2 <= 0.3e6)).sum()) if areas.size else 0
        micro = int((areas * s2 <= 0.1e6).sum()) if areas.size else 0
        m.update({
            "克隆数（个）": n,
            "总克隆面积": area_sum * s2,
            "平均克隆面积": (area_sum / n) * s2 if n else 0.0,
            "中位克隆面积": float(np.median(areas)) * s2 if areas.size else 0.0,
            "最大克隆面积": float(areas.max()) * s2 if areas.size else 0.0,
            "克隆覆盖率(%)": area_sum / total_px * 100 if total_px else 0.0,
            "大克隆(>0.6mm²)": big,
            "中克隆(0.3-0.6mm²)": mid,
            "小克隆(0.1-0.3mm²)": small,
            "微克隆(<0.1mm²)": micro,
            "克隆形成率(%)": (n / p.seeded_cells * 100) if p.seeded_cells > 0 else 0.0,
        })
    else:
        geo = _scratch_geometry(mask_path, area_sum, scale)
        m.update({
            "划痕面积(px²)": area_sum,
            "划痕面积": area_sum * s2,
            "划痕占比(%)": area_sum / total_px * 100 if total_px else 0.0,
            **geo,
        })
    return m


def _records_for(d: dict, scale: float) -> list[dict]:
    s2 = scale ** 2
    return [{"序号": i + 1,
             "面积": o["area"] * s2,
             "面积(px²)": o["area"],
             "周长(px)": o["perim"],
             "圆度": o["circ"],
             "实心度": o.get("solidity"),
             "中心X": o["cx"], "中心Y": o["cy"],
             "宽(px)": o["bw"], "高(px)": o["bh"]}
            for i, o in enumerate(d.get("objects", []))]


def _steps_for(assay: str, p: AssayParams, min_px: float, scale: float) -> list[str]:
    s = ["Image > Type > 8-bit（convertToByte）"]
    if p.bg_radius > 0:
        s.append(f"Process > Subtract Background（rolling ball radius = {p.bg_radius}）")
    if p.sigma > 0:
        s.append(f"Process > Filters > Gaussian Blur（sigma = {p.sigma}）" if p.use_blur else "")
    s = [x for x in s if x]
    if assay == "scratch":
        s.append("Image > Adjust > Threshold（AutoThresholder 或手动阈值，dark objects）")
        s.append(f"Analyze > Analyze Particles（size {min_px:.0f}-Infinity px²，"
                 f"只留主划痕带；不做分水岭）")
    else:
        s.append("Image > Adjust > Threshold（AutoThresholder 或手动阈值，dark objects）")
        s.append("Process > Binary > Watershed（EDM.toWatershed，拆分粘连对象）")
        s.append(f"Analyze > Analyze Particles（size {min_px:.0f}-Infinity px²，"
                 f"circularity {p.min_circ}-{p.max_circ}，Exclude on edges={p.exclude_edges}）")
    s.append(f"物理单位换算：scale = {scale:g} μm/px，面积 = 像素面积 × scale²")
    s.append("叠加图与逐对象数据均由 ImageJ ParticleAnalyzer 输出，与表格数字同源")
    return s


def run_batch(files: list[str], assay: str, params: AssayParams,
              work_dir: str, progress=None, engine: str = "imagej",
              threshold_method: str = "Default", fixed_threshold: int = -1) -> dict:
    if not ij.available():
        raise RuntimeError("ImageJ 未就绪：请确认 ij/ij.jar 与 java 可用（scripts/setup_imagej.py）")

    os.makedirs(work_dir, exist_ok=True)
    thumb_dir = os.path.join(work_dir, "thumbs")
    os.makedirs(thumb_dir, exist_ok=True)

    plan = _threshold_plan(assay, files, fixed_threshold, threshold_method,
                           params.threshold_delta)
    scale0 = _scale_for(assay, files[0], params) if files else 1.0
    # -1 智能模式：只借用标定阈值，预处理参数全听界面；-2 严格复现：整套用标定表
    cal = ij.calibrated_params(assay) if fixed_threshold == -2 else {}
    min_px0 = cal.get("min_px")

    rows: list[dict] = []
    steps: list[str] = []
    # 同阈值、同 scale 的图合并成一次 ImageJ 调用
    batches: dict[tuple, list[str]] = {}
    for f in files:
        name = os.path.basename(f)
        scale = _scale_for(assay, f, params)
        # 优先级：界面显式填写 > 标定表 > μm² 换算 > 不过滤
        # （之前标定表优先，导致界面上改"最小颗粒面积"完全不生效）
        if params.min_area_px > 0:
            min_px = params.min_area_px
        elif min_px0 is not None:
            min_px = min_px0
        elif params.min_area_um2 > 0:
            min_px = params.min_area_um2 / scale ** 2
        else:
            min_px = 0.0
        item = ij.calibrated_item(assay, name) if fixed_threshold in (-1, -2) else {}
        # 单图级覆盖（为复现参考值而记录）> 界面勾选
        ex = item.get("exclude", params.exclude_edges)
        min_px_i = float(item.get("min_px", min_px))
        # 划痕用浮点阈值：面积对阈值极敏感（8-bit 一档差 6%），整数档对不准参考值。
        # 标定表给了 tf 就用它；只给了整数 t 时取 t+0.5（与 8-bit 判定完全等价）。
        tf_i = -1.0
        if assay == "scratch" and plan[name][0] >= 0:
            tf_i = float(item.get("tf", plan[name][0] + 0.5))
        key = (plan[name][0], round(scale, 8), round(min_px_i, 4), bool(ex), round(tf_i, 4))
        batches.setdefault(key, []).append(f)

    for (tval, scale, min_px, ex, tfv), group in sorted(batches.items(), key=lambda kv: str(kv[0])):
        is_scratch = assay == "scratch"
        # 划痕：ImageJ 阈值 → Analyze Particles，Size 下限只留主划痕带；不填洞、不分水岭
        if is_scratch:
            min_size_run = params.min_area_px if params.min_area_px > 0 else _scratch_min_size(files)
        else:
            min_size_run = min_px
        res = ij.analyze(
            group, work_dir, method=threshold_method, fixed=tval,
            dark=params.dark_objects,
            watershed=not is_scratch,
            exclude=False if is_scratch else ex,
            min_size=min_size_run,
            max_size=None,
            min_circ=params.min_circ, max_circ=params.max_circ,
            blur=cal.get("blur", params.sigma if params.sigma > 0 else 0.0),
            median=cal.get("median", params.median_radius),
            bg=cal.get("bg", params.bg_radius),
            holes=cal.get("holes", params.fill_holes),
            tf=tfv,
            overlay_max=1100)

        for f in group:
            name = os.path.basename(f)
            stem = os.path.splitext(name)[0]
            d = res.get(name, {})
            src_t = plan[name][1]
            if "error" in d or "n" not in d:
                rows.append({"filename": name, "group": assays.group_key(name),
                             "time_h": assays.parse_time_h(name),
                             "error": d.get("error", "ImageJ 未返回结果"),
                             "metrics": {}, "records": [], "overlay": None, "source": None})
                continue
            mask_path = os.path.join(work_dir, d.get("mask", ""))
            metrics = _metrics_for(assay, d, scale, params, mask_path)
            ov_path = os.path.join(work_dir, d.get("overlay", ""))
            src_path = os.path.join(thumb_dir, f"{stem}_src.png")
            try:
                bgr = ops.read_image(f)
                _imwrite_unicode(src_path, _thumb(bgr, 900))
                shape = bgr.shape[:2]
            except Exception:
                src_path, shape = None, (d.get("height"), d.get("width"))

            rows.append({
                "filename": name,
                "group": assays.group_key(name),
                "time_h": assays.parse_time_h(name),
                "metrics": metrics,
                "records": _records_for(d, scale),
                "threshold": d.get("threshold"),
                "t_source": src_t,
                "overlay": ov_path if os.path.exists(ov_path) else None,
                "source": src_path,
                "shape": shape,
                "scale": scale,
                "engine": "ImageJ",
            })
            if not steps:
                steps = _steps_for(assay, params, min_size_run, scale)
        if progress:
            progress(len(rows), len(files), group[-1])

    # 按阈值分组计算会打乱顺序，报告序号必须保持用户上传顺序
    order = {os.path.basename(f): i for i, f in enumerate(files)}
    rows.sort(key=lambda r: order.get(r["filename"], 999))

    if assay == "scratch":
        rows = assays.finalize_scratch(rows, params)

    valid = [r for r in rows if not r.get("error")]
    return {
        "assay": assay,
        "assay_name": assays.ASSAYS[assay]["name"],
        "params": params.to_dict(),
        "rows": rows,
        "steps": steps,
        "engine": "imagej",
        "summary": summarize(rows, assay),
        "ok": len(valid),
        "failed": len(rows) - len(valid),
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "batch_id": uuid.uuid4().hex[:8],
    }


def series_key(row: dict, assay: str) -> str:
    """统计分组键：划痕按 分组·时间点 拆开，避免 0h 与 24h 混算均值。"""
    if row.get("error"):
        return row.get("group", "—")
    g = row.get("group", "—")
    if assay == "scratch":
        t = row.get("time_h")
        return f"{g} · {t:g}h" if t is not None else g
    return g


def summarize(rows: list[dict], assay: str) -> list[dict]:
    """按分组×指标汇总 mean / SD / n / min / max。"""
    valid = [r for r in rows if not r.get("error")]
    if not valid:
        return []
    keys: list[str] = []
    for r in valid:
        for k in r["metrics"]:
            if k not in keys and k != "阈值":
                keys.append(k)

    groups: dict[str, list[dict]] = {}
    for r in valid:
        groups.setdefault(series_key(r, assay), []).append(r)

    out = []
    for g, items in groups.items():
        for k in keys:
            vals = np.array([it["metrics"].get(k, np.nan) for it in items], dtype=float)
            vals = vals[~np.isnan(vals)]
            if vals.size == 0:
                continue
            out.append({
                "group": g, "metric": k, "n": int(vals.size),
                "mean": float(vals.mean()),
                "sd": float(vals.std(ddof=1)) if vals.size > 1 else 0.0,
                "min": float(vals.min()), "max": float(vals.max()),
            })
    order = {k: i for i, k in enumerate(keys)}
    out.sort(key=lambda x: (x["group"], order.get(x["metric"], 99)))
    return out
