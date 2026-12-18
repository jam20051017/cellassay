"""统一门户：两个板块（细胞实验分析 / 图片查重），各用 iframe 嵌入自己的本地服务。

两个板块各自保留完整的前端与 API，门户只负责切换，不代理、不改写任何请求，
因此任何一方的功能、下载、报告导出都不受影响。
"""
from __future__ import annotations

from flask import Flask, Response, jsonify

app = Flask(__name__)

CELL_URL = "http://127.0.0.1:8777"
DUP_URL = "http://127.0.0.1:8770"


def configure(cell_url: str, dup_url: str) -> None:
    global CELL_URL, DUP_URL
    CELL_URL = cell_url.rstrip("/")
    DUP_URL = dup_url.rstrip("/")


_PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CellAssay · 科研工具箱</title>
<style>
  :root{
    --ink:#1F2430; --sub:#58627A; --mute:#8A94A8; --line:#E3E8F0;
    --accent:#2F5597; --accent-soft:#EEF3FA;
  }
  *{box-sizing:border-box}
  html,body{height:100%;margin:0}
  body{
    font-family:"Microsoft YaHei","PingFang SC","Helvetica Neue",Arial,sans-serif;
    color:var(--ink); background:#F3F5F9; display:flex; flex-direction:column;
    -webkit-font-smoothing:antialiased;
  }
  header{
    height:52px; flex:0 0 52px; display:flex; align-items:center; gap:20px;
    padding:0 18px; background:#fff; border-bottom:1px solid var(--line);
    position:relative; z-index:2;
  }
  .logo{display:flex; align-items:center; gap:9px; font-weight:700; font-size:15px; letter-spacing:.2px; white-space:nowrap}
  .logo svg{color:var(--accent)}
  .logo em{font-style:normal; color:var(--accent)}
  .tabs{display:flex; gap:6px; margin-left:8px}
  .tab{
    border:0; background:transparent; padding:8px 15px; border-radius:9px;
    font-size:13.5px; color:var(--sub); cursor:pointer; font-family:inherit;
    display:flex; align-items:center; gap:7px; transition:background .15s,color .15s;
  }
  .tab:hover{background:var(--accent-soft); color:var(--ink)}
  .tab.on{background:var(--accent); color:#fff; font-weight:600}
  .tab.on:hover{background:var(--accent); color:#fff}
  .spacer{flex:1}
  .open{
    font-size:12px; color:var(--sub); text-decoration:none; padding:6px 11px;
    border:1px solid var(--line); border-radius:8px; white-space:nowrap;
    transition:border-color .15s,color .15s;
  }
  .open:hover{border-color:var(--accent); color:var(--accent)}
  main{position:relative; flex:1; min-height:0; background:#fff}
  .frame{
    position:absolute; inset:0; width:100%; height:100%; border:0; display:none; background:#fff;
  }
  .frame.on{display:block}
  .loading{
    position:absolute; left:50%; top:44%; transform:translate(-50%,-50%);
    display:flex; align-items:center; gap:10px; color:var(--mute); font-size:13px;
    pointer-events:none; opacity:0; transition:opacity .2s;
  }
  .loading.on{opacity:1}
  .spin{
    width:16px; height:16px; border:2px solid var(--line); border-top-color:var(--accent);
    border-radius:50%; animation:sp .8s linear infinite;
  }
  @keyframes sp{to{transform:rotate(360deg)}}
</style>
</head>
<body>
<header>
  <div class="logo">
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 3h6"/><path d="M10 3v6l-5 8a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-8V3"/><path d="M7.5 15h9"/></svg>
    CellAssay <em>科研工具箱</em>
  </div>
  <div class="tabs" role="tablist">
    <button class="tab on" data-tab="cell" role="tab">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="12" r="3"/><path d="M8.6 7.6 15.4 10.5M8.6 16.4 15.4 13.5"/></svg>
      细胞实验分析
    </button>
    <button class="tab" data-tab="dup" role="tab">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><rect x="3" y="3" width="12" height="12" rx="2"/><rect x="9" y="9" width="12" height="12" rx="2"/></svg>
      图片查重
    </button>
  </div>
  <div class="spacer"></div>
  <a class="open" id="openNew" href="#" target="_blank" rel="noopener">在新窗口打开当前板块 ↗</a>
</header>
<main>
  <div id="holder"></div>
  <div class="loading" id="loading"><div class="spin"></div><span>正在加载…</span></div>
</main>
<script>
const URLS = {cell: "__CELL_URL__", dup: "__DUP_URL__"};
const EMBED = {cell: URLS.cell + "/?embed=1", dup: URLS.dup};   // 嵌入门户的地址（细胞板块据此不显示沙箱提示）
const holder = document.getElementById('holder');
const loading = document.getElementById('loading');
const openNew = document.getElementById('openNew');
let current = 'cell';

function show(name, push){
  current = name;
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('on', b.dataset.tab === name));
  let f = document.getElementById('frame-' + name);
  if(!f){
    loading.classList.add('on');
    f = document.createElement('iframe');
    f.id = 'frame-' + name;
    f.className = 'frame';
    f.src = EMBED[name];
    f.title = name === 'cell' ? '细胞实验分析' : '图片查重';
    f.addEventListener('load', () => { if(current === name) loading.classList.remove('on'); });
    holder.appendChild(f);
  } else {
    loading.classList.remove('on');
  }
  document.querySelectorAll('.frame').forEach(x => x.classList.toggle('on', x === f));
  openNew.href = URLS[name];
  try{ localStorage.setItem('cellassay.tab', name); }catch(e){}
  if(push) history.replaceState(null, '', '#' + name);
}

document.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => show(b.dataset.tab, true)));

let init = 'cell';
try{
  const h = (location.hash || '').replace('#', '');
  const saved = localStorage.getItem('cellassay.tab');
  if(h === 'cell' || h === 'dup') init = h;
  else if(saved === 'cell' || saved === 'dup') init = saved;
}catch(e){}
show(init, false);
</script>
</body>
</html>
"""


@app.get("/")
def index():
    html = _PAGE.replace("__CELL_URL__", CELL_URL).replace("__DUP_URL__", DUP_URL)
    resp = Response(html, mimetype="text/html; charset=utf-8")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/health")
def health():
    return jsonify({"ok": True, "cell": CELL_URL, "dup": DUP_URL})


if __name__ == "__main__":
    import os

    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8888")),
            debug=False, threaded=True, use_reloader=False)
