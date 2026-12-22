@echo off
chcp 65001 >nul
setlocal EnableExtensions
title 书童 Pageboy 启动器
cd /d "%~dp0"

REM 以脚本自身所在目录作为项目根目录，不再写死盘符路径。
set "ROOT=%~dp0"
set "PYTHON_EXE="
set "PYTHON_ARGS="

REM 按顺序尝试：项目 venv -> PATH 中的 python -> Windows py -3。
REM 每个候选都会实际执行 Python 3.7+ 探测；损坏的虚拟环境、
REM Microsoft Store 的 python.exe 占位程序会被自动跳过。
call :try_python "%ROOT%backend\venv\Scripts\python.exe"
call :try_python "%ROOT%backend\.venv\Scripts\python.exe"
for /f "delims=" %%P in ('where python 2^>nul') do call :try_python "%%P"
for /f "delims=" %%P in ('where py 2^>nul') do call :try_python_py "%%P"

if not defined PYTHON_EXE (
    echo.
    echo [错误] 未检测到可运行的 Python 解释器，书童 Pageboy 无法启动。
    echo.
    echo 启动器本身需要 Python 3.7+，后端需要 Python 3.11+。
    echo 请安装 Python 3.11 或更高版本：
    echo   https://www.python.org/downloads/
    echo 安装时请勾选 "Add Python to PATH"，然后重新双击本脚本。
    echo.
    echo 如果双击时自动打开了 Microsoft Store，请在：
    echo   设置 ^> 应用 ^> 应用执行别名
    echo 关闭 python.exe / python3.exe 的商店别名，再重新启动。
    echo.
    echo 如果已经创建虚拟环境，请确认下面任一文件存在且能运行：
    echo   "%ROOT%backend\venv\Scripts\python.exe"
    echo   "%ROOT%backend\.venv\Scripts\python.exe"
    echo.
    if not defined CI pause
    exit /b 1
)

if not exist "%ROOT%scripts\launch_pageboy.py" (
    echo.
    echo [错误] 未找到启动器脚本："%ROOT%scripts\launch_pageboy.py"
    echo 请确认本脚本位于仓库根目录，且 scripts 目录完整。
    echo.
    if not defined CI pause
    exit /b 1
)

"%PYTHON_EXE%" %PYTHON_ARGS% "%ROOT%scripts\launch_pageboy.py" %*
set "EXITCODE=%ERRORLEVEL%"

echo.
if not "%EXITCODE%"=="0" (
    echo [失败] 书童 Pageboy 启动失败（退出码 %EXITCODE%）。
    echo 日志目录："%ROOT%logs"
    echo 如果上方没有中文原因，可能是 Python 虚拟环境损坏。
    echo 可尝试删除 backend\venv 后重新创建，详见日志。
    if not defined CI pause
) else (
    echo 完成，窗口将在 5 秒后关闭...
    if not defined CI timeout /t 5 /nobreak >nul 2>&1
)

exit /b %EXITCODE%

:try_python
if defined PYTHON_EXE exit /b 0
if not exist "%~1" exit /b 0
echo "%~1" | findstr /I /C:"\WindowsApps\" >nul
if not errorlevel 1 exit /b 0
"%~1" -c "import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 7) else 1)" >nul 2>&1
if errorlevel 1 exit /b 0
set "PYTHON_EXE=%~1"
exit /b 0

:try_python_py
if defined PYTHON_EXE exit /b 0
if not exist "%~1" exit /b 0
"%~1" -3 -c "import sys; raise SystemExit(0 if sys.version_info[:2] >= (3, 7) else 1)" >nul 2>&1
if errorlevel 1 exit /b 0
set "PYTHON_EXE=%~1"
set "PYTHON_ARGS=-3"
exit /b 0
