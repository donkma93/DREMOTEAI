#requires -Version 5.1
<#
.SYNOPSIS
  Build DRemoteAI-Setup.exe (Inno Setup) from the staged Windows package.

.PARAMETER SkipReleaseBuild
  Use existing dist\DRemoteAI-{ver}-windows without rebuilding

.PARAMETER SkipWheels
  Passed to build-release.ps1 when rebuild is needed
#>
param(
    [switch]$SkipReleaseBuild,
    [switch]$SkipWheels,
    # Bump VERSION before build (patch|minor|major). Empty = keep current.
    [ValidateSet("", "patch", "minor", "major")]
    [string]$Bump = "",
    [string]$BumpMessage = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root

if ($Bump) {
    $bumpScript = Join-Path $Root "scripts\bump-version.ps1"
    $bumpArgs = @{ Part = $Bump }
    if ($BumpMessage) { $bumpArgs.Message = $BumpMessage }
    Write-Host "[..] Bumping version ($Bump)..."
    & $bumpScript @bumpArgs | Out-Null
}

$version = (Get-Content (Join-Path $Root "VERSION") -Raw).Trim()
if (-not $version) { $version = "1.0.0" }

$stageName = "DRemoteAI-$version-windows"
$stage = Join-Path $Root "dist\$stageName"
$iss = Join-Path $Root "installer\DRemoteAI.iss"
$ico = Join-Path $Root "installer\dremoteai.ico"

function Find-ISCC {
    $candidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 7\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 7\ISCC.exe"
    )
    foreach ($p in $candidates) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    $cmd = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

Write-Host "========================================"
Write-Host "  Build DRemoteAI Setup.exe  v$version"
Write-Host "========================================"

if (-not (Test-Path $ico)) {
    Write-Error "Missing icon: $ico"
}
if (-not (Test-Path $iss)) {
    Write-Error "Missing ISS: $iss"
}

if (-not $SkipReleaseBuild -or -not (Test-Path (Join-Path $stage "host_app.py"))) {
    Write-Host "[..] Building staged package (build-release.ps1)..."
    $br = Join-Path $Root "scripts\build-release.ps1"
    if ($SkipWheels) {
        & powershell -NoProfile -ExecutionPolicy Bypass -File $br -SkipWheels
    } else {
        & powershell -NoProfile -ExecutionPolicy Bypass -File $br
    }
    if ($LASTEXITCODE -ne 0) { throw "build-release failed" }
} else {
    Write-Host "[OK] Using existing stage: $stage"
}

Copy-Item (Join-Path $Root "install\Install-DRemoteAI.ps1") (Join-Path $stage "install\Install-DRemoteAI.ps1") -Force
Copy-Item (Join-Path $Root "install\Uninstall-DRemoteAI.ps1") (Join-Path $stage "install\Uninstall-DRemoteAI.ps1") -Force

$iscc = Find-ISCC
if (-not $iscc) {
    Write-Host "[..] Inno Setup not found - installing via winget..."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        winget install --id JRSoftware.InnoSetup -e --accept-package-agreements --accept-source-agreements --disable-interactivity
        $iscc = Find-ISCC
    }
}
if (-not $iscc) {
    throw "ISCC.exe not found. Install Inno Setup 6: winget install JRSoftware.InnoSetup"
}
Write-Host "[OK] Compiler: $iscc"

$outExe = Join-Path $Root "dist\DRemoteAI-$version-Setup.exe"
if (Test-Path $outExe) {
    try {
        Remove-Item $outExe -Force -ErrorAction Stop
    } catch {
        $bak = "$outExe.locked_$(Get-Date -Format 'yyyyMMddHHmmss')"
        Write-Warning "Cannot delete $outExe (in use) - renaming to $(Split-Path $bak -Leaf)"
        Move-Item -LiteralPath $outExe -Destination $bak -Force
    }
}

Write-Host "[..] Compiling Setup.exe ..."
$srcRel = "..\dist\$stageName"
& $iscc "/DMyAppVersion=$version" "/DMyAppSource=$srcRel" $iss

if ($LASTEXITCODE -ne 0) {
    throw "ISCC failed with exit $LASTEXITCODE"
}
if (-not (Test-Path $outExe)) {
    $found = Get-ChildItem (Join-Path $Root "dist") -Filter "DRemoteAI-*-Setup.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($found) { $outExe = $found.FullName }
}

if (-not (Test-Path $outExe)) {
    throw "Setup.exe was not produced"
}

$hash = (Get-FileHash $outExe -Algorithm SHA256).Hash
$hash | Set-Content ($outExe + ".sha256") -Encoding ASCII
$bytes = (Get-Item $outExe).Length
$sizeMB = [math]::Round($bytes / 1048576, 2)

$desk = Join-Path ([Environment]::GetFolderPath("Desktop")) (Split-Path $outExe -Leaf)
Copy-Item $outExe $desk -Force

Write-Host ""
Write-Host "========================================" -ForegroundColor Green
Write-Host "  Setup.exe ready" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Green
Write-Host " EXE    : $outExe"
Write-Host " SizeMB : $sizeMB"
Write-Host " Desktop: $desk"
Write-Host " SHA256 : $hash"
Write-Host ""
Write-Host "Double-click the Setup.exe to install DRemoteAI."
