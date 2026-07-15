#requires -Version 5.1
<#
.SYNOPSIS
  Build versioned DRemoteAI Windows install package + ZIP with offline wheels.

.PARAMETER SkipWheels
  Do not download pip wheels (smaller zip, needs internet on install)

.PARAMETER IncludePythonRuntime
  Bundle embeddable Python into package (larger; offline-friendly)
#>
param(
    [switch]$SkipWheels,
    [switch]$IncludePythonRuntime,
    [switch]$SkipTailscaleBundle
)

$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root

$versionFile = Join-Path $Root "VERSION"
if (-not (Test-Path $versionFile)) { Write-Error "VERSION file missing" }
$Version = (Get-Content $versionFile -Raw).Trim()
if (-not $Version) { Write-Error "VERSION empty" }

$init = Join-Path $Root "app\__init__.py"
if (Test-Path $init) {
    $txt = Get-Content $init -Raw
    $txt = [regex]::Replace($txt, '__version__\s*=\s*["''][^"'']+["'']', "__version__ = `"$Version`"")
    Set-Content -Path $init -Value $txt -Encoding UTF8 -NoNewline
}

$distRoot = Join-Path $Root "dist"
$stageName = "DRemoteAI-$Version-windows"
$stage = Join-Path $distRoot $stageName
$zipPath = Join-Path $distRoot "$stageName.zip"

Write-Host "Building DRemoteAI v$Version release (full deps)..."
Write-Host " Stage: $stage"

if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null

$excludeDirs = @(
    ".venv", "venv", "__pycache__", ".git", "dist", "data",
    ".codegraph", "release", "node_modules"
)
$excludeFiles = @(
    ".env", "host.pid", "host.log", "conversations.json",
    "join_code.json", "qr_test.png"
)

function Copy-ReleaseTree {
    param([string]$Src, [string]$Dst)
    New-Item -ItemType Directory -Force -Path $Dst | Out-Null
    Get-ChildItem -LiteralPath $Src -Force | ForEach-Object {
        if ($_.PSIsContainer) {
            if ($excludeDirs -contains $_.Name) { return }
            if ($_.Name -eq ".venv" -or $_.Name -eq ".git" -or $_.Name -eq ".codegraph") { return }
            Copy-ReleaseTree -Src $_.FullName -Dst (Join-Path $Dst $_.Name)
        } else {
            if ($excludeFiles -contains $_.Name) { return }
            if ($_.Extension -in @(".pyc", ".pyo")) { return }
            if ($_.Name -eq ".env") { return }
            Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $Dst $_.Name) -Force
        }
    }
}

Copy-ReleaseTree -Src $Root -Dst $stage
New-Item -ItemType Directory -Force -Path (Join-Path $stage "data") | Out-Null
Set-Content -Path (Join-Path $stage "data\.gitkeep") -Value "" -Encoding UTF8

# --- Offline wheels (pip download) ---
$wheelsDir = Join-Path $stage "vendor\wheels"
if ($SkipWheels) {
    Write-Host "SkipWheels: install will need internet for pip"
} else {
    Write-Host "Downloading offline wheels into vendor\wheels ..."
    New-Item -ItemType Directory -Force -Path $wheelsDir | Out-Null
    $py = $null
    $venvPy = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path $venvPy) {
        $py = $venvPy
    } else {
        foreach ($c in @("py", "python")) {
            $cmd = Get-Command $c -ErrorAction SilentlyContinue
            if (-not $cmd) { continue }
            $code = 'import sys; print(sys.executable) if sys.version_info >= (3, 11) else sys.exit(1)'
            $out = & $c -c $code 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) {
                $py = "$out".Trim()
                break
            }
        }
    }
    if (-not $py) {
        Write-Warning "No Python for pip download - install will use online PyPI"
    } else {
        Write-Host "  Using $py for pip download"
        $reqFile = Join-Path $Root "requirements.txt"
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        # Host machine packages (exact tags for this Python)
        & $py -m pip download -r $reqFile -d $wheelsDir
        # Extra binary wheels for Python 3.11 / 3.12 on Windows (offline multi-version)
        foreach ($ver in @("311", "312")) {
            Write-Host "  + wheels for cp$ver win_amd64"
            & $py -m pip download -r $reqFile -d $wheelsDir `
                --python-version $ver --platform win_amd64 --only-binary=:all:
        }
        $ErrorActionPreference = $prevEap
        $n = (Get-ChildItem $wheelsDir -File -ErrorAction SilentlyContinue | Measure-Object).Count
        if ($n -lt 1) {
            Write-Warning "pip download failed - package will install online"
        } else {
            Write-Host "  Bundled $n wheel/sdist files"
            $srcWheels = Join-Path $Root "vendor\wheels"
            New-Item -ItemType Directory -Force -Path $srcWheels | Out-Null
            Copy-Item (Join-Path $wheelsDir "*") $srcWheels -Force
        }
    }
}

