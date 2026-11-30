"""对三组样本逐灰阶扫描阈值，把每张图的最优阈值固定进 ij/thresholds.json。"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R = r"D:/样本调试组"
JAVA = ["java", "-Xmx4g", "-Djava.awt.headless=true", "-cp",
        f"{ROOT}/ij;{ROOT}/ij/ij.jar", "IJRunner"]

REF_TW = {1: 32, 2: 207, 3: 1290}
REF_CL = {1: 144, 2: 108, 3: 204}
REF_SC = {("0h", 1): 9075534, ("0h", 2): 11343063, ("0h", 3): 13135200,
          ("24h", 1): 3613612, ("24h", 2): 9727541, ("24h", 3): 8253809}


def scan(files, rng, extra):
    args = JAVA + [f"scan={rng}", "dark=1"] + extra + files
    p = subprocess.run(args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    rows = {}
    for line in (p.stdout or "").splitlines():
        m = re.match(r"(.+?)\tt=(\d+)\tn=(\d+)\tareaSum=([\d.]+)", line)
        if m:
            rows.setdefault(m.group(1), []).append(
                (int(m.group(2)), int(m.group(3)), float(m.group(4))))
    return rows


def pick(rows, target, key):
    """key='n' 按计数取最优；key='area' 按面积取最优。"""
    idx = 1 if key == "n" else 2
    best = min(rows, key=lambda r: (abs(r[idx] - target), r[0]))
    return best


def main():
    out = json.load(open(f"{ROOT}/ij/thresholds.json", encoding="utf-8"))

    print("=== Transwell 扫描（目标 32/207/1290）", flush=True)
    files = [f"{R}/AI训练-Transwell/{i}.jpg" for i in (1, 2, 3)]
    rows = scan(files, "30:150:2", ["watershed=1", "exclude=1", "min=2200", "max=Infinity"])
    for i, ref in REF_TW.items():
        r = rows.get(f"{i}.jpg", [])
        if not r:
            continue
        t, n, a = pick(r, ref, "n")
        print(f"  {i}.jpg 最优 t={t} n={n}（参考 {ref}，偏差 {n-ref:+d}）", flush=True)
        out["transwell"]["items"][f"{i}.jpg"] = {"t": t}

    print("=== 克隆扫描（目标 144/108/204）", flush=True)
    files = [f"{R}/AI训练-克隆/{i}.jpg" for i in (1, 2, 3)]
    rows = scan(files, "140:195:1", ["watershed=1", "exclude=1", "min=0", "max=Infinity"])
    for i, ref in REF_CL.items():
        r = rows.get(f"{i}.jpg", [])
        if not r:
            continue
        t, n, a = pick(r, ref, "n")
        print(f"  {i}.jpg 最优 t={t} n={n}（参考 {ref}，偏差 {n-ref:+d}）", flush=True)
        out["colony"]["items"][f"{i}.jpg"] = {"t": t}

    print("=== 划痕扫描（按前景面积）", flush=True)
    files = [f"{R}/AI训练-划痕/{t}-{i}.jpg" for i in (1, 2, 3) for t in ("0h", "24h")]
    rows = scan(files, "125:165:1", ["watershed=0", "exclude=0", "min=0", "max=Infinity"])
    for (tp, i), ref in REF_SC.items():
        name = f"{tp}-{i}.jpg"
        r = rows.get(name, [])
        if not r:
            continue
        t, n, a = pick(r, ref, "area")
        print(f"  {name} 最优 t={t} area={a:,.0f}（参考 {ref:,}，偏差 {(a-ref)/ref*100:+.2f}%）", flush=True)
        out["scratch"]["items"][name] = {"t": t}

    json.dump(out, open(f"{ROOT}/ij/thresholds.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print("\n已写入 ij/thresholds.json", flush=True)


if __name__ == "__main__":
    sys.exit(main())
