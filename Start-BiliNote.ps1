# Start-BiliNote.ps1
# Start BiliNote backend + frontend, wait until both are ready, then open browser.
# This script clears system proxy env vars to stop Vite from forwarding local HTTP to a broken proxy.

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
        [string]$Name = "service"
    )
    Write-Host "Waiting for $Name ready (max ${MaxSeconds}s)..." -ForegroundColor Cyan
    for ($i = 0; $i -lt $MaxSeconds; $i++) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
            if ($resp.StatusCode -eq 200) {
                Write-Host "$Name is ready" -ForegroundColor Green
                return $true
            }
        } catch { }
        Start-Sleep -Seconds 1
    }
    Write-Host "$Name not ready within ${MaxSeconds}s, check the window for errors" -ForegroundColor Red
    return $false
}

Write-Host "Starting BiliNote backend..." -ForegroundColor Cyan
Start-Process powershell -WindowStyle Normal -ArgumentList "-NoExit", "-Command", "cd '$root\backend'; .\venv\Scripts\python.exe main.py"

if (-not (Wait-For-Url -Url "http://127.0.0.1:8483/api/sys_health" -MaxSeconds 60 -Name "backend")) {
    pause
    exit 1
}

Write-Host "Starting BiliNote frontend..." -ForegroundColor Cyan
Start-Process powershell -WindowStyle Normal -ArgumentList "-NoExit", "-Command", "cd '$root\BillNote_frontend'; npm run dev"

if (-not (Wait-For-Url -Url "http://localhost:3015" -MaxSeconds 60 -Name "frontend")) {
    pause
    exit 1
}

Write-Host "Opening browser..." -ForegroundColor Cyan
Start-Process "http://localhost:3015/"

Write-Host "BiliNote started, please use the browser page" -ForegroundColor Green
Start-Sleep -Seconds 3
