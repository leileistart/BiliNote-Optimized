# ============================================================================
#  安装GPU加速包.ps1  —— 给 BiliNote 桌面版补齐 cuDNN 9 / cuBLAS 12 运行库
#
#  做什么：从 PyPI 公开包 nvidia-cudnn-cu12(9.x) / nvidia-cublas-cu12(12.x)
#          下载 Windows x64 wheel（本质是 zip），只取出 bin\*.dll，
#          复制到 <安装目录>\_internal\cudnn\bin 与 _internal\cublas\bin。
#          不需要注册 NVIDIA 开发者账号，不需要管理员权限。
#  用法：  双击同目录的 install-gpu-pack.bat；或
#          powershell -NoProfile -ExecutionPolicy Bypass -File .\install-gpu-pack.ps1
#  参数：  -InstallDir <目录>   手动指定安装目录（也可把目录/程序拖到 bat 上）
#          -CudnnVersion / -CublasVersion  固定版本（默认自动取最新 9.x / 12.x）
# ============================================================================
[CmdletBinding()]
param(
    [string]$InstallDir,
    [string]$CudnnVersion,
    [string]$CublasVersion,
    [switch]$NoPause
)

$ErrorActionPreference = 'Stop'
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
} catch { }

# 清单：目标目录 + 安装后必须存在的 DLL（名字取自 wheel 内实际文件名）
$Packages = @(
    [pscustomobject]@{
        Key      = 'cudnn'
        PyName   = 'nvidia-cudnn-cu12'
        Major    = 9
        Dest     = '_internal\cudnn\bin'
        Mirror   = '_internal\nvidia\cudnn\bin'   # 兼容 site-packages 版目录约定，存在才镜像
        Required = @('cudnn64_9.dll', 'cudnn_ops64_9.dll', 'cudnn_cnn64_9.dll')
        Fixed    = $CudnnVersion
    }
    [pscustomobject]@{
        Key      = 'cublas'
        PyName   = 'nvidia-cublas-cu12'
        Major    = 12
        Dest     = '_internal\cublas\bin'
        Mirror   = '_internal\nvidia\cublas\bin'
        Required = @('cublas64_12.dll', 'cublasLt64_12.dll')
        Fixed    = $CublasVersion
    }
)

$script:TempRoot = $null
$script:ExitCode = 1

# ---------------------------- 输出 / 报错 ----------------------------
function Write-Step($n, $text) { Write-Host ""; Write-Host "[$n] $text" -ForegroundColor Cyan }
function Write-OK($text)       { Write-Host "    [OK] $text" -ForegroundColor Green }
function Write-Note($text)     { Write-Host "    - $text" -ForegroundColor DarkGray }
function Write-Warn2($text)    { Write-Host "    [!] $text" -ForegroundColor Yellow }

function Stop-Fail {
    param([string]$Reason, [string]$Hint)
    Write-Host ""
    Write-Host "[x] 安装失败：$Reason" -ForegroundColor Red
    if ($Hint) { Write-Host "    怎么办：$Hint" -ForegroundColor Yellow }
    throw 'BILINOTE_GPUPACK_FAILED'
}

# ---------------------------- 安装目录 ----------------------------
function Test-BiliNoteDir {
    param([string]$Path)
    if (-not $Path) { return $false }
    $Path = [Environment]::ExpandEnvironmentVariables($Path.Trim().Trim('"')).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) { return $false }
    # 2.5.x 桌面版是 PyInstaller onedir：程序 exe 与 _internal 目录并列
    $hasExe = @(Get-ChildItem -LiteralPath $Path -Filter 'BiliNote*.exe' -File -ErrorAction SilentlyContinue).Count -gt 0
    return ($hasExe -and (Test-Path -LiteralPath (Join-Path $Path '_internal')))
}

