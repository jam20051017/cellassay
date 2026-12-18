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
    """已停用（保留函数名以便外部脚本调用时不报错），返回 0。

    历史上这里按「图面积的 0.02%」推一个 Size 下限来剔除细胞间隙碎块。
    ImageJ 没有这个规则，它只是为了让参考数字对上而拟合出来的经验值，
    属于隐藏参数，已移除。要过滤碎块请在界面「Size 下限」里显式填写。
    """
    return 0.0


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


def _threshold_plan(assay: str, files: list[str], fixed: int, method: str,
                    delta: float = 0.0, manual: dict[str, int] | None = None):
    """返回 {文件名: (阈值, 来源)}；阈值 -1 表示交给 ImageJ 自动阈值。

    优先级只有三层，没有第四层：
      1. 本图手动阈值（界面上逐图试算后指定，可见）
      2. 整批手动阈值（界面「固定阈值」填 0-255）
      3. ImageJ AutoThresholder（-1，默认）

    这里不再读 ij/thresholds.json 的历史标定表：那张表是早期为了把参考数字
    凑一致而逐图拟合出来的，用它等于跳过 ImageJ 的算法，属于假一致。
    """
    names = [os.path.basename(f) for f in files]
    manual = manual or {}

    def adj(t: int) -> int:
        if t is None or t < 0:
            return t
        return int(max(0, min(255, t + delta)))

    plan = {}
    for n in names:
        if n in manual:
            plan[n] = (adj(int(manual[n])), "手动·本图")
        elif fixed is not None and fixed >= 0:
            plan[n] = (adj(fixed), "手动·整批")
        else:
            plan[n] = (-1, f"ImageJ 自动({method})")
    return plan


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


def _steps_for(assay: str, p: AssayParams, min_px: float, scale: float,
               max_px: float | None = None) -> list[str]:
    s = ["Image > Type > 8-bit（convertToByte）"]
    if p.bg_radius > 0:
        s.append(f"Process > Subtract Background（rolling ball radius = {p.bg_radius}）")
    if p.sigma > 0:
        s.append(f"Process > Filters > Gaussian Blur（sigma = {p.sigma}）")
    if p.median_radius > 0:
        s.append(f"Process > Filters > Median（radius = {p.median_radius}）")
    s = [x for x in s if x]
    size_txt = f"size {min_px:.0f}-{'Infinity' if not max_px else format(max_px, '.0f')} px²"
    if assay == "scratch":
        s.append("Image > Adjust > Threshold（AutoThresholder 或手动阈值，dark objects）")
        s.append(f"Analyze > Analyze Particles（{size_txt}，只留主划痕带；不做分水岭）")
    else:
        s.append("Image > Adjust > Threshold（AutoThresholder 或手动阈值，dark objects）")
        if p.watershed:
            s.append("Process > Binary > Watershed（EDM.toWatershed，拆分粘连对象）")
        if p.fill_holes:
            s.append("Process > Binary > Fill Holes（填孔洞）")
        s.append(f"Analyze > Analyze Particles（{size_txt}，"
                 f"circularity {p.min_circ}-{p.max_circ}，Exclude on edges={p.exclude_edges}）")
    s.append(f"物理单位换算：scale = {scale:g} μm/px，面积 = 像素面积 × scale²")
    s.append("叠加图与逐对象数据均由 ImageJ ParticleAnalyzer 输出，与表格数字同源")
    return s


def run_batch(files: list[str], assay: str, params: AssayParams,
              work_dir: str, progress=None, engine: str = "imagej",
              threshold_method: str = "Default", fixed_threshold: int = -1,
              manual_thresholds: dict[str, int] | None = None) -> dict:
    if not ij.available():
        raise RuntimeError("ImageJ 未就绪：请确认 ij/ij.jar 与 java 可用（scripts/setup_imagej.py）")

    os.makedirs(work_dir, exist_ok=True)
    thumb_dir = os.path.join(work_dir, "thumbs")
    os.makedirs(thumb_dir, exist_ok=True)

    plan = _threshold_plan(assay, files, fixed_threshold, threshold_method,
                           params.threshold_delta, manual_thresholds)
    scale0 = _scale_for(assay, files[0], params) if files else 1.0

    def px_min(scale: float) -> float:
        if params.min_area_px > 0:
            return float(params.min_area_px)
        if params.min_area_um2 > 0:
            return float(params.min_area_um2) / scale ** 2
        return 0.0

    def px_max(scale: float) -> float | None:
        if params.max_area_px > 0:
            return float(params.max_area_px)
        if params.max_area_um2 > 0:
            return float(params.max_area_um2) / scale ** 2
        return None

    rows: list[dict] = []
    steps: list[str] = []
    # 同阈值、同尺度的图合并成一次 ImageJ 调用
    batches: dict[tuple, list[str]] = {}
    for f in files:
        name = os.path.basename(f)
        scale = _scale_for(assay, f, params)
        # Size 只来自界面（px² 优先，其次 μm²），不再有逐图覆盖
        min_px = px_min(scale)
        max_px = px_max(scale)
        ex = False if assay == "scratch" else params.exclude_edges
        watershed = False if assay == "scratch" else bool(params.watershed)
        key = (plan[name][0], round(scale, 8), round(min_px, 4),
               round(max_px, 4) if max_px else 0.0, bool(ex), bool(watershed))
        batches.setdefault(key, []).append(f)

    for (tval, scale, min_px, max_px, ex, watershed), group in sorted(
            batches.items(), key=lambda kv: str(kv[0])):
        min_size_run = min_px
        max_size_run = max_px or None
        res = ij.analyze(
            group, work_dir, method=threshold_method, fixed=tval,
            dark=params.dark_objects,
            watershed=watershed,
            exclude=ex,
            min_size=min_size_run,
            max_size=max_size_run,
            min_circ=params.min_circ, max_circ=params.max_circ,
            blur=params.sigma if params.sigma > 0 else 0.0,
            median=params.median_radius,
            bg=params.bg_radius,
            holes=params.fill_holes,
            delta=int(params.threshold_delta or 0),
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
                steps = _steps_for(assay, params, min_size_run, scale, max_size_run)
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
