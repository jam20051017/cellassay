"""用固定阈值跑 6 组样本，生成与原始统计表同格式的 Excel。"""
from __future__ import annotations

import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cellassay.core.assays import params_for  # noqa: E402
from cellassay.core.pipeline import run_batch  # noqa: E402
from cellassay.report.excel_report import build_report  # noqa: E402

S = os.path.join(ROOT, "samples", "batch2")

REF_TW = {1: 32, 2: 207, 3: 1290, 4: 836, 5: 1407, 6: 723}
REF_CL = {1: 144, 2: 108, 3: 204, 4: 167, 5: 113, 6: 67}
REF_SC = {1: (9075534, 3613612), 2: (11343063, 9727541), 3: (13135200, 8253809),
          4: (13365480, 10525389), 5: (9796154, 6305014), 6: (9018353, 7111593)}


def main() -> int:
    kw = dict(fixed_threshold=-1)

    tw = run_batch(sorted(glob.glob(f"{S}/Transwell/*.jpg")), "transwell",
                   params_for("transwell", scale_um_per_px=0.3704),
                   os.path.join(ROOT, "outputs", "b2_tw"), **kw)
    cl = run_batch(sorted(glob.glob(f"{S}/克隆/*.jpg")), "colony",
                   params_for("colony", well_diameter_mm=34.8),
                   os.path.join(ROOT, "outputs", "b2_cl"), **kw)
    sc = run_batch(sorted(glob.glob(f"{S}/划痕/*.jpg")), "scratch",
                   params_for("scratch", scale_um_per_px=1.0),
                   os.path.join(ROOT, "outputs", "b2_sc"), **kw)

    print("Transwell:")
    for r in tw["rows"]:
        n = r["metrics"].get("细胞数（个）")
        ref = REF_TW.get(int(os.path.splitext(r["filename"])[0]) if r["filename"][0].isdigit() else 0)
        dev = f"{n - ref:+d}" if ref and n is not None else "—"
        print(f"  {r['filename']:8s} 阈值={r['metrics'].get('阈值')} n={n} 参考={ref} 差={dev}")

    print("克隆:")
    for r in cl["rows"]:
        n = r["metrics"].get("克隆数（个）")
        ref = REF_CL.get(int(os.path.splitext(r["filename"])[0]) if r["filename"][0].isdigit() else 0)
        dev = f"{n - ref:+d}" if ref and n is not None else "—"
        print(f"  {r['filename']:8s} 阈值={r['metrics'].get('阈值')} n={n} 参考={ref} 差={dev}")

    print("划痕:")
    for r in sc["rows"]:
        a = r["metrics"].get("划痕面积(px²)")
        print(f"  {r['filename']:10s} 阈值={r['metrics'].get('阈值')} 面积={a:,.0f}")

    ref_map = {
        "transwell": {k: {"细胞数（个）": v} for k, v in REF_TW.items()},
        "colony": {k: {"克隆数（个）": v} for k, v in REF_CL.items()},
        "scratch": {k: {"0h": v[0], "24h": v[1],
                        "迁移率(%)": (v[0] - v[1]) / v[1] * 100} for k, v in REF_SC.items()},
    }
    out = os.path.join(ROOT, "outputs", "样本调试组_三类实验统计.xlsx")
    build_report([tw, cl, sc], out, reference=ref_map)
    print(f"\n报告: {out}  {os.path.getsize(out)/1048576:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
