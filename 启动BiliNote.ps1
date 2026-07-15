# 启动BiliNote.ps1
# 作用：稳定地启动 BiliNote 后端 + 前端，并等它们都就绪后再打开浏览器
# 注意：本脚本会清理系统代理环境变量，防止 Vite 的 HTTP 请求被错误转发到不存在的代理

$env:HTTP_PROXY   = ""
$env:HTTPS_PROXY  = ""
$env:http_proxy   = ""
$env:https_proxy  = ""
$env:ALL_PROXY    = ""
$env:all_proxy    = ""
$env:NO_PROXY     = "localhost,127.0.0.1,192.168.*,10.*,172.16.*,172.17.*,172.18.*,172.19.*,172.20.*,172.21.*,172.22.*,172.23.*,172.24.*,172.25.*,172.26.*,172.27.*,172.28.*,172.29.*,172.30.*,172.31.*"

$root = Split-Path -Parent $MyInvocation.MyCommand.Definition
if (-not $root) { $root = Get-Location }
Set-Location $root

function Wait-For-Url {
    param(
        [string]$Url,
        [int]$MaxSeconds = 60,
        [string]$Name = "服务"
    )
    Write-Host "等待 $Name 就绪（最多 ${MaxSeconds} 秒）..." -ForegroundColor Cyan
    for ($i = 0; $i -lt $MaxSeconds; $i++) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
            if ($resp.StatusCode -eq 200) {
                Write-Host "$Name 已就绪" -ForegroundColor Green
                return $true
            }
        } catch { }
        Start-Sleep -Seconds 1
    }
    Write-Host "$Name ${MaxSeconds} 秒内未就绪，请检查对应窗口里的报错" -ForegroundColor Red
    return $false
}

Write-Host "启动 BiliNote 后端..." -ForegroundColor Cyan
Start-Process powershell -WindowStyle Normal -ArgumentList "-NoExit", "-Command", "cd '$root\backend'; .\venv\Scripts\python.exe main.py"

if (-not (Wait-For-Url -Url "http://127.0.0.1:8483/api/sys_health" -MaxSeconds 60 -Name "后端")) {
    pause
    exit 1
}

Write-Host "启动 BiliNote 前端..." -ForegroundColor Cyan
Start-Process powershell -WindowStyle Normal -ArgumentList "-NoExit", "-Command", "cd '$root\BillNote_frontend'; npm run dev"

if (-not (Wait-For-Url -Url "http://localhost:3015" -MaxSeconds 60 -Name "前端")) {
    pause
    exit 1
}

Write-Host "打开浏览器..." -ForegroundColor Cyan
Start-Process "http://localhost:3015/"

Write-Host "BiliNote 启动完成，请使用浏览器页面" -ForegroundColor Green
Start-Sleep -Seconds 3
