# Create a Desktop shortcut to DRemoteAI Host App
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$desktop = [Environment]::GetFolderPath("Desktop")
$shortcutPath = Join-Path $desktop "DRemoteAI Host.lnk"
$startPs1 = Join-Path $root "scripts\start-app.ps1"
$ico = Join-Path $root "installer\dremoteai.ico"

$wsh = New-Object -ComObject WScript.Shell
$sc = $wsh.CreateShortcut($shortcutPath)
$sc.TargetPath = "powershell.exe"
$sc.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$startPs1`""
$sc.WorkingDirectory = $root
$sc.WindowStyle = 7
$sc.Description = "DRemoteAI Host - Start/Stop + QR"
if (Test-Path -LiteralPath $ico) { $sc.IconLocation = "$ico,0" }
$sc.Save()

Write-Host "Created shortcut: $shortcutPath"
