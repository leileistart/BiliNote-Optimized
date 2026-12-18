@echo off
chcp 65001 >nul
setlocal
title BiliNote GPU Pack Installer

echo =========================================
echo    BiliNote GPU Pack Installer
echo    cuDNN 9 + cuBLAS 12, no NVIDIA account
echo =========================================
echo.
echo  The installer looks for BiliNote in your
echo  LocalAppData folder first. If it cannot
echo  find it, drag the install folder here.
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-gpu-pack.ps1" -NoPause %*
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="0" (
    echo [OK] Done. Go back to BiliNote - Settings - and click Re-check.
) else (
    echo [x] Installation failed. Please screenshot the messages above.
)
echo.
pause
endlocal
