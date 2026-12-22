@echo off
chcp 65001 >nul
title 书童 Pageboy（Docker GPU版）启动器
cd /d "%~dp0"

if not exist "%~dp0docker-compose.gpu.yml" (
    echo.
    echo [错误] 未找到 docker-compose.gpu.yml。
    echo 请确认本脚本位于仓库根目录。
    echo.
    pause
    exit /b 1
)

echo 正在检查 Docker 是否已启动...
docker info >nul 2>&1
if errorlevel 1 (
    echo.
    echo [提示] Docker 还没启动！
    echo 请先打开桌面上的 "Docker Desktop" 软件，
    echo 等它左下角变成绿色 "Engine running"（引擎运行中）后，
    echo 再双击本脚本。
    echo.
    pause
    exit /b 1
)

echo Docker 已就绪，正在启动 书童 Pageboy（GPU版，会用你的 RTX 4080）...
docker compose -f docker-compose.gpu.yml up -d
if errorlevel 1 (
    echo.
    echo [错误] Docker 启动失败，请查看上方输出。
    echo 常见原因：Docker Desktop 未完全启动、端口被占用、镜像拉取失败。
    echo.
    pause
    exit /b 1
)

echo.
echo 启动命令已发出，稍等十几秒让后端准备就绪。
echo 马上帮你打开网页 http://localhost:3015 ...
timeout /t 12 >nul
start http://localhost:3015
echo.
echo 如果网页打不开，稍等片刻刷新，或重新双击本脚本。
pause
