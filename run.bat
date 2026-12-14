@echo off
chcp 65001 >nul
setlocal EnableExtensions
title BiliNote 启动器（run.bat）
cd /d "%~dp0"

REM 保留旧入口的 conda 兼容：如果存在 conda 环境 bili，优先在该环境中启动；
REM 否则自动回退到 启动BiliNote.bat（backend\venv / 系统 Python）。
if not exist "%~dp0scripts\launch_bilinote.py" goto :fallback

where conda >nul 2>&1
if errorlevel 1 goto :fallback

conda run -n bili python -c "import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 7) else 1)" >nul 2>&1
if errorlevel 1 (
    echo [提示] 未找到可用的 conda 环境 "bili"，改用默认 Python 启动。
    goto :fallback
)

conda run --no-capture-output -n bili python -c "import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 7) else 1)" >nul 2>&1
if errorlevel 1 goto :conda_buffered

conda run --no-capture-output -n bili python "%~dp0scripts\launch_bilinote.py" %*
exit /b %ERRORLEVEL%

:conda_buffered
conda run -n bili python "%~dp0scripts\launch_bilinote.py" %*
exit /b %ERRORLEVEL%

:fallback
call "%~dp0启动BiliNote.bat" %*
exit /b %ERRORLEVEL%