# --- Bundle Tailscale Windows MSI (offline install) ---
$tsVendor = Join-Path $stage "vendor\tailscale"
$tsCache = Join-Path $Root "vendor\tailscale"
if ($SkipTailscaleBundle) {
    Write-Host "SkipTailscaleBundle: install will use winget/download for Tailscale"
} else {
    Write-Host "Bundling Tailscale Windows installer (MSI)..."
    New-Item -ItemType Directory -Force -Path $tsVendor | Out-Null
    New-Item -ItemType Directory -Force -Path $tsCache | Out-Null
    $tsMsiName = "tailscale-setup-amd64.msi"
    $tsCached = Join-Path $tsCache $tsMsiName
    $tsStaged = Join-Path $tsVendor $tsMsiName
    $tsUrl = "https://pkgs.tailscale.com/stable/tailscale-setup-latest-amd64.msi"
    $needDownload = $true
    if (Test-Path $tsCached) {
        $len = (Get-Item $tsCached).Length
        if ($len -gt 5MB) {
            Write-Host "  Using cached $tsCached ($([math]::Round($len/1MB,1)) MB)"
            $needDownload = $false
        }
    }
    if ($needDownload) {
        try {
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Write-Host "  Downloading $tsUrl ..."
            Invoke-WebRequest -Uri $tsUrl -OutFile $tsCached -UseBasicParsing
            Write-Host "  Saved $tsCached ($([math]::Round((Get-Item $tsCached).Length/1MB,1)) MB)"
        } catch {
            Write-Warning "Tailscale MSI download failed: $_ - install will fall back to winget"
        }
    }
    if (Test-Path $tsCached) {
        Copy-Item $tsCached $tsStaged -Force
        # Keep a small pointer file for support
        @"
Tailscale Windows installer (bundled for offline Setup)
Source: $tsUrl
File: $tsMsiName
SizeBytes: $((Get-Item $tsStaged).Length)
Bundled: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')
Install order at setup: this MSI -> winget -> online download
"@ | Set-Content (Join-Path $tsVendor "README.txt") -Encoding ASCII
        Write-Host "  Staged: $tsStaged"
    }
}

# --- Optional embeddable Python runtime ---
if ($IncludePythonRuntime) {
    Write-Host "Bundling embeddable Python 3.12 ..."
    $rt = Join-Path $stage "runtime\python"
    New-Item -ItemType Directory -Force -Path $rt | Out-Null
    $embZip = Join-Path $env:TEMP "python-3.12.10-embed-amd64.zip"
    $embUrl = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
    if (-not (Test-Path $embZip)) {
        Invoke-WebRequest -Uri $embUrl -OutFile $embZip -UseBasicParsing
    }
    Expand-Archive -Path $embZip -DestinationPath $rt -Force
    # Enable site-packages
    Get-ChildItem $rt -Filter "python*._pth" | ForEach-Object {
        $c = Get-Content $_.FullName
        $c = $c | ForEach-Object { if ($_ -match '^#\s*import site') { 'import site' } else { $_ } }
        if ($c -notcontains 'import site') { $c += 'import site' }
        Set-Content $_.FullName $c
    }
    $getPip = Join-Path $rt "get-pip.py"
    Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $getPip -UseBasicParsing
    & (Join-Path $rt "python.exe") $getPip --no-warn-script-location
    Write-Host "  Embeddable Python ready"
}

