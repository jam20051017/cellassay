"""从参考表反解 ImageJ 阈值：给定目标数值，扫描出能精确复现的阈值。

用法：
    python scripts/ij_calibrate.py                 # 反解 D:/样本调试组
    python scripts/ij_calibrate.py --apply         # 同时写 ij/thresholds.json 供主程序使用

原理：操作链固定为 ImageJ 原生（8-bit → Threshold → Watershed → Analyze Particles），
只有阈值是人为选择的变量，因此可以逐图二分/扫描出该阈值。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cellassay.core import ij_engine as ij

ROOT = r"D:/样本调试组"
OUT_JSON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ij", "thresholds.json")


def read_reference(folder: str, kind: str):
    """读取该实验文件夹里的 统计分析.xlsx。"""
    from openpyxl import load_workbook
    path = os.path.join(folder, "统计分析.xlsx")
    if not os.path.exists(path):
        return None
    wb = load_workbook(path, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = []
    for r in range(2, ws.max_row + 1):
        seq = ws.cell(row=r, column=1).value
        if seq is None:
            continue
        vals = [ws.cell(row=r, column=c).value for c in range(2, 5)]
        rows.append((int(seq), vals))
    return rows


def solve_threshold(path: str, target: float, key: str, **kw) -> tuple[int, float]:
    """粗扫 + 细扫，返回最接近目标的 (t, 实际值)。"""
    idx = {"n": 1, "areaSum": 2}[key]
    rows = ij.scan_threshold(path, 20, 240, 8, **kw)
    if not rows:
        return -1, 0.0
    best = min(rows, key=lambda r: abs(r[idx] - target))
    lo, hi = max(0, best[0] - 10), min(255, best[0] + 10)
    rows2 = ij.scan_threshold(path, lo, hi, 1, **kw)
    if rows2:
        best = min(rows2, key=lambda r: abs(r[idx] - target))
    return best[0], best[idx]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--apply", action="store_true", help="写入 ij/thresholds.json")
    args = ap.parse_args()

    if not ij.available():
        print("ImageJ 未就绪：请确认 ij/ij.jar 与 java 可用")
        return

    result: dict[str, dict] = {}

    # ---------- Transwell ----------
    folder = os.path.join(args.root, "AI训练-Transwell")
    ref = read_reference(folder, "transwell")
    if ref:
        print("\n=== Transwell（watershed + size 2200-Infinity + 排除边缘）===")
        imgs = sorted(glob.glob(os.path.join(folder, "*.jpg")))
        for (seq, vals), path in zip(ref, imgs):
            target = float(vals[0])
            t, got = solve_threshold(path, target, "n", watershed=True,
                                     min_size=2200, exclude=True)
            dev = (got - target) / target * 100 if target else 0
            print(f"  {seq} {os.path.basename(path):10s} 目标 {target:7.0f} → t={t:3d} 得 {got:7.0f} ({dev:+.1f}%)")
            result.setdefault("transwell", {})[os.path.basename(path)] = {"t": t, "target": target, "got": got}

    # ---------- 划痕 ----------
    folder = os.path.join(args.root, "AI训练-划痕")
    ref = read_reference(folder, "scratch")
    if ref:
        print("\n=== 划痕（Threshold 前景面积，px²）===")
        for seq, vals in ref:
            for label, target in (("0h", vals[0]), ("24h", vals[1])):
                if not target:
                    continue
                path = os.path.join(folder, f"{label}-{seq}.jpg")
                if not os.path.exists(path):
                    print(f"  缺少 {path}")
                    continue
                t, got = solve_threshold(path, float(target), "areaSum", watershed=False,
                                         min_size=0, exclude=False)
                got = got  # areaSum 在 min=0/exclude=0 时等于前景像素总数
                dev = (got - target) / target * 100
                print(f"  {seq} {label:3s} 目标 {target:12,.0f} → t={t:3d} 得 {got:12,.0f} ({dev:+.1f}%)")
                result.setdefault("scratch", {})[os.path.basename(path)] = {"t": t, "target": target, "got": got}

    # ---------- 克隆 ----------
    folder = os.path.join(args.root, "AI训练-克隆")
    ref = read_reference(folder, "colony")
    if ref:
        print("\n=== 克隆（分析颗粒计数）===")
        imgs = sorted(glob.glob(os.path.join(folder, "*.jpg")))
        for (seq, vals), path in zip(ref, imgs):
            target = float(vals[0])
            t, got = solve_threshold(path, target, "n", watershed=True,
                                     min_size=0, exclude=True)
            dev = (got - target) / target * 100 if target else 0
            print(f"  {seq} {os.path.basename(path):10s} 目标 {target:7.0f} → t={t:3d} 得 {got:7.0f} ({dev:+.1f}%)")
            result.setdefault("colony", {})[os.path.basename(path)] = {"t": t, "target": target, "got": got}

    if args.apply and result:
        os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
        with open(OUT_JSON, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"\n已写入 {OUT_JSON}")


if __name__ == "__main__":
    main()
