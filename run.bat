@echo off
chcp 65001 >nul
cd /d "%~dp0"
title CellAssay 科研工具箱 - 请勿关闭此窗口

set "PY=C:\WB2\home\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

rem ---- 依赖自检：齐全则完全不联网 ----
"%PY%" -c "import cv2, skimage, flask, openpyxl, PIL, fastapi, uvicorn, reportlab, multipart" 2>nul
if errorlevel 1 (
  echo.
  echo [提示] 缺少 Python 依赖，需要联网安装一次（之后可完全离线运行）。
  echo        若当前无网络，请先在能上网的机器执行：
  echo            %PY% -m pip install -r requirements.txt
  echo.
  "%PY%" -m pip install -q -r requirements.txt
  if errorlevel 1 (
    echo [错误] 依赖安装失败。程序无法启动。
    echo        这一步是本工具唯一需要联网的环节。
    pause
    exit /b 1
  )
)

rem ---- ImageJ 本体自检：缺失则提示（不自动下载，避免静默联网） ----
if not exist "ij\ij.jar" (
  echo [错误] 缺少 ij\ij.jar（ImageJ 1.54 本体）。
  echo        请把 ij.jar 放到 %~dp0ij\ 目录下，或在有网时运行：
  echo            %PY% scripts\setup_imagej.py
  pause
  exit /b 1
)

echo.
echo ============================================================
echo   全程离线运行：不访问任何外部网络，图片与结果只留在本机
echo   outputs\ 目录内。
echo.
echo   服务启动后请保持此窗口开启。
echo   关闭窗口 = 服务停止，网页会提示 "Failed to fetch"。
echo   停止服务：按 Ctrl+C，或在窗口内直接关闭。
echo ============================================================
echo.

"%PY%" -m cellassay.launcher
echo.
echo 服务已退出。若上方有报错，请截图发我。
pause
