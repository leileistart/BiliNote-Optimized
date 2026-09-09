@echo off
chcp 65001 >nul

echo =========================================
echo   BiliNote 启动中，请稍候...
echo =========================================
echo.

REM 清空代理，避免本地请求被失效梯子代理截走
set "HTTP_PROXY="
set "HTTPS_PROXY="
set "http_proxy="
set "https_proxy="
set "ALL_PROXY="
set "all_proxy="
set "NO_PROXY=localhost,127.0.0.1"

echo [1/3] 正在启动后端服务 (8483)...
start /b "" "D:\BiliNote-master\backend\venv\Scripts\python.exe" "D:\BiliNote-master\backend\main.py"

echo       等待后端就绪...
:wait_backend
timeout /t 3 /nobreak >nul
powershell -command "try { $r=Invoke-WebRequest -Uri 'http://127.0.0.1:8483/api/sys_health' -TimeoutSec 2 -UseBasicParsing; if($r.StatusCode -eq 200){exit 0} else {exit 1} } catch { exit 1 }"
if errorlevel 1 goto wait_backend
echo       后端已就绪！

echo [2/3] 正在启动前端服务 (3015)...
start "frontend" /b /D "D:\BiliNote-master\BillNote_frontend" "npm" "run" "dev"

echo       等待前端就绪...
:wait_frontend
timeout /t 3 /nobreak >nul
powershell -command "try { $r=Invoke-WebRequest -Uri 'http://localhost:3015' -TimeoutSec 2 -UseBasicParsing; if($r.StatusCode -eq 200){exit 0} else {exit 1} } catch { exit 1 }"
if errorlevel 1 goto wait_frontend
echo       前端已就绪！

echo [3/3] 正在打开浏览器...
start http://localhost:3015/

echo.
echo =========================================
echo   启动完成！浏览器已打开 http://localhost:3015
echo   后台服务持续运行中，关闭此窗口不会停止服务。
echo   日志位置: backend\run_backend.log / BillNote_frontend\run_frontend.log
echo =========================================
timeout /t 5 /nobreak >nul