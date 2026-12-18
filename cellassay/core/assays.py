"""三类细胞功能实验的图像定量：Transwell / 划痕愈合 / 克隆形成。

每个 analyze_* 函数严格按 ImageJ 面板操作顺序执行，并把步骤写入 steps，
报告中的"方法"章节即由这些步骤自动生成。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict, field, replace
from typing import Any

import numpy as np
import cv2
from scipy import ndimage as ndi

from . import imageops as ops


# ---------------------------------------------------------------- 参数
@dataclass
class AssayParams:
    scale_um_per_px: float = 1.0     # 1.0 表示未标定，面积单位退化为 px²
    bg_radius: int = 50              # Subtract Background rolling ball
    sigma: float = 1.0               # Gaussian Blur sigma
    min_area_px: float = 0.0        # 颗粒面积下限（px²，与 ImageJ size 参数同单位；>0 时优先）
    use_blur: bool = False           # 是否执行高斯（ImageJ 参考流程默认不做）
    median_radius: int = 0           # Median 滤波半径，0 = 不做
    fill_holes: bool = False         # Process > Binary > Fill Holes
    threshold_delta: float = 0.0     # Otsu 偏移，用于微调松紧
    min_area_um2: float = 20.0       # Analyze Particles 下限
    max_area_um2: float = 0.0        # 0 = Infinity
    max_area_px: float = 0.0        # 颗粒面积上限（px²）；>0 时优先于 μm²
    min_circ: float = 0.0
    max_circ: float = 1.0
    min_solidity: float = 0.0       # 剔除环形（滤膜孔）与碎片
    min_fill: float = 0.0           # 填充度下限：剔除中空的滤膜孔
    split_px: int = 5                # 分水岭种子抑制窗口半径
    watershed: bool = True           # Process > Binary > Watershed（拆分粘连对象）
    exclude_edges: bool = True
    dark_objects: bool = True        # 未勾选 "Dark background" 时的默认行为
    seeded_cells: float = 0.0        # 克隆形成率分母
    threshold_mode: str = "otsu"     # otsu（密集） / robust（稀疏低对比，用 中位数+kσ）
    k_sigma: float = 4.0             # robust 模式的 k
    cov_thr: float = 0.018           # 划痕：细胞边缘覆盖率阈值（低于此视为无细胞）
    polarity: str = "auto"           # 仅划痕：auto / bright / dark
    mask_bar: bool = True            # 自动屏蔽右下角比例尺
    well_diameter_mm: float = 0.0    # 克隆：整孔拍摄时用孔直径标定（mm）

    @property
    def calibrated(self) -> bool:
        return self.scale_um_per_px not in (None, 0, 1.0)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _area_to_um2(area_px: float, scale: float) -> float:
    return float(area_px) * float(scale) ** 2


def _px_from_um2(area_um2: float, scale: float) -> float:
    return float(area_um2) / (float(scale) ** 2)


# ---------------------------------------------------------------- 通用分割
def robust_threshold(flat: np.ndarray, k: float = 4.0, delta: float = 0.0,
                     roi: np.ndarray | None = None) -> tuple[int, float, float]:
    """稀疏目标的阈值：背景中位数 + k×稳健标准差（Otsu 在目标占比 <1% 时会严重偏高）。"""
    vals = flat[roi > 0] if roi is not None else flat.ravel()
    med = float(np.median(vals))
    mad = float(np.median(np.abs(vals - med)))
    sigma = 1.4826 * max(mad, 0.5)
    return int(np.clip(round(med + k * sigma + delta), 1, 254)), med, sigma


def _segment(bgr: np.ndarray, p: AssayParams, roi: np.ndarray | None = None):
    gray = ops.to_gray(bgr)
    radius = p.bg_radius if p.bg_radius > 0 else int(np.clip(min(gray.shape[:2]) // 20, 32, 400))
    flat = ops.subtract_background(gray, radius, p.dark_objects)
    blur = ops.gaussian_blur(flat, p.sigma)
    if p.threshold_mode == "robust":
        thr, _med, _sig = robust_threshold(blur, p.k_sigma, p.threshold_delta, roi)
        mask = np.where(blur > thr, 255, 0).astype(np.uint8)
    else:
        mask, thr = ops.threshold_mask(blur, p.threshold_delta)
    labels = ops.watershed_split(mask, min_distance=max(1, p.split_px))
    return gray, flat, blur, mask, thr, labels


def _particle_filter(p: AssayParams):
    scale = p.scale_um_per_px
    min_area = _px_from_um2(p.min_area_um2, scale) if p.min_area_um2 > 0 else 0.0
    max_area = _px_from_um2(p.max_area_um2, scale) if p.max_area_um2 > 0 else float("inf")
    return min_area, max_area


# ---------------------------------------------------------------- 1. Transwell
TRANSWELL_DEFAULTS = AssayParams(bg_radius=0, sigma=0, min_area_um2=0, min_area_px=2200,
                                min_circ=0.0, min_solidity=0.0, min_fill=0.0,
                                split_px=8, watershed=True)


def _prep(bgr: np.ndarray, p: AssayParams, fill: int | None = None):
    """屏蔽比例尺后再做预处理。"""
    if p.mask_bar:
        box = ops.detect_scale_bar(bgr)
        if box is not None:
            g = ops.to_gray(bgr)
            bgr = ops.mask_region(bgr, box, 255 if fill is None else int(fill))
    return bgr


def analyze_transwell(bgr: np.ndarray, p: AssayParams) -> dict[str, Any]:
    bgr = _prep(bgr, p)
    gray, flat, blur, mask, thr, labels = _segment(bgr, p)
    min_area, max_area = _particle_filter(p)
    acc, rej = ops.analyze_particles(gray, labels, min_area=min_area, max_area=max_area,
                                     min_circ=p.min_circ, max_circ=p.max_circ,
                                     min_solidity=p.min_solidity,
                                     min_fill=p.min_fill,
                                     exclude_edges=p.exclude_edges)

    scale = p.scale_um_per_px
    areas_um2 = np.array([_area_to_um2(o["area_px"], scale) for o in acc]) if acc else np.array([])
    img_area = float(gray.shape[0] * gray.shape[1])
    covered = float(sum(o["area_px"] for o in acc))

    metrics = {
        "细胞数（个）": len(acc),
        "平均细胞面积": float(areas_um2.mean()) if acc else 0.0,
        "中位细胞面积": float(np.median(areas_um2)) if acc else 0.0,
        "细胞面积SD": float(areas_um2.std(ddof=1)) if len(areas_um2) > 1 else 0.0,
        "总面积": float(areas_um2.sum()),
        "细胞覆盖率(%)": covered / img_area * 100.0,
        "平均圆度": float(np.mean([o["circularity"] for o in acc])) if acc else 0.0,
        "边缘排除数": len([r for r in rej if r.get("reject") == "边缘对象"]),
        "小碎片排除数": len([r for r in rej if r.get("reject") == "面积超限"]),
        "阈值": thr,
    }
    records = [{"序号": i + 1,
                "面积": _area_to_um2(o["area_px"], scale),
                "周长": float(o["perimeter_px"]) * scale,
                "圆度": round(o["circularity"], 3),
                "X": round(o["centroid"][0], 1),
                "Y": round(o["centroid"][1], 1),
                "平均灰度": round(o["mean_intensity"], 1)}
               for i, o in enumerate(acc)]

    steps = [
        "Image > Type > 8-bit（灰度化，亮度公式 0.299R+0.587G+0.114B）",
        "屏蔽图像内嵌的比例尺与标注文字（否则红色标尺会被计为一个巨大颗粒）",
        f"Process > Subtract Background（rolling ball radius = {p.bg_radius} px）",
        f"Process > Filters > Gaussian Blur（sigma = {p.sigma}）",
        f"Image > Adjust > Threshold（Otsu，暗背景对象；实测阈值 T = {thr}）",
        f"Process > Binary > Watershed（EDM 分水岭拆分粘连细胞）",
        f"Analyze > Analyze Particles（size = {p.min_area_um2:g}–{'Infinity' if p.max_area_um2 == 0 else format(p.max_area_um2, 'g')} "
        f"{'μm²' if p.calibrated else 'px²'}, circularity = {p.min_circ:g}–{p.max_circ:g}, "
        f"{'勾选' if p.exclude_edges else '未勾选'} Exclude on edges）",
    ]
    return {"metrics": metrics, "records": records, "steps": steps,
            "threshold": thr, "overlay": ops.overlay_mask(bgr, labels, acc, rej),
            "mask": mask}


# ---------------------------------------------------------------- 2. 划痕愈合
SCRATCH_DEFAULTS = AssayParams(bg_radius=0, sigma=0, min_area_um2=0, min_circ=0.0,
                              watershed=False)

_TIME_RE = re.compile(r"(?:^|[_\-\s])t?(\d+(?:\.\d+)?)\s*h(?![a-zA-Z])", re.IGNORECASE)


def parse_time_h(filename: str) -> float | None:
    """从文件名解析时间点：xxx_0h / xxx-24h / xxx t48h。"""
    m = _TIME_RE.search(filename)
    if m:
        return float(m.group(1))
    # 退化写法：xxx_00 / xxx_24（末尾纯数字，且不太像日期）
    m = re.search(r"[_\-\s](\d{1,2})$", filename.rsplit(".", 1)[0])
    if m:
        return float(m.group(1))
    return None


def group_key(filename: str) -> str:
    stem = filename.rsplit(".", 1)[0]
    stem = _TIME_RE.sub("", stem)
    stem = re.sub(r"^[_\-\s]+|[_\-\s]+$", "", stem)
    return stem or "样本"


def _wound_component(mask: np.ndarray) -> np.ndarray:
    lbl, n = ndi.label(mask)
    if n == 0:
        return mask
    sizes = ndi.sum(mask, lbl, range(1, n + 1))
    best = int(np.argmax(sizes)) + 1
    out = (lbl == best).astype(np.uint8) * 255
    return ndi.binary_fill_holes(out / 255).astype(np.uint8) * 255


def _texture_std(gray: np.ndarray, win: int = 15) -> np.ndarray:
    """局部灰度标准差：无细胞区平滑（低值），细胞覆盖区纹理强（高值）。"""
    g = gray.astype(np.float32)
    w = max(3, int(win) | 1)
    mean = cv2.blur(g, (w, w))
    sq = cv2.blur(g * g, (w, w))
    return np.sqrt(np.maximum(sq - mean * mean, 0.0))


def _refine_wound(comp: np.ndarray, smooth: np.ndarray, win: int = 15) -> np.ndarray:
    """纹理窗口会把边界糊掉，用窗口邻域内的亮度阈值把边缘还原到全分辨率精度。"""
    if not (comp > 0).any():
        return comp
    roi = cv2.dilate(comp, _disk_kernel(win)) > 0
    inside = comp > 0
    ring = roi & ~inside
    if not ring.any():
        return comp
    mean_in = float(smooth[inside].mean())
    mean_out = float(smooth[ring].mean())
    t_local = (mean_in + mean_out) / 2.0      # 内外均值中点，比 ROI 内 Otsu 更稳
    local = (smooth > t_local) if mean_in >= mean_out else (smooth < t_local)
    cand = np.zeros_like(comp, np.uint8)
    cand[roi] = local[roi].astype(np.uint8) * 255
    refined = _wound_component(cand)
    a0 = float(inside.sum())
    a1 = float((refined > 0).sum())
    if a1 < 1 or not (0.5 * a0 <= a1 <= 1.8 * a0):   # 修正幅度异常则保留原候选
        return comp
    return refined


def _disk_kernel(r: int) -> np.ndarray:
    r = max(1, int(r))
    y, x = np.ogrid[-r:r + 1, -r:r + 1]
    return ((x * x + y * y) <= r * r).astype(np.uint8)


def _band_score(comp: np.ndarray, std: np.ndarray) -> float:
    """评判候选区域是否像"划痕"：主轴跨度大、面积适中、内部比外部平滑。"""
    h, w = std.shape
    area_ratio = float((comp > 0).mean())
    if area_ratio < 0.0015 or area_ratio > 0.85:
        return -1e9
    ys, xs = np.where(comp > 0)
    if xs.size == 0:
        return -1e9
    span = max((xs.max() - xs.min() + 1) / w, (ys.max() - ys.min() + 1) / h)
    if span < 0.45:
        return -1e9
    inner = float(std[comp > 0].mean())
    outer = float(std[comp == 0].mean()) if (comp == 0).any() else inner
    smooth_ratio = inner / max(outer, 1e-6)
    return span * 2.0 + 1.5 - smooth_ratio * 1.5 - abs(area_ratio - 0.18) * 1.2


def _axis_length(wound: np.ndarray) -> tuple[float, float]:
    """沿划痕主轴的长度（不受横/纵向限制），返回 (长度px, 主轴角度°)。"""
    ys, xs = np.nonzero(wound)
    if xs.size < 2:
        return 0.0, 0.0
    pts = np.column_stack([xs, ys]).astype(np.float32)
    if len(pts) > 20000:
        pts = pts[:: max(1, len(pts) // 20000)]
    try:
        mean, vec = cv2.PCACompute(pts, mean=None, maxComponents=2)
        proj = (pts - mean) @ vec.T
        length = float(proj[:, 0].max() - proj[:, 0].min())
        angle = float(np.degrees(np.arctan2(vec[0, 1], vec[0, 0])))
        return length, angle
    except Exception:
        return float(max(xs.max() - xs.min() + 1, ys.max() - ys.min() + 1)), 0.0


def _refine_texture(comp: np.ndarray, smooth: np.ndarray, win_ref: int = 41,
                    band: int = 60) -> np.ndarray:
    """大窗口定位的边界有半窗口模糊，用小窗口纹理在其附近重新定界。"""
    if not (comp > 0).any():
        return comp
    inner = comp > 0
    dil = cv2.dilate(comp, _disk_kernel(band)) > 0
    ero = cv2.erode(comp, _disk_kernel(band)) > 0
    ring = dil & ~inner
    if not ring.any() or not ero.any():
        return comp
    std2 = _texture_std(smooth, win_ref)
    m_in = float(np.median(std2[ero]))
    m_out = float(np.median(std2[ring]))
    if m_in >= m_out:                     # 划痕内部纹理并不更低，说明不适合精修
        return comp
    t = (m_in + m_out) / 2.0
    cand = np.zeros_like(comp, np.uint8)
    cand[dil] = (std2[dil] < t).astype(np.uint8) * 255
    ref = _wound_component(cand)
    a0, a1 = float(inner.sum()), float((ref > 0).sum())
    if a1 < 1 or not (0.7 * a0 <= a1 <= 1.4 * a0):
        return comp
    return ref


def analyze_scratch(bgr: np.ndarray, p: AssayParams) -> dict[str, Any]:
    gray_raw = ops.to_gray(bgr)
    box = ops.detect_scale_bar(bgr) if p.mask_bar else None
    if box is not None:
        g3 = ops.mask_region(cv2.cvtColor(gray_raw, cv2.COLOR_GRAY2BGR), box,
                             int(np.median(gray_raw)))
        gray = ops.to_gray(g3)
    else:
        gray = gray_raw

    smooth = ops.median_filter(gray, radius=2)
    h, w = smooth.shape[:2]

    if p.polarity == "bright":
        t = ops.otsu_threshold(smooth, p.threshold_delta)
        low = (smooth > t).astype(np.uint8)
        t_used = float(t)
        method = "亮度阈值（亮区=划痕）"
    elif p.polarity == "dark":
        t = ops.otsu_threshold(smooth, p.threshold_delta)
        low = (smooth < t).astype(np.uint8)
        t_used = float(t)
        method = "亮度阈值（暗区=划痕）"
    else:
        # 细胞边缘密度图：细胞区梯度多（覆盖率高），划痕区几乎无边缘
        gx = cv2.Sobel(smooth, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(smooth, cv2.CV_32F, 0, 1, ksize=3)
        mag = cv2.magnitude(gx, gy)
        edge = (mag > float(mag.mean() + 1.5 * mag.std())).astype(np.float32)
        win = max(31, int(round(min(h, w) / 56)) | 1)
        cover = cv2.blur(edge, (win, win))
        thr = p.cov_thr + p.threshold_delta * 0.001
        low = (cover < thr).astype(np.uint8)
        t_used = float(thr)
        method = f"细胞边缘覆盖率图（{win}×{win} 均值，阈值 {thr:.3f}）"

    if box is not None:
        x0, y0, x1, y1 = box
        low[y0:y1, x0:x1] = 0

    low = cv2.morphologyEx(low, cv2.MORPH_OPEN, np.ones((15, 15), np.uint8))
    wound = _wound_component(low)
    wound = ndi.binary_fill_holes(wound > 0).astype(np.uint8) * 255

    # 覆盖率图本身已平滑，只做轻微闭运算补小凹口，避免侵蚀面积
    sr = max(5, min(h, w) // 400)
    wound = cv2.morphologyEx(wound, cv2.MORPH_CLOSE, _disk_kernel(sr))
    wound = ndi.binary_fill_holes(_wound_component(wound) > 0).astype(np.uint8) * 255

    area_px = float((wound > 0).sum())
    length_px, angle = _axis_length(wound)
    width_max_px = float(ndi.distance_transform_edt(wound > 0).max() * 2) if area_px > 0 else 0.0

    scale = p.scale_um_per_px
    width_mean_px = area_px / length_px if length_px > 0 else 0.0

    metrics = {
        "划痕面积": _area_to_um2(area_px, scale),
        "划痕面积(px²)": area_px,
        "平均宽度": width_mean_px * scale,
        "最大宽度": width_max_px * scale,
        "划痕长度": length_px * scale,
        "划痕占比(%)": area_px / float(h * w) * 100.0,
        "阈值": t_used,
    }
    steps = [
        "Image > Type > 8-bit（灰度化）",
        "屏蔽图像内嵌的比例尺与标注文字",
        "Process > Filters > Median（radius = 2）",
        f"{method}",
        "Process > Binary > Open / Fill Holes / 保留最大连通域 / Close（修整边界）",
        "Analyze > Measure（Area）+ PCA 主轴，平均宽度 = 面积 ÷ 主轴长度",
    ]
    records = [{"项目": "划痕面积", "值": _area_to_um2(area_px, scale)},
               {"项目": "划痕长度(主轴)", "值": length_px * scale},
               {"项目": "主轴角度", "值": angle},
               {"项目": "平均宽度", "值": width_mean_px * scale},
               {"项目": "最大宽度", "值": width_max_px * scale}]
    return {"metrics": metrics, "records": records, "steps": steps,
            "threshold": t_used, "overlay": ops.overlay_contour(bgr, wound), "mask": wound}


def finalize_scratch(rows: list[dict[str, Any]], p: AssayParams) -> list[dict[str, Any]]:
    """同一分组内按时间点计算迁移率与迁移速率。"""
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r)

    for key, items in groups.items():
        items.sort(key=lambda x: (x["time_h"] if x["time_h"] is not None else 0))
        base = next((x for x in items if x["time_h"] == 0), items[0])
        a0 = base["metrics"]["划痕面积"]
        w0 = base["metrics"]["平均宽度"]
        for it in items:
            at = it["metrics"]["划痕面积"]
            wt = it["metrics"]["平均宽度"]
            dt = (it["time_h"] or 0) - (base["time_h"] or 0)
            # 与 Excel 表的公式一致：(0h − 该时间点) / 该时间点 × 100
            it["metrics"]["迁移率(%)"] = (a0 - at) / at * 100.0 if at > 0 else 0.0
            # 两侧同时迁移，单侧迁移距离 = 宽度减少量 / 2
            it["metrics"]["迁移速率"] = (w0 - wt) / 2.0 / dt if dt > 0 else 0.0
            it["metrics"]["是否基线"] = 1 if it is base else 0
    return rows


# ---------------------------------------------------------------- 3. 克隆形成
COLONY_DEFAULTS = AssayParams(bg_radius=0, sigma=0, min_area_um2=0, min_area_px=0, min_circ=0.0,
                              min_solidity=0.0, min_fill=0.0, split_px=2,
                              watershed=True, threshold_mode="robust", k_sigma=2.8)


def analyze_colony(bgr: np.ndarray, p: AssayParams) -> dict[str, Any]:
    bgr = _prep(bgr, p)
    gray0 = ops.to_gray(bgr)
    roi = ops.well_roi(gray0)
    if p.well_diameter_mm > 0 and roi is not None:
        d_px = 2.0 * float(np.sqrt(roi.sum() / np.pi))
        p = replace(p, scale_um_per_px=p.well_diameter_mm * 1000.0 / max(d_px, 1e-6))
    gray, flat, blur, mask, thr, labels = _segment(bgr, p, roi)
    if roi is not None:
        mask = (mask.astype(np.uint8) * roi)
        labels = ops.watershed_split(mask, min_distance=max(1, p.split_px))
    min_area, max_area = _particle_filter(p)
    acc, rej = ops.analyze_particles(gray, labels, min_area=min_area, max_area=max_area,
                                     min_circ=p.min_circ, max_circ=p.max_circ,
                                     min_solidity=p.min_solidity,
                                     min_fill=p.min_fill,
                                     exclude_edges=p.exclude_edges)

    scale = p.scale_um_per_px
    areas_um2 = np.array([_area_to_um2(o["area_px"], scale) for o in acc]) if acc else np.array([])
    img_area = float(roi.sum()) if roi is not None else float(gray.shape[0] * gray.shape[1])
    covered = float(sum(o["area_px"] for o in acc))
    count = len(acc)

    def n_between(lo, hi):
        return int(((areas_um2 >= lo * 1e6) & (areas_um2 < hi * 1e6)).sum()) if count else 0

    metrics = {
        "克隆数（个）": count,
        "总克隆面积": float(areas_um2.sum()),
        "平均克隆面积": float(areas_um2.mean()) if count else 0.0,
        "中位克隆面积": float(np.median(areas_um2)) if count else 0.0,
        "克隆面积SD": float(areas_um2.std(ddof=1)) if count > 1 else 0.0,
        "最大克隆面积": float(areas_um2.max()) if count else 0.0,
        "克隆覆盖率(%)": covered / img_area * 100.0 if img_area > 0 else 0.0,
        "大克隆(>0.6mm²)": n_between(0.6, 1e9),
        "中克隆(0.3-0.6mm²)": n_between(0.3, 0.6),
        "小克隆(0.1-0.3mm²)": n_between(0.1, 0.3),
        "微克隆(<0.1mm²)": n_between(0, 0.1),
        "克隆形成率(%)": (count / p.seeded_cells * 100.0) if p.seeded_cells > 0 else 0.0,
        "排除小碎片数": len([r for r in rej if r.get("reject") == "面积超限"]),
        "阈值": thr,
    }
    records = [{"序号": i + 1,
                "克隆面积": _area_to_um2(o["area_px"], scale),
                "等效直径": float(np.sqrt(4 * o["area_px"] / np.pi)) * scale,
                "周长": float(o["perimeter_px"]) * scale,
                "圆度": round(o["circularity"], 3),
                "X": round(o["centroid"][0], 1),
                "Y": round(o["centroid"][1], 1)}
               for i, o in enumerate(acc)]

    steps = [
        "Image > Type > 8-bit（灰度化）",
        f"Process > Subtract Background（rolling ball radius = {p.bg_radius} px）",
        f"Process > Filters > Gaussian Blur（sigma = {p.sigma}）",
        f"Image > Adjust > Threshold（Otsu，实测阈值 T = {thr}）",
        "Process > Binary > Watershed（拆分融合克隆）",
        f"Analyze > Analyze Particles（size = {p.min_area_um2:g}–{'Infinity' if p.max_area_um2 == 0 else format(p.max_area_um2, 'g')} "
        f"{'μm²' if p.calibrated else 'px²'}, circularity = {p.min_circ:g}–{p.max_circ:g}）",
        "克隆形成率 = 克隆数 ÷ 接种细胞数 × 100%",
    ]
    return {"metrics": metrics, "records": records, "steps": steps,
            "threshold": thr, "overlay": ops.overlay_mask(bgr, labels, acc, rej),
            "mask": mask}


# ---------------------------------------------------------------- 调度
ASSAYS = {
    "transwell": {"name": "Transwell 迁移/侵袭", "analyze": analyze_transwell,
                  "defaults": TRANSWELL_DEFAULTS},
    "scratch": {"name": "划痕愈合", "analyze": analyze_scratch, "defaults": SCRATCH_DEFAULTS},
    "colony": {"name": "克隆形成", "analyze": analyze_colony, "defaults": COLONY_DEFAULTS},
}


def params_for(assay: str, **overrides) -> AssayParams:
    """取某实验的默认参数并覆盖指定项（避免误用 dataclass 裸默认值）。"""
    base = ASSAYS[assay]["defaults"]
    return replace(base, **overrides)


def analyze(bgr: np.ndarray, assay: str, p: AssayParams) -> dict[str, Any]:
    if assay not in ASSAYS:
        raise ValueError(f"未知实验类型：{assay}")
    return ASSAYS[assay]["analyze"](bgr, p)
