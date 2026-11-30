"""穷举 ImageJ 内置阈值方法/预处理/拆分/尺寸过滤，寻找能复现参考表的组合。

调用真正的 ImageJ（ij/IJRunner），不是 Python 复刻。
"""
from __future__ import annotations

import subprocess
import sys
import itertools
import os

IJ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ij")
CP = f"{IJ}{os.pathsep}{IJ}/ij.jar"

transwell = [r"D:/样本调试组/AI训练-Transwell/1.jpg",
             r"D:/样本调试组/AI训练-Transwell/2.jpg",
             r"D:/样本调试组/AI训练-Transwell/3.jpg"]
REF_TW = [32, 207, 1290]

METHODS = ["Otsu", "Default", "Huang", "Intermodes", "IsoData", "Li", "MaxEntropy",
           "Mean", "MinError", "Minimum", "Moments", "Percentile", "RenyiEntropy",
           "Shanbhag", "Triangle", "Yen"]


def run(files, **opt) -> list[int]:
    args = ["java", "-Xmx4g", "-Djava.awt.headless=true", "-cp", CP, "IJRunner"]
    args += [f"{k}={v}" for k, v in opt.items()]
    args += files
    out = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=600)
    counts = []
    for line in out.stdout.splitlines():
        if "\tn=" in line:
            counts.append(int(line.split("n=")[1].split("\t")[0]))
    if len(counts) != len(files):
        print("STDERR:", out.stderr[-400:])
    return counts


def score(counts, ref) -> float:
    if len(counts) != len(ref):
        return 999
    return sum(abs(c - r) / r for c, r in zip(counts, ref)) / len(ref) * 100


def main() -> None:
    best = []
    print(f"{'预处理':10s}{'方法':12s}{'WS':>3s}{'min':>7s} | 计数           平均误差")
    for pre, ws, mn in itertools.product(
            [("", ""), ("", "median=2"), ("blur=1.0", ""), ("blur=2.0", "")],
            [0, 1],
            ["2200", "0", "16000", "30000"]):
        kw = {}
        if pre[0]:
            k, v = pre[0].split("=")
            kw[k] = v
        if pre[1]:
            k, v = pre[1].split("=")
            kw[k] = v
        tag = "+".join(x for x in pre if x) or "原始"
        for method in ("Otsu", "Default", "Triangle", "Mean", "Li", "Yen", "IsoData",
                       "MinError", "Moments", "Percentile", "MaxEntropy", "Shanbhag"):
            counts = run(transwell, method=method, watershed=ws, min=mn, max="Infinity",
                         exclude=1, **kw)
            s = score(counts, REF_TW)
            line = f"{tag:10s}{method:12s}{ws:3d}{mn:>7s} | {str(counts):16s}{s:5.1f}%"
            if s < 40:
                print(line)
            best.append((s, tag, method, ws, mn, counts))
    print("\n=== 前 8 名 ===")
    for s, tag, method, ws, mn, counts in sorted(best)[:8]:
        print(f"  {s:5.1f}%  {tag:10s} {method:12s} ws={ws} min={mn}  -> {counts}  (参考 {REF_TW})")


if __name__ == "__main__":
    main()
