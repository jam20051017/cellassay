"""生成「离线全量版」交付包：把 Python 运行时 + JRE 一起打进压缩包。

前提：dist/CellAssay/runtime 下已经装好
    runtime/python/python.exe    便携 Python 3.11 + 全部依赖
    runtime/jre/home/bin/java.exe Temurin JRE 17

用法：
    python scripts/build_package.py            # 轻量版（不含 runtime）
    python scripts/build_package.py --portable # 离线全量版（含 runtime）
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import zipfile
import pathlib

BASE = pathlib.Path(__file__).resolve().parent.parent
DIST = BASE / "dist"
SRC = DIST / "CellAssay"

SKIP_DIRS = {"__pycache__", ".venv"}
SKIP_EXT = {".pyc", ".pyo"}
SKIP_NAMES = {"_dl"}          # 下载缓存不打包
SKIP_TOP = {"outputs"}        # 运行时产物，不进交付包（否则包会膨胀几十 MB）


def iter_files(root: pathlib.Path, include_runtime: bool):
    for p in sorted(root.rglob("*")):
        if p.is_dir():
            continue
        rel = p.relative_to(root)
        parts = set(rel.parts)
        if parts & SKIP_DIRS:
            continue
        if rel.parts and rel.parts[0] in SKIP_TOP:
            continue
        if p.suffix.lower() in SKIP_EXT:
            continue
        if not include_runtime and rel.parts and rel.parts[0] == "runtime":
            continue
        # 全量版自带完整 pip，不需要 bundle 里的 pip_pkg
        if include_runtime and rel.parts and rel.parts[0] == "bundle":
            continue
        # 全量版自带完整 pip，不需要 bundle 里的 pip_pkg
        if include_runtime and rel.parts and rel.parts[0] == "bundle":
            continue
        if parts & SKIP_NAMES:
            continue
        yield rel, p


def build(portable: bool) -> pathlib.Path:
    if not (SRC / "run.bat").exists():
        raise SystemExit(f"未找到 dist/CellAssay/run.bat，先组装目录")

    runtime = SRC / "runtime"
    if portable:
        if not (runtime / "python" / "python.exe").exists():
            raise SystemExit("缺少 runtime/python，无法生成全量版")
        if not (runtime / "jre" / "home" / "bin" / "java.exe").exists():
            raise SystemExit("缺少 runtime/jre/home，无法生成全量版")

    tag = "离线全量版" if portable else "轻量版"
    out = DIST / f"CellAssay_{'portable' if portable else 'slim'}.zip"
    if out.exists():
        out.unlink()

    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel, p in iter_files(SRC, portable):
            arc = "CellAssay/" + str(rel).replace("\\", "/")
            zi = zipfile.ZipInfo(arc)
            zi.date_time = (2026, 10, 29, 10, 0, 0)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o600 << 16
            z.writestr(zi, p.read_bytes())
            n += 1

    size = out.stat().st_size / 1048576
    print(f"{tag}: {out.name}  {size:.1f} MB  {n} 个文件")
    with zipfile.ZipFile(out) as z:
        bad = z.testzip()
        print("  完整性:", "通过" if bad is None else f"损坏 {bad}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--portable", action="store_true", help="打包离线全量版（含 runtime）")
    args = ap.parse_args()
    build(args.portable)


if __name__ == "__main__":
    main()
