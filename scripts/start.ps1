# Start DRemoteAI host on Windows
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path ".venv")) {
    Write-Host "Creating venv..."
    python -m venv .venv
}

& .\.venv\Scripts\Activate.ps1
python -m pip install -q -r requirements.txt

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    $token = python -c "import secrets; print(secrets.token_urlsafe(32))"
    (Get-Content ".env") -replace "HOST_TOKEN=change-me-to-a-long-random-string", "HOST_TOKEN=$token" | Set-Content ".env"
    Write-Host ""
    Write-Host "Created .env with a random HOST_TOKEN."
    Write-Host "TOKEN: $token"
    Write-Host "Save this token - you need it on your phone."
    Write-Host ""
}

Write-Host "Starting DRemoteAI..."
python run.py
