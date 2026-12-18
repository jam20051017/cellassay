"""统一入口：一次启动三个本地服务，打开一个门户页（两个板块）。

  门户       PORT           默认 8888   CellAssay 科研工具箱（板块切换）
  细胞实验   CELLASSAY_PORT 默认 8777
  图片查重   DUP_PORT       默认 8770

三个服务跑在同一进程的三个线程里，关掉窗口即全部停止。
环境变量 NO_BROWSER=1 时不自动打开浏览器。
"""
from __future__ import annotations

import os
import socket
import threading
import time
import urllib.request
import webbrowser


def _port_free(port: int) -> bool:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.settimeout(0.25)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            return False
    finally:
        probe.close()
    test = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        test.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        test.close()


def _free_port(start: int, span: int = 40) -> int:
    for p in range(start, start + span):
        if _port_free(p):
            return p
    return start


def _wait_ready(url: str, timeout: float = 30.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as r:
                if r.status < 500:
                    return True
        except Exception:
            time.sleep(0.2)
    return False


def _open_later(url: str) -> None:
    time.sleep(1.0)
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main() -> None:
    want_browser = os.environ.get("NO_BROWSER") not in ("1", "true", "True")
    os.environ["NO_BROWSER"] = "1"               # 子服务不各自开浏览器，由门户统一打开

    portal_port = _free_port(int(os.environ.get("PORT", "8888")))
    cell_port = _free_port(int(os.environ.get("CELLASSAY_PORT", "8777")))
    dup_port = _free_port(int(os.environ.get("DUP_PORT", "8770")))

    cell_url = f"http://127.0.0.1:{cell_port}"
    dup_url = f"http://127.0.0.1:{dup_port}"
    portal_url = f"http://127.0.0.1:{portal_port}"

    # 1) 细胞实验分析（Flask）
    from . import app as cell_mod
    from werkzeug.serving import make_server

    cell_srv = make_server("127.0.0.1", cell_port, cell_mod.app, threaded=True)
    threading.Thread(target=cell_srv.serve_forever, name="cellassay", daemon=True).start()

    # 2) 图片查重（FastAPI + uvicorn，独立线程里用 asyncio.run 跑 serve）
    import asyncio

    import uvicorn
    from .dup import service as dup_mod

    def _run_dup() -> None:
        cfg = uvicorn.Config(dup_mod.app, host="127.0.0.1", port=dup_port,
                             log_level="warning", access_log=False)
        srv = uvicorn.Server(cfg)
        asyncio.run(srv.serve())

    threading.Thread(target=_run_dup, name="dup", daemon=True).start()

    # 两个板块都就绪后再开门户，避免首屏 iframe 打开时对端还在启动
    _wait_ready(cell_url + "/health")
    _wait_ready(dup_url + "/api/items")

    # 3) 门户（Flask，主线程）
    from . import portal

    portal.configure(cell_url, dup_url)
    print("\n  CellAssay 科研工具箱 已启动", flush=True)
    print(f"  → {portal_url}    （Ctrl+C 退出）", flush=True)
    print(f"     板块一 细胞实验分析 {cell_url}", flush=True)
    print(f"     板块二 图片查重     {dup_url}\n", flush=True)

    if want_browser:
        threading.Thread(target=_open_later, args=(portal_url,), daemon=True).start()

    portal.app.run(host="127.0.0.1", port=portal_port, debug=False,
                   threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
