# Start-BiliNote.ps1
# 包装器：直接运行同目录下的 启动BiliNote.bat
# 用法：双击此文件，或在 PowerShell 里执行：.\Start-BiliNote.ps1
$ErrorActionPreference = "Stop"

$bat = Join-Path $PSScriptRoot "启动BiliNote.bat"
if (-not (Test-Path -LiteralPath $bat)) {
    Write-Host "未找到 $bat" -ForegroundColor Red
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
