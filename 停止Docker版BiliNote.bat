@echo off
chcp 65001 >nul
title BiliNote (Docker GPU版) 停止器
cd /d "%~dp0"

if not exist "%~dp0docker-compose.gpu.yml" (
    echo.
    echo [错误] 未找到 docker-compose.gpu.yml。
    echo 请确认本脚本位于仓库根目录。
    echo.
    pause
    exit /b 1
)

echo 正在停止 BiliNote（GPU版）容器...
docker compose -f docker-compose.gpu.yml down
if errorlevel 1 (
    echo.
    echo [错误] 停止 Docker 容器失败，请查看上方输出。
    echo.
    pause
    exit /b 1
)
echo.
echo 已停止。想再用时双击 "启动Docker版BiliNote.bat" 即可。
echo （直接关掉 Docker Desktop 软件也行，效果一样）
pause
