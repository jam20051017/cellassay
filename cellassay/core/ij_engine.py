"""调用本地 ImageJ（ij.jar）执行阈值分割与颗粒分析。

与 Python 复刻不同，这里直接使用 ImageJ 自己的 AutoThresholder、
EDM.toWatershed、ParticleAnalyzer，结果与软件操作逐位一致。
"""
from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IJ_DIR = os.path.join(ROOT, "ij")
IJ_JAR = os.path.join(IJ_DIR, "ij.jar")
RUNNER = os.path.join(IJ_DIR, "IJRunner.class")

_EXT = ".exe" if os.name == "nt" else ""

METHODS = ["Default", "Default", "Huang", "Intermodes", "IsoData", "Li", "MaxEntropy",
           "Mean", "MinError", "Minimum", "Moments", "Percentile", "RenyiEntropy",
           "Shanbhag", "Triangle", "Yen"]


class ImageJError(RuntimeError):
    pass


def _java() -> str | None:
    """按优先级找 java：显式指定 > 项目自带 runtime > 系统 PATH。"""
    for key in ("CELLASSAY_JAVA", "JAVA_HOME"):
        val = os.environ.get(key)
        if not val:
            continue
        cand = val if os.path.isfile(val) else os.path.join(val, "bin", "java" + _EXT)
        if os.path.isfile(cand):
            return cand
    bundled = os.path.join(ROOT, "runtime", "jre", "home", "bin", "java" + _EXT)
    if os.path.isfile(bundled):
        return bundled
    alt = os.path.join(ROOT, "runtime", "jre", "bin", "java" + _EXT)
    if os.path.isfile(alt):
        return alt
    return shutil.which("java")


def available() -> bool:
    return bool(_java() and os.path.exists(IJ_JAR) and os.path.exists(RUNNER))


@functools.lru_cache(maxsize=1)
def info() -> dict:
    if not available():
        return {"ok": False, "reason": "未找到 java 或 ij/ij.jar（请先运行 scripts/setup_imagej.py）"}
    return {"ok": True, "java": _java(), "jar": IJ_JAR,
            "banner": "ImageJ 1.54 · AutoThresholder / EDM.toWatershed / ParticleAnalyzer 已就绪"}


def run(files: list[str], *, method: str = "Default", fixed: int = -1,
        watershed: bool = True, exclude: bool = True, dark: bool = True,
        min_size: float = 0.0, max_size: float | None = None,
        min_circ: float = 0.0, max_circ: float = 1.0,
        blur: float = 0.0, median: int = 0) -> dict[str, dict]:
    """调用 ImageJ 处理一批图片，返回 {文件名: {t, fg, n, areaSum, areaMax}}。"""
    if not available():
        raise ImageJError("ImageJ 未就绪：缺少 ij/ij.jar 或 java 可执行文件")

    cp = f"{IJ_DIR}{os.pathsep}{IJ_JAR}"
    args = [_java(), "-Xmx4g", "-Djava.awt.headless=true", "-cp", cp, "IJRunner",
            f"method={method}", f"watershed={1 if watershed else 0}",
            f"exclude={1 if exclude else 0}", f"dark={1 if dark else 0}",
            f"min={min_size:g}",
            f"max={'Infinity' if max_size is None else format(max_size, 'g')}",
            f"minCirc={min_circ:g}", f"maxCirc={max_circ:g}"]
    if fixed >= 0:
        args.append(f"fixed={fixed}")
    if blur > 0:
        args.append(f"blur={blur:g}")
    if median > 0:
        args.append(f"median={median}")
    args += files

    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=1800)
    if proc.returncode != 0:
        raise ImageJError(f"ImageJ 执行失败：{(proc.stderr or '').strip()[-300:]}")

    out: dict[str, dict] = {}
    for line in proc.stdout.splitlines():
        if "\t" not in line:
            continue
        parts = line.split("\t")
        name = parts[0]
        kv = {}
        for p in parts[1:]:
            if "=" in p:
                k, v = p.split("=", 1)
                try:
                    kv[k] = float(v) if "." in v else int(v)
                except ValueError:
                    kv[k] = v
        if "ERROR" in kv:
            out[name] = {"error": kv["ERROR"]}
        else:
            out[name] = kv
    return out


