"""在真实浏览器里执行页面 JS，验证前端交互链路。

用途：静态读 HTML 只能确认「元素存在」，确认不了「点击是否真的触发了 input」。
本脚本用 Edge 的 CDP（Runtime.evaluate）在真实渲染环境里跑断言。

用法：
    python scripts/ui_probe.py                       # 跑内置检查（服务需已在 8777 运行）
    python scripts/ui_probe.py "document.title"      # 执行任意表达式
    python scripts/ui_probe.py --url http://127.0.0.1:8777/ "1+1"
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

import websocket

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]
PORT = 9223


def _edge() -> str:
    for p in EDGE_CANDIDATES:
        if os.path.exists(p):
            return p
    raise SystemExit("未找到 Edge/Chrome")


class Page:
    def __init__(self, url: str, port: int = PORT):
        self.proc = subprocess.Popen(
            [_edge(), "--headless=new", "--disable-gpu", "--no-first-run",
             f"--remote-debugging-port={port}",
             "--user-data-dir=" + os.path.abspath("outputs/_probe_profile"),
             "--window-size=1400,1000", url],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws_url = None
        for _ in range(40):
            time.sleep(0.4)
            try:
                data = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
                for t in data:
                    if t.get("type") == "page" and url.split("//")[-1].split("/")[0] in t.get("url", ""):
                        ws_url = t["webSocketDebuggerUrl"]
                        break
                if ws_url:
                    break
            except Exception:
                continue
        if not ws_url:
            self.close()
            raise SystemExit("未能连接 CDP")
        self.ws = websocket.create_connection(ws_url, timeout=30)
        self._id = 0

    def ev(self, expr: str, await_promise: bool = False):
        self._id += 1
        self.ws.send(json.dumps({"id": self._id, "method": "Runtime.evaluate",
                                 "params": {"expression": expr, "returnByValue": True,
                                            "awaitPromise": await_promise}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self._id:
                r = msg.get("result", {})
                if "exceptionDetails" in r:
                    return {"error": r["exceptionDetails"].get("text")}
                return r.get("result", {}).get("value")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
        except Exception:
            pass


def builtin_checks(url: str) -> int:
    """验证「选择图片 / 选择文件夹」按钮的点击链路。"""
    page = Page(url)
    fails = 0
    try:
        for _ in range(30):
            if page.ev("typeof pickFiles === 'function'"):
                break
            time.sleep(0.3)

        checks = [
            ("pickFiles 已定义", "typeof pickFiles === 'function'", True),
            ("pickDirectory 已定义", "typeof pickDirectory === 'function'", True),
            ("选择图片 按钮已绑定", "!!document.getElementById('pick').onclick", True),
            ("选择文件夹 按钮已绑定", "!!document.getElementById('pickDir').onclick", True),
            ("dirInput 支持 webkitdirectory",
             "!!document.getElementById('dirInput').webkitdirectory", True),
            ("页面未报错（renderParams 已跑）", "!!document.getElementById('fixed_threshold')", True),
        ]
        for name, expr, want in checks:
            got = page.ev(expr)
            ok = got == want
            fails += 0 if ok else 1
            print(f"  {'PASS' if ok else 'FAIL'}  {name}  -> {got}")

        # 拦截 input.click()，确认真点了按钮后走到哪个 input
        page.ev("""window.__hits=[];
            ['fileInput','dirInput'].forEach(function(id){
              var el=document.getElementById(id);
              el.click=function(){ window.__hits.push(id); };
            });""")
        page.ev("document.getElementById('pickDir').click()")
        time.sleep(1.2)
        hits = page.ev("window.__hits") or []
        ok = "dirInput" in hits
        fails += 0 if ok else 1
        print(f"  {'PASS' if ok else 'FAIL'}  点「选择文件夹」触发 dirInput -> {hits}")

        page.ev("window.__hits=[]")
        page.ev("document.getElementById('pick').click()")
        time.sleep(0.6)
        hits = page.ev("window.__hits") or []
        ok = "fileInput" in hits
        fails += 0 if ok else 1
        print(f"  {'PASS' if ok else 'FAIL'}  点「选择图片」触发 fileInput -> {hits}")
    finally:
        page.close()
        import shutil
        shutil.rmtree("outputs/_probe_profile", ignore_errors=True)
    print(f"\n{'全部通过' if fails == 0 else f'{fails} 项失败'}")
    return 1 if fails else 0


def main():
    args = list(sys.argv[1:])
    url = "http://127.0.0.1:8777/"
    if "--url" in args:
        i = args.index("--url")
        url = args[i + 1]
        del args[i:i + 2]
    if args:
        page = Page(url)
        try:
            time.sleep(1.5)
            print(json.dumps(page.ev(" ".join(args)), ensure_ascii=False))
        finally:
            page.close()
        return 0
    return builtin_checks(url)


if __name__ == "__main__":
    sys.exit(main())
