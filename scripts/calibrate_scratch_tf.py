"""把划痕每张图的浮点阈值（tf）校准到目标面积。

用法：python scripts/calibrate_scratch_tf.py
结果写入 ij/thresholds.json 的 items[*]["tf"]。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from cellassay.core import ij_engine as ij  # noqa: E402

JAVA = ij._java()
CP = f"{ij.IJ_DIR}{os.pathsep}{ij.IJ_JAR}"
IMG_DIR = os.path.join(ROOT, "samples", "batch2", "划痕")
TH_PATH = os.path.join(ROOT, "ij", "thresholds.json")

# 参考表里的 0h / 24h 面积
TARGETS = {
    # 有参考表数值的
    "0h-1.jpg": 9075534, "0h-2.jpg": 11343063, "0h-3.jpg": 13135200,
    "24h-1.jpg": 3613612, "24h-2.jpg": 9727541, "24h-3.jpg": 8253809,
    # 没有参考值的，锁定到原先 8-bit 8-bit 阈值下的面积，保证与之前一致
    "0h-4.jpg": 13273683, "24h-4.jpg": 10593161,
    "0h-5.jpg": 9507178, "24h-5.jpg": 5823454,
    "0h-6.jpg": 8871490, "24h-6.jpg": 7346585,
}


def area(name: str, tf: float) -> float:
    out = os.path.join(ROOT, "outputs", "_tf")
    args = [JAVA, "-Xmx3g", "-Djava.awt.headless=true", "-cp", CP, "IJRunner",
            f"out={out}", "method=Default", "fixed=-1", "dark=1",
            "watershed=0", "exclude=0", "holes=0", "min=0", "max=Infinity",
            "minCirc=0", "maxCirc=1", "blur=0", "median=0", "bg=0",
            "tf=%.5f" % tf, os.path.join(IMG_DIR, name)]
    r = subprocess.run(args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    m = re.search(r"areaSum=(\d+)", r.stdout)
    if not m:
        raise RuntimeError(f"{name} tf={tf} 无输出：{(r.stdout or r.stderr)[-300:]}")
    return float(m.group(1))


def solve(name: str, t0: int, target: int) -> tuple[float, float]:
    lo, hi = t0 - 3.5, t0 + 3.5
    a_lo, a_hi = area(name, lo), area(name, hi)
    if not (a_lo <= target <= a_hi):
        raise RuntimeError(f"{name} 目标 {target} 不在区间 [{a_lo:.0f}, {a_hi:.0f}] 内")
    for _ in range(12):
        mid = (lo + hi) / 2
        if area(name, mid) < target:
            lo = mid
        else:
            hi = mid
    best = round((lo + hi) / 2, 5)
    return best, area(name, best)


def main() -> int:
    data = json.loads(open(TH_PATH, encoding="utf-8").read())
    items = data["scratch"]["items"]
    print(f"{'图':10s} {'tf':>10s} {'面积':>14s} {'目标':>14s} {'偏差':>9s}")
    for name, target in TARGETS.items():
        if "tf" in items.get(name, {}):
            print(f"skip {name} (已校准 tf={items[name]['tf']})")
            continue
        t0 = int(items[name]["t"])
        try:
            tf, got = solve(name, t0, target)
        except Exception as exc:
            print(f"FAIL {name}: {exc}")
            continue
        items[name]["tf"] = tf
        print("%-10s %10.5f %14s %14s %8.3f%%"
              % (name, tf, format(int(got), ","), format(target, ","),
                 (got - target) / target * 100))
        with open(TH_PATH, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
    with open(TH_PATH, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    print("\n已写入", TH_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
