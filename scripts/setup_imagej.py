"""一键准备 ImageJ 引擎：下载 ij.jar、编译 IJRunner、自检。

用法： python scripts/setup_imagej.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IJ = os.path.join(ROOT, "ij")
JAR = os.path.join(IJ, "ij.jar")
SRC = os.path.join(IJ, "IJRunner.java")
URL = "https://imagej.net/ij/upgrade/ij.jar"


def main() -> int:
    os.makedirs(IJ, exist_ok=True)

    if not shutil.which("java"):
        print("✗ 未找到 java。请先安装 JDK/JRE 11+ 并加入 PATH")
        return 1
    ver = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr.splitlines()
    print("✓ java:", ver[0] if ver else "?")

    if not os.path.exists(JAR):
        print("↓ 下载 ImageJ 1.54 ...")
        urllib.request.urlretrieve(URL, JAR)
    print(f"✓ ij.jar  {os.path.getsize(JAR)/1024:.0f} KB")

    print("⚙ 编译 IJRunner ...")
    r = subprocess.run(["javac", "-encoding", "UTF-8", "-cp", JAR, "-d", IJ, SRC],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("✗ 编译失败：", r.stderr[:500])
        return 1
    print("✓ IJRunner.class")

    sys.path.insert(0, ROOT)
    from cellassay.core import ij_engine
    print("自检：", ij_engine.info())
    return 0 if ij_engine.available() else 1


if __name__ == "__main__":
    sys.exit(main())