# --- Manifest of deps the installer auto-handles ---
$manifest = @"
DRemoteAI v$Version - bundled / auto-installed dependencies
==========================================================

Installer (Setup-DRemoteAI.bat) will:

1. Python 3.11+
   - Use system Python if present
   - Else winget install Python.Python.3.12
   - Else download python.org silent installer (per-user)

2. Python packages (requirements.txt)
   - Prefer offline wheels in vendor\wheels\ (if bundled)
   - Else pip install from PyPI

3. Grok Build (required for agent)
   - Detect ~/.grok/bin/grok.exe or PATH
   - Else winget install xAI.GrokBuild
   - Else open https://grok.x.ai

4. Tailscale (recommended for phone remote / Funnel)
   - Detect existing install
   - Else silent install from bundled vendor\tailscale\*.msi
   - Else winget install Tailscale.Tailscale
   - Else download MSI from pkgs.tailscale.com
   - Then open Tailscale app for user login if not Connected

Manual overrides when running Install-DRemoteAI.ps1:
  -SkipGrok          Do not auto-install Grok
  -SkipTailscale     Do not auto-install Tailscale
  -InstallTailscale  Force Tailscale path even if present
  -Launch            Open Host App after install
"@
Set-Content -Path (Join-Path $stage "DEPENDENCIES.txt") -Value $manifest -Encoding UTF8

$setupRoot = @"
@echo off
cd /d "%~dp0"
title DRemoteAI v$Version Setup
echo.
echo  DRemoteAI v$Version - Windows Installer (full deps)
echo  ==================================================
echo.
echo  Se tu dong kiem tra / cai neu thieu:
echo    - Python 3.12
echo    - Thu vien Python (wheels/offline neu co)
echo    - Grok Build (winget xAI.GrokBuild)
echo    - Tailscale (bundled MSI / winget)
echo.
echo  Install path: %LOCALAPPDATA%\DRemoteAI
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install\Install-DRemoteAI.ps1" -Launch
if errorlevel 1 (
  echo.
  echo Install failed.
  pause
  exit /b 1
)
echo.
pause
"@
Set-Content -Path (Join-Path $stage "Setup-DRemoteAI.bat") -Value $setupRoot -Encoding ASCII

$readFirst = @"
DRemoteAI v$Version - Windows package (full bootstrap)
======================================================

CAI DAT
-------
1. Giai nen ZIP
2. Double-click: Setup-DRemoteAI.bat
3. Cho phep winget/cai Python-Grok-Tailscale neu duoc hoi
4. Desktop -> DRemoteAI Host -> Start Host -> quet QR

Installer TU CAI neu thieu:
  * Python 3.12 (winget hoac python.org)
  * pip packages (vendor\wheels offline, hoac PyPI)
  * Grok Build (winget xAI.GrokBuild)
  * Tailscale (MSI di kem package, hoac winget)

Sau khi cai Grok lan dau: mo Grok Build hoac chay "grok login".
Sau khi cai Tailscale: dang nhap app Tailscale cho den khi Connected.

GO CAI DAT
----------
Start Menu -> DRemoteAI -> Uninstall DRemoteAI

Xem: DEPENDENCIES.txt , README.md , CHANGELOG.md
"@
Set-Content -Path (Join-Path $stage "README-INSTALL.txt") -Value $readFirst -Encoding UTF8

if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
Write-Host "Creating ZIP (may take a minute with wheels)..."
Compress-Archive -Path $stage -DestinationPath $zipPath -CompressionLevel Optimal

$hash = (Get-FileHash -Path $zipPath -Algorithm SHA256).Hash
$hash | Set-Content -Path ($zipPath + ".sha256") -Encoding ASCII

$sizeMB = [math]::Round((Get-Item $zipPath).Length / 1MB, 2)
Write-Host ""
Write-Host "========================================" -ForegroundColor Green
Write-Host "  DRemoteAI v$Version release ready" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Green
Write-Host " Folder : $stage"
Write-Host " ZIP    : $zipPath  ($sizeMB MB)"
Write-Host " SHA256 : $hash"
Write-Host ""
