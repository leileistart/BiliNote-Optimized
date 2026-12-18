@echo off
chcp 65001 >nul
setlocal
title BiliNote - 安装 GPU 加速包

echo =========================================
echo    BiliNote GPU 加速包 一键安装
echo    （cuDNN 9 + cuBLAS 12，无需 NVIDIA 账号）
echo =========================================
echo.
echo  提示：脚本会自动找 %LOCALAPPDATA%\BiliNote；
echo        找不到时会让你把安装目录拖进窗口。
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0安装GPU加速包.ps1" -NoPause %*
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="0" (
    echo [OK] 安装完成。现在回到 BiliNote 的「设置」页点「重新检测」。
) else (
    echo [x] 安装没有成功，请把上面的提示内容截图反馈。
)
echo.
pause
endlocal
