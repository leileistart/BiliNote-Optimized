# 启动BiliNote.ps1
# PowerShell 入口包装器：真正的检查与启动逻辑在 scripts\launch_bilinote.py，
# 与 启动BiliNote.bat 共用，避免两份逻辑逐渐不一致。
$ErrorActionPreference = "Stop"

$bat = Join-Path $PSScriptRoot "启动BiliNote.bat"
if (-not (Test-Path -LiteralPath $bat)) {
    Write-Host "未找到启动脚本：$bat" -ForegroundColor Red
    Write-Host "请确认本文件位于仓库根目录。" -ForegroundColor Red
    exit 1
}

try {
    & $bat @args
    $exitCode = $LASTEXITCODE
} catch {
    Write-Host "启动失败：$_" -ForegroundColor Red
    exit 1
}

if ($null -eq $exitCode) { $exitCode = 0 }
exit $exitCode
