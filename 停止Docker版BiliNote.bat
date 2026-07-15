@echo off
chcp 65001 >nul
title BiliNote (Docker GPU版) 停止器
cd /d D:\BiliNote-master
echo 正在停止 BiliNote（GPU版）容器...
docker compose -f docker-compose.gpu.yml down
echo.
echo 已停止。想再用时双击 "启动Docker版BiliNote.bat" 即可。
echo （直接关掉 Docker Desktop 软件也行，效果一样）
pause
