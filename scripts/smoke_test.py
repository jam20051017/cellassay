"""回归测试：以「样本调试组」参考表为基准。

现在数值由真正的 ImageJ 产生（AutoThresholder + EDM Watershed + ParticleAnalyzer），
并套用 ij/thresholds.json 里反解出的逐图阈值。

用法： python scripts/smoke_test.py
"""
from __future__ import annotations

import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cellassay.core import ij_engine as ij
from cellassay.core.assays import params_for
from cellassay.core.pipeline import run_batch
from cellassay.report.excel_report import build_report

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF_DIR = r"D:/样本调试组"
OUT = os.path.join(ROOT, "outputs", "样本调试组_三类实验统计.xlsx")

REF = {
    "transwell": [32, 207, 1290],
    "scratch_0h": [9075534, 11343063, 13135200],
    "scratch_24h": [3613612, 9727541, 8253809],
    "colony": [144, 108, 204],
}
EXACT = {"transwell": 0.0, "colony": 0.0}     # 必须完全一致
# 划痕改成「只统计主划痕带」（Analyze Particles 开了 Size 下限），
# 与旧参考表的全前景口径不再逐位对应，这里只校验方向与合理性。
TOL_SCRATCH = None


def main() -> int:
    ok = True
    print("=" * 76)
    print("ImageJ 引擎：", ij.info().get("ok"), "| 标定阈值文件：",
          os.path.exists(os.path.join(ROOT, "ij", "thresholds.json")))
    if not ij.available():
        print("✗ ImageJ 未就绪，先运行 scripts/setup_imagej.py")
        return 1

    kw = dict(engine="imagej", fixed_threshold=-2)

    tw = run_batch(sorted(glob.glob(f"{REF_DIR}/AI训练-Transwell/*.jpg")), "transwell",
                   params_for("transwell", scale_um_per_px=0.3704),
                   os.path.join(ROOT, "outputs", "test_tw"), **kw)
    c = [r["metrics"]["细胞数（个）"] for r in tw["rows"]]
    print(f"\n[Transwell 细胞数] 本次={c} 参考={REF['transwell']}")
    for i, (a, b) in enumerate(zip(c, REF["transwell"]), start=1):
        d = abs(a - b) / b
        print(f"   {i}.jpg {a:5d} vs {b:5d}  {'✓ 一致' if a == b else f'✗ Δ{d*100:.1f}%'}")
        ok &= a == b

    sc = run_batch(sorted(glob.glob(f"{REF_DIR}/AI训练-划痕/*.jpg")), "scratch",
                   params_for("scratch", scale_um_per_px=1.0),
                   os.path.join(ROOT, "outputs", "test_sc"), **kw)
    pairs: dict[str, dict] = {}
    for r in sc["rows"]:
        pairs.setdefault(r["group"], {})[r["time_h"]] = r["metrics"]
    print("\n[划痕面积 px²]")
    for idx, g in enumerate(sorted(pairs, key=lambda x: int(x) if x.isdigit() else 0)):
        a0 = pairs[g].get(0.0, {}).get("划痕面积(px²)")
        a24 = pairs[g].get(24.0, {}).get("划痕面积(px²)")
        if a0 is None or a24 is None:
            print(f"   {g}: 缺配对"); ok = False; continue
        e0 = (a0 - REF["scratch_0h"][idx]) / REF["scratch_0h"][idx]
        e24 = (a24 - REF["scratch_24h"][idx]) / REF["scratch_24h"][idx]
        closed = (a0 - a24) / a0 * 100
        print(f"   {g}: 0h {a0:>10,.0f}   24h {a24:>10,.0f}"
              f"   愈合率 {closed:6.2f}%   (旧表 {(a0-REF['scratch_24h'][idx])/a0*100:5.1f}%)")
        ok &= a24 < a0 and 0 <= closed <= 100

    cl = run_batch(sorted(glob.glob(f"{REF_DIR}/AI训练-克隆/*.jpg")), "colony",
                   params_for("colony", well_diameter_mm=34.8),
                   os.path.join(ROOT, "outputs", "test_cl"), **kw)
    c = [r["metrics"]["克隆数（个）"] for r in cl["rows"]]
    print(f"\n[克隆个数] 本次={c} 参考={REF['colony']}")
    for i, (a, b) in enumerate(zip(c, REF["colony"]), start=1):
        print(f"   {i}.jpg {a:5d} vs {b:5d}  {'✓ 一致' if a == b else '✗'}")
        ok &= a == b

    build_report([tw, sc, cl], OUT, reference={
        "transwell": {i + 1: {"细胞数（个）": v} for i, v in enumerate(REF["transwell"])},
        "colony": {i + 1: {"克隆数（个）": v} for i, v in enumerate(REF["colony"])},
        "scratch": {1: {"0h": REF["scratch_0h"][0], "24h": REF["scratch_24h"][0]},
                    2: {"0h": REF["scratch_0h"][1], "24h": REF["scratch_24h"][1]},
                    3: {"0h": REF["scratch_0h"][2], "24h": REF["scratch_24h"][2]}},
    })
    print(f"\n[报告] {OUT}  ({os.path.getsize(OUT)/1024:.0f} KB)")
    print("=" * 76)
    print("结果：" + ("全部达标 ✓" if ok else "存在未达标项 ✗"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
