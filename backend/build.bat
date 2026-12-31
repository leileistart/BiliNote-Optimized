@echo off
setlocal enabledelayedexpansion

REM 切换到脚本所在目录的上级，也就是项目根目录
cd /d %~dp0..
echo 当前工作目录：%cd%

REM 清理旧的构建
echo 清理旧的构建...
if exist backend\dist rmdir /s /q backend\dist
if exist backend\build rmdir /s /q backend\build
if exist BillNote_frontend\src-tauri\bin rmdir /s /q BillNote_frontend\src-tauri\bin
echo 清理完成。

REM 重新创建 Tauri 需要的目录结构
mkdir BillNote_frontend\src-tauri\bin

REM 获取 Rust 的 target triple（适配 Tauri 对应平台）
for /f "tokens=2 delims=:" %%A in ('rustc -Vv ^| findstr "host"') do (
    set "TARGET_TRIPLE=%%A"
)
set "TARGET_TRIPLE=%TARGET_TRIPLE: =%"
echo Detected target triple: %TARGET_TRIPLE%


REM --- 核心修改部分开始 ---

REM 步骤 1: 为了避免 PyInstaller 的解析歧义，我们先手动复制文件
echo 为打包准备 .env 文件...
copy .env.example backend\.env

REM 步骤 2: 执行 PyInstaller 打包，直接添加已存在的 .env 文件
REM gpu_pack\manifest.json 必须随包：设置页「设备与性能」的 GPU 检测、缺失清单与
REM 下载源提示都读它；不打进去的话安装后只能退化到兜底 DLL 清单。
REM --collect-all chromadb 必须随包：chromadb 1.5.x 通过 importlib 动态加载
REM chromadb.telemetry.product.posthog 与 chromadb.api.rust，漏收会导致问答「索引失败」。
echo 开始 PyInstaller 打包...
pyinstaller ^
  -y ^
  --name PageboyBackend ^
  --paths backend ^
  --distpath BillNote_frontend\src-tauri\bin ^
  --workpath backend\build ^
  --specpath backend ^
  --hidden-import uvicorn ^
  --hidden-import fastapi ^
  --hidden-import starlette ^
  --collect-all chromadb ^
  --add-data "app\db\builtin_providers.json;." ^
  --add-data "app\gpt\extras_guard_rules.json;app\gpt" ^
  --add-data "gpu_pack\manifest.json;gpu_pack" ^
  --add-data ".env;." ^
  backend\main.py

REM 步骤 3: 清理在项目根目录创建的临时 .env 文件
echo 清理临时的 .env 文件...
del backend\.env

REM --- 核心修改部分结束 ---


REM 重命名生成的可执行文件为符合 Tauri 要求的名称
move /Y BillNote_frontend\src-tauri\bin\PageboyBackend\PageboyBackend.exe BillNote_frontend\src-tauri\bin\PageboyBackend\PageboyBackend-%TARGET_TRIPLE%.exe

REM FR-23: 独立打包 pageboy-mcp.exe（stdio 服务；只依赖 httpx + 标准库，不带后端依赖树）
REM cli.client 也是独立模块，PyInstaller 会顺着 import 打进 cli 包；体积预算增量 ≤ 25MB
echo 开始打包 pageboy-mcp.exe...
pyinstaller ^
  -y ^
  --onefile ^
  --name pageboy-mcp ^
  --paths backend ^
  --distpath BillNote_frontend\src-tauri\bin\mcp ^
  --workpath backend\build_mcp ^
  --specpath backend ^
  --hidden-import httpx ^
  backend\integrations\mcp_server.py
if not exist BillNote_frontend\src-tauri\bin\mcp\pageboy-mcp.exe (
  echo MCP 打包失败：未产出 pageboy-mcp.exe
  exit /b 1
)
REM Tauri externalBin 约定：产物需带 target triple 后缀（与 PageboyBackend 同规则）
move /Y BillNote_frontend\src-tauri\bin\mcp\pageboy-mcp.exe BillNote_frontend\src-tauri\bin\mcp\pageboy-mcp-%TARGET_TRIPLE%.exe

echo PyInstaller 打包完成：
dir BillNote_frontend\src-tauri\bin\PageboyBackend

echo 请检查 BillNote_frontend\src-tauri\bin\PageboyBackend 目录，确认其中包含了名为 .env 的【文件】。
echo 并确认 _internal\gpu_pack\manifest.json 已随包（设置页 GPU 检测与下载源提示依赖它）。

endlocal