def scan_threshold(path: str, t0: int = 0, t1: int = 255, step: int = 1, **kw) -> list[tuple[int, int, float]]:
    """扫描阈值，返回 [(t, n, areaSum), ...]。"""
    if not available():
        raise ImageJError("ImageJ 未就绪")
    cp = f"{IJ_DIR}{os.pathsep}{IJ_JAR}"
    args = [_java(), "-Xmx4g", "-Djava.awt.headless=true", "-cp", cp, "IJRunner",
            f"watershed={1 if kw.get('watershed', True) else 0}",
            f"exclude={1 if kw.get('exclude', True) else 0}",
            f"min={kw.get('min_size', 0):g}",
            f"max={'Infinity' if kw.get('max_size') is None else format(kw['max_size'], 'g')}",
            f"scanT={t0}:{t1}:{step}", path]
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=1800)
    rows = []
    for line in proc.stdout.splitlines():
        if "\tn=" in line:
            p = dict(part.split("=", 1) for part in line.split("\t") if "=" in part)
            rows.append((int(p["t"]), int(p["n"]), float(p["areaSum"])))
    return rows


def analyze(files: list[str], out_dir: str, *, method: str = "Default", fixed: int = -1,
            dark: bool = True, watershed: bool = True, exclude: bool = True,
            holes: bool = False, min_size: float = 0.0, max_size: float | None = None,
            min_circ: float = 0.0, max_circ: float = 1.0,
            blur: float = 0.0, median: int = 0, bg: float = 0.0,
            delta: int = 0,
            overlay_max: int = 1600, timeout: int = 1800) -> dict[str, dict]:
    """全 ImageJ 流水线：每张图产出 JSON（含逐对象数据）、叠加图与掩膜。

    阈值只有两种来源：fixed >= 0 用指定整数，fixed == -1 用 AutoThresholder。
    ImageJ 的阈值本身是整数，这里不做任何浮点或拟合处理。
    返回 {文件名: JSON 内容}；overlay / mask 为 out_dir 内的相对文件名。
    """
    if not available():
        raise ImageJError("ImageJ 未就绪：缺少 ij/ij.jar 或 java 可执行文件")
    os.makedirs(out_dir, exist_ok=True)
    cp = f"{IJ_DIR}{os.pathsep}{IJ_JAR}"
    args = [_java(), "-Xmx4g", "-Djava.awt.headless=true", "-cp", cp, "IJRunner",
            f"out={out_dir}", f"method={method}", f"fixed={fixed}",
            f"dark={1 if dark else 0}", f"watershed={1 if watershed else 0}",
            f"exclude={1 if exclude else 0}", f"holes={1 if holes else 0}",
            f"min={min_size:g}",
            f"max={'Infinity' if max_size is None else format(max_size, 'g')}",
            f"minCirc={min_circ:g}", f"maxCirc={max_circ:g}",
            f"blur={blur:g}", f"median={median}", f"bg={bg:g}",
            f"delta={int(delta)}",
            f"overlayMax={overlay_max}"] + list(files)
    proc = subprocess.run(args, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)
    out: dict[str, dict] = {}
    for f in files:
        name = os.path.basename(f)
        stem = os.path.splitext(name)[0]
        jp = os.path.join(out_dir, stem + ".json")
        if os.path.exists(jp):
            with open(jp, encoding="utf-8") as fh:
                out[name] = json.load(fh)
        else:
            out[name] = {"file": name, "error": (proc.stdout or proc.stderr or "无输出").strip()[-400:]}
    return out
