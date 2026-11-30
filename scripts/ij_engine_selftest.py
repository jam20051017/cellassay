"""ImageJ 引擎自检：确认 java / ij.jar / IJRunner 可用，并跑一张已知图。

用法： python scripts/ij_engine_selftest.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cellassay.core import ij_engine as ij

SAMPLE = r"D:/样本调试组/AI训练-Transwell/3.jpg"


def main() -> int:
    info = ij.info()
    print("引擎状态：", info)
    if not ij.available():
        print("✗ ImageJ 未就绪，请先运行 scripts/setup_imagej.py")
        return 1

    print("\n方法列表（ImageJ 内置 16 种）：")
    print("  " + ", ".join(ij.METHODS))

    if os.path.exists(SAMPLE):
        print(f"\n试跑：{os.path.basename(SAMPLE)}")
        r = ij.run([SAMPLE], method="Otsu", watershed=True, min_size=2200, exclude=True)
        for name, kv in r.items():
            print(f"  {name}: 阈值={kv.get('t')} 颗粒={kv.get('n')} 前景={kv.get('fg'):,} px²")
        # 已知参考值：该图在阈值 120 时应为 1290 个颗粒
        r2 = ij.run([SAMPLE], fixed=120, watershed=True, min_size=2200, exclude=True)
        n = list(r2.values())[0].get("n")
        print(f"  固定阈值 t=120 时颗粒数 = {n}（参考表 1290）"
              f"{'  ✓' if n == 1290 else ''}")

    print("\n✓ 自检完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
