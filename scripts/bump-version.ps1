#requires -Version 5.1
<#
.SYNOPSIS
  Bump DRemoteAI version across VERSION, app/__init__.py, and CHANGELOG.md.

.DESCRIPTION
  SemVer: major.minor.patch
  - Patch (default): bugfixes / small updates  1.0.0 -> 1.0.1
  - Minor: new features                         1.0.1 -> 1.1.0
  - Major: breaking changes                     1.1.0 -> 2.0.0

  Always run this (or ask the agent to) when shipping a new update.

.PARAMETER Part
  Which segment to increment: patch | minor | major

.PARAMETER Set
  Set an exact version (e.g. -Set 1.2.0) instead of incrementing

.PARAMETER Message
  Optional one-line note prepended under the new CHANGELOG section

.PARAMETER NoChangelog
  Only update VERSION + __init__.py

.EXAMPLE
  .\scripts\bump-version.ps1
  .\scripts\bump-version.ps1 -Part minor -Message "Bundle Tailscale MSI"
  .\scripts\bump-version.ps1 -Set 1.1.0
#>
param(
    [ValidateSet("patch", "minor", "major")]
    [string]$Part = "patch",
    [string]$Set = "",
    [string]$Message = "",
    [switch]$NoChangelog
)

$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
$versionFile = Join-Path $Root "VERSION"
$initFile = Join-Path $Root "app\__init__.py"
$changelog = Join-Path $Root "CHANGELOG.md"
$issFile = Join-Path $Root "installer\DRemoteAI.iss"

function Get-CurrentVersion {
    if (Test-Path $versionFile) {
        $v = (Get-Content $versionFile -Raw -Encoding UTF8).Trim()
        if ($v -match '^\d+\.\d+\.\d+') { return $Matches[0] }
    }
    if (Test-Path $initFile) {
        $t = Get-Content $initFile -Raw -Encoding UTF8
        if ($t -match '__version__\s*=\s*["''](\d+\.\d+\.\d+)["'']') { return $Matches[1] }
    }
    return "0.0.0"
}

function Step-Version([string]$Current, [string]$Which) {
    $parts = $Current.Split('.')
    $maj = [int]$parts[0]; $min = [int]$parts[1]; $pat = [int]$parts[2]
    switch ($Which) {
        "major" { $maj++; $min = 0; $pat = 0 }
        "minor" { $min++; $pat = 0 }
        default { $pat++ }
    }
    return "$maj.$min.$pat"
}

$old = Get-CurrentVersion
if ($Set) {
    if ($Set -notmatch '^\d+\.\d+\.\d+$') {
        throw "Invalid -Set version '$Set' (expected major.minor.patch)"
    }
    $new = $Set
} else {
    $new = Step-Version $old $Part
}

if ($new -eq $old) {
    Write-Host "Version unchanged: $old"
    exit 0
}

# VERSION file (no BOM, single line)
$utf8NoBom = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($versionFile, "$new`n", $utf8NoBom)
Write-Host "[OK] VERSION -> $new (was $old)"

# app/__init__.py
if (Test-Path $initFile) {
    $txt = [System.IO.File]::ReadAllText($initFile)
    $txt2 = [regex]::Replace($txt, '__version__\s*=\s*["''][^"'']+["'']', "__version__ = `"$new`"")
    if ($txt2 -eq $txt -and $txt -notmatch [regex]::Escape($new)) {
        Write-Warning "Could not find __version__ in app\__init__.py - append manually"
    } else {
        # Keep UTF-8 (preserve BOM if present)
        $hasBom = $txt.Length -gt 0 -and [int][char]$txt[0] -eq 0xFEFF
        if ($hasBom) {
            $enc = New-Object System.Text.UTF8Encoding $true
        } else {
            $enc = $utf8NoBom
        }
        [System.IO.File]::WriteAllText($initFile, $txt2, $enc)
        Write-Host "[OK] app\__init__.py __version__ = $new"
    }
}

# installer\DRemoteAI.iss default define (build still overrides via /D)
if (Test-Path $issFile) {
    $iss = [System.IO.File]::ReadAllText($issFile)
    $iss2 = [regex]::Replace($iss, '(#define\s+MyAppVersion\s+")[^"]+(")', "`${1}$new`${2}")
    $iss2 = [regex]::Replace($iss2, '(#define\s+MyAppSource\s+"\.\.\\dist\\DRemoteAI-)[^"]+(-windows")', "`${1}$new`${2}")
    if ($iss2 -ne $iss) {
        [System.IO.File]::WriteAllText($issFile, $iss2, $utf8NoBom)
        Write-Host "[OK] installer\DRemoteAI.iss defaults -> $new"
    }
}

# CHANGELOG
if (-not $NoChangelog -and (Test-Path $changelog)) {
    $date = Get-Date -Format "yyyy-MM-dd"
    $note = if ($Message) { $Message } else { "Maintenance / bugfix update." }
    $header = @"
# Changelog

## [$new] - $date

### Changed
- $note

"@
    $existing = [System.IO.File]::ReadAllText($changelog)
    # Drop leading "# Changelog" so we don't duplicate
    $body = $existing -replace '^\s*#\s*Changelog\s*\r?\n', ''
    $combined = $header + $body.TrimStart()
    # UTF-8 no BOM for markdown
    [System.IO.File]::WriteAllText($changelog, $combined, $utf8NoBom)
    Write-Host "[OK] CHANGELOG.md section [$new]"
}

Write-Host ""
Write-Host "Version bumped: $old -> $new" -ForegroundColor Green
Write-Host "Next: .\scripts\build-exe-installer.ps1"
Write-Output $new
