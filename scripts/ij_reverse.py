"""反解参考表：找出同时满足三张图的 (阈值 t, 最小面积) 组合。

调用真正的 ImageJ（ij/IJRunner scanT 模式）。
"""
from __future__ import annotations

import os
import subprocess

IJ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ij")
CP = f"{IJ}{os.pathsep}{IJ}/ij.jar"
IMGS = [rf"D:/样本调试组/AI训练-Transwell/{i}.jpg" for i in (1, 2, 3)]
REF = [32, 207, 1290]


def scan(path: str, t0: int, t1: int, step: int, min_size: str, watershed: int = 1,
         exclude: int = 1) -> list[tuple[int, int, float]]:
    args = ["java", "-Xmx4g", "-Djava.awt.headless=true", "-cp", CP, "IJRunner",
            f"watershed={watershed}", f"min={min_size}", "max=Infinity",
            f"exclude={exclude}", f"scanT={t0}:{t1}:{step}", path]
    out = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=900)
    rows = []
    for line in out.stdout.splitlines():
        if "\tn=" in line:
            parts = dict(p.split("=", 1) for p in line.split("\t") if "=" in p)
            rows.append((int(parts["t"]), int(parts["n"]), float(parts["areaSum"])))
    return rows


def main() -> None:
    for min_size in ("2200", "5000", "10000", "20000"):
        print(f"\n=== min area = {min_size} px² ===")
        hits = []
        for path, ref in zip(IMGS, REF):
            rows = scan(path, 40, 200, 4, min_size)
            if not rows:
                print("  无数据"); continue
            best = min(rows, key=lambda r: abs(r[1] - ref))
            hits.append(best[0])
            print(f"  {os.path.basename(path)} 目标{ref:5d} → 最接近 t={best[0]:3d} n={best[1]:5d} "
                  f"(Δ={best[1]-ref:+d})")
        if len(hits) == 3:
            spread = max(hits) - min(hits)
            print(f"  三张图隐含阈值 t = {hits}  极差 {spread}")
            if spread <= 8:
                print("  ★ 阈值一致，可用固定阈值复现")


if __name__ == "__main__":
    main()