function Resolve-BiliNoteDir {
    if ($InstallDir) {
        $p = [Environment]::ExpandEnvironmentVariables($InstallDir.Trim().Trim('"'))
        if (Test-Path -LiteralPath $p -PathType Leaf) { $p = Split-Path -Parent $p }   # 允许拖入 exe
        if (-not (Test-BiliNoteDir $p)) {
            Stop-Fail "这个路径不像 BiliNote 的安装目录：$p" `
                "目录里应当有 BiliNote*.exe 和 _internal 文件夹。默认位置是 $($env:LOCALAPPDATA)\BiliNote"
        }
        return $p.TrimEnd('\')
    }

    $candidates = @()
    if ($env:LOCALAPPDATA) { $candidates += (Join-Path $env:LOCALAPPDATA 'BiliNote') }
    if ($env:ProgramFiles) { $candidates += (Join-Path $env:ProgramFiles 'BiliNote') }
    foreach ($c in $candidates) {
        if (Test-BiliNoteDir $c) { return $c.TrimEnd('\') }
    }

    Write-Host ""
    Write-Warn2 "没在默认位置找到 BiliNote：$($env:LOCALAPPDATA)\BiliNote"
    Write-Host "    请把 BiliNote 的安装文件夹（或 BiliNote.exe 本身）拖到本窗口，再按回车。" -ForegroundColor Yellow
    for ($i = 0; $i -lt 3; $i++) {
        $typed = Read-Host "    路径（回车跳过直接退出）"
        if (-not $typed) { break }
        $typed = [Environment]::ExpandEnvironmentVariables($typed.Trim().Trim('"'))
        if (Test-Path -LiteralPath $typed -PathType Leaf) { $typed = Split-Path -Parent $typed }
        if (Test-BiliNoteDir $typed) { return $typed.TrimEnd('\') }
        Write-Warn2 "不是有效目录（缺 BiliNote*.exe 或 _internal）：$typed"
    }
    Stop-Fail "没有拿到有效的安装目录" `
        "打开资源管理器，地址栏输入 %LOCALAPPDATA%\BiliNote 回车，就能看到安装目录；找不到说明 BiliNote 可能没装在本机。"
}

# ---------------------------- 环境检查 ----------------------------
function Assert-AppClosed {
    $proc = Get-Process -Name 'BiliNoteBackend', 'BiliNote' -ErrorAction SilentlyContinue
    for ($i = 0; $i -lt 3 -and $proc; $i++) {
        Write-Warn2 "检测到 BiliNote 正在运行，DLL 会被占用，无法覆盖。"
        Write-Host "    请完全退出 BiliNote（含右下角托盘图标），然后按回车继续…" -ForegroundColor Yellow
        Read-Host | Out-Null
        $proc = Get-Process -Name 'BiliNoteBackend', 'BiliNote' -ErrorAction SilentlyContinue
    }
    if ($proc) {
        Stop-Fail "BiliNote 仍在运行（进程 $($proc[0].ProcessName)）" `
            "在任务管理器里结束 BiliNoteBackend.exe / BiliNote.exe 后重新运行本脚本。"
    }
}

function Assert-Writable {
    param([string]$Dir)
    $probe = Join-Path $Dir ".gpupack_write_test_$([guid]::NewGuid().ToString('N').Substring(0,6))"
    try {
        Set-Content -LiteralPath $probe -Value 'ok' -Encoding ASCII -ErrorAction Stop
        Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
    } catch {
        Stop-Fail "没有写入权限：$Dir" `
            "如果 BiliNote 装在 Program Files 下，请右键「install-gpu-pack.bat」选择「以管理员身份运行」；否则换用安装时装它的那个 Windows 账号。"
    }
}

function Get-FreeMB {
    param([string]$Path)
    try {
        $root = [System.IO.Path]::GetPathRoot((Resolve-Path -LiteralPath $Path).ProviderPath)
        $d = New-Object System.IO.DriveInfo($root)
        return [int]($d.AvailableFreeSpace / 1MB)
    } catch { return -1 }
}

# ---------------------------- 网络 ----------------------------
function Get-ProxyForCurl {
    # 有 http(s)_proxy 环境变量时 curl 自己会读，不再干预
    if ($env:https_proxy -or $env:HTTPS_PROXY -or $env:http_proxy -or $env:HTTP_PROXY) { return $null }
    try {
        $k = Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' -ErrorAction Stop
        if ($k.ProxyEnable -eq 1 -and $k.ProxyServer) {
            $p = [string]$k.ProxyServer
            if ($p -match '(?i)(^|;)\s*http=([^;]+)') { $p = $Matches[2] }
            if ($p -notmatch '^[a-zA-Z][a-zA-Z0-9]*://') { $p = 'http://' + $p }
            return $p
        }
    } catch { }
    return $null
}

function Get-RemoteFile {
    param([string]$Url, [string]$OutFile, [string]$Label, [string]$Proxy)
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        $argList = @('-L', '--fail', '--show-error', '--retry', '3', '--retry-delay', '2', '-A', 'BiliNote-GpuPack/1.0')
        if ($Proxy) { $argList += @('--proxy', $Proxy) }
        if (Test-Path -LiteralPath $OutFile) { $argList += @('-C', '-') }   # 断点续传
        $argList += @('-o', $OutFile, $Url)
        $rc = 0
        for ($attempt = 1; $attempt -le 2; $attempt++) {
            & $curl.Source @argList
            $rc = $LASTEXITCODE
            if ($rc -eq 0) { return }
            if ($rc -eq 22 -or $attempt -ge 2) { break }   # 服务器明确拒绝时不必重试
            Write-Warn2 "下载中断（curl 代码 $rc），3 秒后续传…"
            Start-Sleep -Seconds 3
        }
        $map = @{
            5  = '代理服务器连不上'
            6  = '域名解析失败（DNS）'
            7  = '连不上下载服务器'
            22 = '服务器返回错误（文件不存在或访问被拒绝）'
            28 = '下载超时'
            35 = 'HTTPS/TLS 握手失败'
            56 = '网络连接被中断'
        }
        $why = $map[[int]$rc]
        if (-not $why) { $why = "curl 返回代码 $rc" }
        Stop-Fail "下载 $Label 失败：$why" `
            "先在浏览器打开 https://pypi.org 确认能上网；公司网络/代理需要放行 pypi.org 与 files.pythonhosted.org，或换手机热点再试。"
    }

    # 老系统没有 curl.exe 时退回 .NET 下载（无进度条）
    try {
        (New-Object System.Net.WebClient).DownloadFile($Url, $OutFile)
    } catch {
        Stop-Fail "下载 $Label 失败：$($_.Exception.Message)" "检查网络/代理后重试。"
    }
}

function Resolve-Wheel {
    param([string]$Package, [int]$Major, [string]$FixedVersion)
    $uri = "https://pypi.org/pypi/$Package/json"
    try {
        $meta = Invoke-RestMethod -Uri $uri -TimeoutSec 60
    } catch {
        Stop-Fail "查询 PyPI 失败（$Package）：$($_.Exception.Message)" `
            "多半是网络/DNS 问题；也可在浏览器打开 $uri 看是否能访问。"
    }

    $versions = @()
    if ($FixedVersion) {
        if (@($meta.releases.PSObject.Properties.Name) -notcontains $FixedVersion) {
            Stop-Fail "PyPI 上没有 $Package $FixedVersion" "去掉版本参数，让脚本自动挑最新的 $Major.x。"
        }
        $versions = @($FixedVersion)
    } else {
        $versions = @($meta.releases.PSObject.Properties.Name | Where-Object { $_ -match "^$Major\.\d+(\.\d+)*$" })
        $versions = @($versions | Sort-Object -Property @{ Expression = { try { [version]$_ } catch { [version]'0.0.0.0' } } } -Descending)
    }

    foreach ($v in $versions) {
        $files = $meta.releases.PSObject.Properties[$v].Value
        $f = $files | Where-Object { $_.filename -like '*-win_amd64.whl' -and -not $_.yanked } | Select-Object -First 1
        if ($f) {
            return [pscustomobject]@{
                Version  = $v
                Url      = $f.url
                Sha256   = $f.digests.sha256
                Size     = [int64]$f.size
                FileName = $f.filename
            }
        }
    }
    Stop-Fail "PyPI 上找不到 $Package 的 Windows x64 安装包（$Major.x）" `
        "可能该系列已下架 Windows wheel；可打开 $uri 确认，或用版本参数指定其他版本。"
}

# ---------------------------- 解压 / 复制 / 校验 ----------------------------
function Expand-PackDlls {
    param([string]$WheelPath, [string]$Key, [string]$OutDir)
    Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction SilentlyContinue
    $zip = [System.IO.Compression.ZipFile]::OpenRead($WheelPath)
    $names = @()
    try {
        foreach ($e in $zip.Entries) {
            if ($e.FullName -match "(?i)/$Key/bin/[^/]+\.dll$") {
                $leaf = [System.IO.Path]::GetFileName($e.FullName)
                [System.IO.Compression.ZipFileExtensions]::ExtractToFile($e, (Join-Path $OutDir $leaf), $true)
                $names += $leaf
            }
        }
    } finally { $zip.Dispose() }
    return $names
}

function Copy-Dlls {
    param([string]$FromDir, [string]$ToDir, [string[]]$Names)
    if (-not (Test-Path -LiteralPath $ToDir)) { New-Item -ItemType Directory -Force -Path $ToDir | Out-Null }
    $copied = 0; $kept = 0
    foreach ($n in $Names) {
        $src = Join-Path $FromDir $n
        $dst = Join-Path $ToDir $n
        if ((Test-Path -LiteralPath $dst) -and ((Get-Item -LiteralPath $dst).Length -eq (Get-Item -LiteralPath $src).Length)) {
            $kept++; continue
        }
        try {
            Copy-Item -LiteralPath $src -Destination $dst -Force
            $copied++
        } catch {
            Stop-Fail "复制 $n 失败：$($_.Exception.Message)" `
                "常见原因是文件被占用（先完全退出 BiliNote）或磁盘空间不足；确认后重新运行本脚本（已复制的文件会自动跳过）。"
        }
    }
    return [pscustomobject]@{ Copied = $copied; Kept = $kept }
}

