# Launch DRemoteAI Host desktop app (Start/Stop + QR)
# ASCII-only strings so Windows PowerShell 5.1 always parses (UTF-8 BOM safe).
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $Root

# Prevent Python "charmap" codec errors on Windows consoles (cp1252/cp1258)
try { chcp 65001 | Out-Null } catch {}
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
$env:PYTHONLEGACYWINDOWSSTDIO = "0"

function Show-Error([string]$Message) {
    try {
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction SilentlyContinue
        [System.Windows.Forms.MessageBox]::Show(
            $Message,
            "DRemoteAI Host",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Error
        ) | Out-Null
    } catch {
        Write-Host $Message
        try { pause } catch {}
    }
}

try {
    $venvPy = Join-Path $Root ".venv\Scripts\python.exe"
    $hostApp = Join-Path $Root "host_app.py"

    if (-not (Test-Path -LiteralPath $hostApp)) {
        throw "Missing host_app.py in:`n$Root"
    }

    if (-not (Test-Path -LiteralPath $venvPy)) {
        Write-Host "Creating venv..."
        $py = $null
        foreach ($c in @("py", "python", "python3")) {
            $cmd = Get-Command $c -ErrorAction SilentlyContinue
            if (-not $cmd) { continue }
            try {
                $out = & $c -c "import sys; assert sys.version_info >= (3, 11); print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $out) { $py = "$out".Trim(); break }
            } catch {}
            try {
                $out = & $c -3.12 -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $out) { $py = "$out".Trim(); break }
            } catch {}
            try {
                $out = & $c -3.11 -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $out) { $py = "$out".Trim(); break }
            } catch {}
        }
        if (-not $py) {
            throw "Python 3.11+ not found. Re-run Setup (DRemoteAI-*-Setup.exe) or install Python from python.org (Add to PATH)."
        }
        & $py -m venv (Join-Path $Root ".venv")
        if (-not (Test-Path -LiteralPath $venvPy)) {
            throw "Failed to create venv at:`n$(Join-Path $Root '.venv')"
        }
    }

    $req = Join-Path $Root "requirements.txt"
    if (Test-Path -LiteralPath $req) {
        # Quiet install; if already present this is fast
        & $venvPy -m pip install -q -r $req
        if ($LASTEXITCODE -ne 0) {
            $wheels = Join-Path $Root "vendor\wheels"
            if (Test-Path -LiteralPath $wheels) {
                & $venvPy -m pip install -q --no-index --find-links $wheels -r $req
            }
            if ($LASTEXITCODE -ne 0) {
                throw "pip install failed. Check internet or re-run Setup."
            }
        }
    }

    # Smoke-check GUI deps before launch (clear error if broken install)
    & $venvPy -c "import customtkinter, qrcode, PIL, psutil"
    if ($LASTEXITCODE -ne 0) {
        throw "Python packages missing (customtkinter/qrcode/pillow/psutil). Re-run Setup or:`n$venvPy -m pip install -r requirements.txt"
    }

    $envPath = Join-Path $Root ".env"
    $envExample = Join-Path $Root ".env.example"
    if (-not (Test-Path -LiteralPath $envPath)) {
        if (Test-Path -LiteralPath $envExample) {
            Copy-Item -LiteralPath $envExample -Destination $envPath
        } else {
            @"
HOST_TOKEN=change-me
HOST_BIND=127.0.0.1
HOST_PORT=8787
GROK_CWD=$env:USERPROFILE\Desktop
GROK_YOLO=true
"@ | Set-Content -LiteralPath $envPath -Encoding UTF8
        }
        $token = & $venvPy -c "import secrets; print(secrets.token_urlsafe(32))"
        $content = Get-Content -LiteralPath $envPath -Raw
        $content = $content -replace "HOST_TOKEN=change-me-to-a-long-random-string", "HOST_TOKEN=$token"
        $content = $content -replace "HOST_TOKEN=change-me(\r?\n)", "HOST_TOKEN=$token`$1"
        Set-Content -LiteralPath $envPath -Value $content -Encoding UTF8
        Write-Host "Created .env - HOST_TOKEN=$token"
    }

    Write-Host "Opening Host App..."
    # Detach GUI; pass UTF-8 env so child process does not hit charmap errors
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $venvPy
    $psi.Arguments = "`"$hostApp`""
    $psi.WorkingDirectory = $Root
    $psi.UseShellExecute = $false
    $psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"
    $psi.EnvironmentVariables["PYTHONUTF8"] = "1"
    $psi.EnvironmentVariables["PYTHONLEGACYWINDOWSSTDIO"] = "0"
    [System.Diagnostics.Process]::Start($psi) | Out-Null
} catch {
    Show-Error "Cannot open DRemoteAI Host.`n`n$($_.Exception.Message)`n`nInstall dir:`n$Root"
    exit 1
}
