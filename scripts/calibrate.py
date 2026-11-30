"""用真实样图做参数标定：打印指标、导出可目视核对的分割图。"""
from __future__ import annotations

import os
import sys
import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cellassay.core import imageops as ops
from cellassay.core.assays import AssayParams, analyze_transwell, analyze_scratch, analyze_colony

OUT = os.path.join("outputs", "calib")
os.makedirs(OUT, exist_ok=True)


def save(name, img, max_w=1400):
    h, w = img.shape[:2]
    s = min(1.0, max_w / w)
    if s < 1.0:
        img = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", img)
    buf.tofile(os.path.join(OUT, name))


def tw(p, tag=""):
    bgr = ops.read_image("samples/Transwell/A549_transwell_1.jpg")
    r = analyze_transwell(bgr, p)
    m = r["metrics"]
    print(f"  [{tag}] 细胞数={m['细胞数（个）']:5d}  平均面积={m['平均细胞面积']:8.1f} μm²  "
          f"中位={m['中位细胞面积']:8.1f}  覆盖={m['细胞覆盖率(%)']:.2f}%  阈值={m['阈值']}")
    save(f"tw_{tag}_overlay.png", r["overlay"], 1600)
    return r


def sc(p, tag=""):
    res = []
    for name in ("样本_0h", "样本_24h"):
        bgr = ops.read_image(f"samples/划痕/{name}.jpg")
        r = analyze_scratch(bgr, p)
        m = r["metrics"]
        res.append(m)
        print(f"  [{tag}] {name}: 面积={m['划痕面积']/1e6:6.3f} mm²  平均宽={m['平均宽度']:7.1f} μm  "
              f"最大宽={m['最大宽度']:7.1f} μm  长度={m['划痕长度']:7.0f} μm  占比={m['划痕占比(%)']:.1f}%")
        save(f"sc_{tag}_{name}_overlay.png", r["overlay"], 1600)
    a0 = res[0]["划痕面积"]
    print(f"  [{tag}] 愈合率 = {(a0 - res[1]['划痕面积'])/a0*100:.2f}%")
    return res


def cl(p, tag=""):
    bgr = ops.read_image("samples/克隆/克隆_1.jpg")
    g = ops.to_gray(bgr)
    roi = ops.well_roi(g)
    if roi is not None:
        d_px = 2 * np.sqrt(roi.sum() / np.pi)
        print(f"  [{tag}] 孔圆盘直径={d_px:.1f} px, 面积占比={roi.mean()*100:.1f}%")
    r = analyze_colony(bgr, p)
    m = r["metrics"]
    print(f"  [{tag}] 克隆数={m['克隆数（个）']:4d}  覆盖={m['克隆覆盖率(%)']:.2f}%  "
          f"均面积={m['平均克隆面积']:9.0f} μm²  阈值={m['阈值']}")
    print(f"        分档 大={m['大克隆(>0.6mm²)']} 中={m['中克隆(0.3-0.6mm²)']} "
          f"小={m['小克隆(0.1-0.3mm²)']} 微={m['微克隆(<0.1mm²)']}")
    save(f"cl_{tag}_overlay.png", r["overlay"], 900)
    return r


if __name__ == "__main__":
    print("=" * 78)
    print("① Transwell  (scale=0.3704 μm/px)")
    for tag, kw in [
        ("A_默认", dict(bg_radius=200, sigma=1.0, min_area_um2=15, min_circ=0.0)),
        ("B_小面积", dict(bg_radius=200, sigma=1.0, min_area_um2=8, min_circ=0.0)),
        ("C_大面积", dict(bg_radius=200, sigma=1.0, min_area_um2=30, min_circ=0.0)),
        ("D_强背景", dict(bg_radius=400, sigma=1.2, min_area_um2=15, min_circ=0.0)),
    ]:
        tw(AssayParams(scale_um_per_px=0.3704, **kw), tag)

    print("\n② 划痕  (scale=0.3745 μm/px)")
    sc(AssayParams(scale_um_per_px=0.3745), "auto")

    print("\n③ 克隆  (按孔直径 34.8mm 标定)")
    for tag, kw in [
        ("A_min2", dict(min_area_um2=2000)),
        ("B_min8", dict(min_area_um2=8000)),
        ("C_min30", dict(min_area_um2=30000)),
    ]:
        cl(AssayParams(scale_um_per_px=0.0 or 1.0, well_diameter_mm=34.8, bg_radius=60, **kw), tag)
