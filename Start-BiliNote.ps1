# Start-BiliNote.ps1
# 包装器：直接运行同目录下的 启动BiliNote.bat
# 用法：双击此文件，或在 PowerShell 里执行：.\Start-BiliNote.ps1

$bat = Join-Path $PSScriptRoot "启动BiliNote.bat"
if (-not (Test-Path $bat)) {
    Write-Host "未找到 $bat" -ForegroundColor Red
    pause
    exit 1
}
Start-Process -FilePath $bat -WorkingDirectory $PSScriptRoot