function Test-Manifest {
    param([string]$Root)
    $missing = @()
    $total = 0
    foreach ($p in $Packages) {
        $dir = Join-Path $Root $p.Dest
        foreach ($f in $p.Required) {
            $total++
            $fp = Join-Path $dir $f
            if (-not (Test-Path -LiteralPath $fp)) {
                $missing += (Join-Path $p.Dest $f)
            } elseif ((Get-Item -LiteralPath $fp).Length -lt 1024) {
                $missing += (Join-Path $p.Dest $f) + '（文件异常小）'
            }
        }
    }
    return [pscustomobject]@{ Missing = $missing; Total = $total }
}

# ================================ 主流程 ================================
try {
    Write-Host "==================================================" -ForegroundColor Cyan
    Write-Host "  BiliNote GPU 加速包 一键安装（cuDNN 9 + cuBLAS 12）" -ForegroundColor Cyan
    Write-Host "==================================================" -ForegroundColor Cyan
    Write-Note "来源：PyPI 公开包，无需注册 NVIDIA 账号"
    Write-Note "下载约 1.2 GB，安装后占用约 1.8 GB，视网速需要几分钟到几十分钟"

    # 1. 安装目录
    Write-Step '1/6' '定位 BiliNote 安装目录'
    $root = Resolve-BiliNoteDir
    Write-OK "安装目录：$root"

    # 2. 环境检查
    Write-Step '2/6' '检查运行状态、写入权限、磁盘空间'
    Assert-AppClosed
    Write-OK 'BiliNote 未在运行'
    Assert-Writable -Dir $root
    Write-OK '安装目录可写，无需管理员权限'
    $freeTarget = Get-FreeMB -Path $root
    if ($freeTarget -ge 0 -and $freeTarget -lt 4000) {
        Write-Warn2 "安装目录所在磁盘剩余 ${freeTarget}MB，可能不够（约需 2GB）"
    }

    $tempRoot = [System.IO.Path]::GetTempPath()
    $script:TempRoot = Join-Path $tempRoot ("BiliNoteGpuPack_" + [guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Force -Path $script:TempRoot | Out-Null
    Write-OK "临时目录：$($script:TempRoot)"
    $freeTemp = Get-FreeMB -Path $script:TempRoot
    if ($freeTemp -ge 0 -and $freeTemp -lt 4000) {
        Write-Warn2 "临时目录所在磁盘剩余 ${freeTemp}MB，可能不够（下载+解压约需 3GB）"
    }
    $proxy = Get-ProxyForCurl
    if ($proxy) { Write-Note "检测到系统代理，下载将通过 $proxy" }

    # 3~4. 逐包下载、解压、复制
    Write-Step '3/6' '下载并安装运行库'
    $report = @()
    foreach ($p in $Packages) {
        Write-Host "    >> $($p.PyName)" -ForegroundColor White
        $w = Resolve-Wheel -Package $p.PyName -Major $p.Major -FixedVersion $p.Fixed
        Write-Note "版本 $($w.Version)（$([math]::Round($w.Size / 1MB)) MB）：$($w.FileName)"

        $whl = Join-Path $script:TempRoot $w.FileName
        Get-RemoteFile -Url $w.Url -OutFile $whl -Label "$($p.PyName)" -Proxy $proxy

        if ($w.Sha256) {
            $actual = (Get-FileHash -LiteralPath $whl -Algorithm SHA256).Hash.ToLower()
            if ($actual -ne $w.Sha256.ToLower()) {
                Stop-Fail "下载的文件校验和不匹配（$($p.PyName)）" "网络传输被篡改或中断，请重新运行本脚本；若反复失败，检查是否有公司代理/杀毒软件改写了下载内容。"
            }
            Write-OK "SHA256 校验通过"
        }

        $outDir = Join-Path $script:TempRoot $p.Key
        New-Item -ItemType Directory -Force -Path $outDir | Out-Null
        $dlls = @(Expand-PackDlls -WheelPath $whl -Key $p.Key -OutDir $outDir)
        if ($dlls.Count -eq 0) {
            Stop-Fail "包里没有找到 $($p.Key) 的 DLL（$($p.PyName) $($w.Version)）" "该版本的包结构可能变了，请把这段提示反馈给开发者。"
        }
        Write-Note "解压出 $($dlls.Count) 个 DLL：$($dlls -join ', ')"

        $missInWheel = @($p.Required | Where-Object { $dlls -notcontains $_ })
        if ($missInWheel.Count -gt 0) {
            Stop-Fail "包里缺少清单要求的文件：$($missInWheel -join ', ')" "该版本可能改了文件名，请反馈；或指定旧版本重试。"
        }

        $r = Copy-Dlls -FromDir $outDir -ToDir (Join-Path $root $p.Dest) -Names $dlls
        Write-OK "$($r.Copied) 个已写入，$($r.Kept) 个已存在跳过 -> $(Join-Path $root $p.Dest)"

        # 兼容旧目录约定（site-packages/nvidia/<pkg>/bin 形态），存在才镜像
        $mirrorDir = Join-Path $root $p.Mirror
        if (Test-Path -LiteralPath $mirrorDir) {
            $r2 = Copy-Dlls -FromDir $outDir -ToDir $mirrorDir -Names $dlls
            Write-OK "同步到兼容目录 $($p.Mirror)（$($r2.Copied) 个写入）"
        }

        $report += [pscustomobject]@{ Name = $p.PyName; Version = $w.Version; Count = $dlls.Count; Dlls = $dlls; Dest = $p.Dest }
        Remove-Item -LiteralPath $whl -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $outDir -Recurse -Force -ErrorAction SilentlyContinue
    }

    # 5. 校验
    Write-Step '4/6' '按清单校验'
    $check = Test-Manifest -Root $root
    if ($check.Missing.Count -gt 0) {
        Stop-Fail "清单校验未通过，缺少：$($check.Missing -join '; ')" "文件可能被杀毒软件删除或复制不完整，请重新运行本脚本。"
    }
    Write-OK "清单文件齐全（$($check.Total)/$($check.Total)）"

    # 6. 清理
    Write-Step '5/6' '清理临时文件'
    Remove-Item -LiteralPath $script:TempRoot -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $script:TempRoot) {
        Write-Warn2 "部分临时文件没删掉，可手动删除：$($script:TempRoot)"
    } else {
        Write-OK "已清理 $($script:TempRoot)"
    }
    $script:TempRoot = $null

    Write-Step '6/6' '完成'
    Write-Host ""
    Write-Host "--------------------------------------------------" -ForegroundColor Green
    Write-Host " 安装成功，GPU 加速包已就位" -ForegroundColor Green
    Write-Host "--------------------------------------------------" -ForegroundColor Green
    foreach ($r in $report) {
        Write-Host ("   {0,-22} {1,-12} {2,2} 个 DLL -> {3}" -f $r.Name, $r.Version, $r.Count, $r.Dest)
    }
    Write-Host ""
    Write-Host " 下一步：重新打开 BiliNote -> 设置 -> GPU 加速 -> 点「重新检测」" -ForegroundColor Yellow
    Write-Host " 显示「GPU 加速包 已安装」即成功；首次 GPU 转写会比 CPU 快很多。" -ForegroundColor Yellow
    Write-Host ""
    $script:ExitCode = 0
} catch {
    if ($_.Exception.Message -ne 'BILINOTE_GPUPACK_FAILED') {
        Write-Host ""
        Write-Host "[x] 安装失败：$($_.Exception.Message)" -ForegroundColor Red
        Write-Host "    怎么办：把上面这段完整提示截图反馈给开发者。" -ForegroundColor Yellow
    }
    $script:ExitCode = 1
} finally {
    if ($script:TempRoot -and (Test-Path -LiteralPath $script:TempRoot)) {
        Get-ChildItem -LiteralPath $script:TempRoot -Recurse -Force -ErrorAction SilentlyContinue |
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $script:TempRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ""
if ($script:ExitCode -eq 0) {
    Write-Host "（可以关闭此窗口）" -ForegroundColor Green
} else {
    Write-Host "（安装未完成，请按上面的提示处理后重新运行）" -ForegroundColor Red
}
if (-not $NoPause) { Read-Host "按回车键关闭" | Out-Null }
exit $script:ExitCode
