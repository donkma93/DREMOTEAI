# Expose DRemoteAI to ANY network via Tailscale Funnel (public HTTPS).
# Phone does NOT need Tailscale app when Funnel is on - open the https URL / scan QR.
# Security: protect with HOST_TOKEN / join code. Do not share the QR publicly.

$ErrorActionPreference = "Stop"
$ts = "C:\Program Files\Tailscale\tailscale.exe"
if (-not (Test-Path $ts)) {
    Write-Error "Tailscale not found. Install: winget install -e --id Tailscale.Tailscale"
}

Write-Host "== Tailscale =="
& $ts version
$statusJson = & $ts status --json 2>$null | ConvertFrom-Json
if ($statusJson.BackendState -ne "Running") {
    Write-Host "Not logged in. Open Tailscale app and log in, then re-run."
    & $ts up 2>&1
    exit 1
}

$ip = (& $ts ip -4).Trim()
$dns = ($statusJson.Self.DNSName).TrimEnd('.')
$port = 8787
if (Test-Path (Join-Path (Split-Path $PSScriptRoot -Parent) ".env")) {
    $envLine = Select-String -Path (Join-Path (Split-Path $PSScriptRoot -Parent) ".env") -Pattern "^HOST_PORT=(\d+)"
    if ($envLine) { $port = [int]$envLine.Matches.Groups[1].Value }
}

Write-Host "  IP  : $ip"
Write-Host "  DNS : $dns"
Write-Host "  Port: $port"
Write-Host ""
Write-Host "== Enabling Funnel (public, any network) =="
& $ts funnel --bg $port 2>&1
Write-Host ""
Write-Host "== Status =="
& $ts funnel status 2>&1
Write-Host ""
Write-Host "========================================"
Write-Host " URL (mo tu 4G / WiFi bat ky):"
Write-Host "   https://$dns/"
Write-Host " Can host DRemoteAI dang chay (Start Host)."
Write-Host " Dang nhap bang join code / HOST_TOKEN."
Write-Host "========================================"
