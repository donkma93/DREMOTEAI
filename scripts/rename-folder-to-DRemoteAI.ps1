# Rename Desktop\ToolRemoteAI -> Desktop\DRemoteAI
# Close Host App / Grok session using this folder first.
$ErrorActionPreference = "Stop"
$desktop = [Environment]::GetFolderPath("Desktop")
$src = Join-Path $desktop "ToolRemoteAI"
$dst = Join-Path $desktop "DRemoteAI"

if (-not (Test-Path $src)) {
    if (Test-Path $dst) {
        Write-Host "Already named DRemoteAI: $dst"
        exit 0
    }
    Write-Error "Not found: $src"
}

if (Test-Path $dst) {
    Write-Error "Target already exists: $dst"
}

# Stop host processes in this project
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -and ($_.CommandLine -match 'ToolRemoteAI|DRemoteAI') -and
    ($_.CommandLine -match 'run\.py|host_app\.py')
} | ForEach-Object {
    Write-Host "Stop PID $($_.ProcessId)"
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Seconds 1

Rename-Item -LiteralPath $src -NewName "DRemoteAI"
Write-Host "OK: $dst"
Write-Host "Re-create shortcut: powershell -File `"$dst\scripts\create-desktop-shortcut.ps1`""
