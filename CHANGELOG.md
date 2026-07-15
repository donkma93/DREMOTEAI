# Changelog

## [1.0.3] - 2026-07-15

### Fixed
- **Start/Stop unreliable on other PCs**: PID file always under install dir; Stop kills by port + run.py path
- **Funnel shows OFF even when admin enabled**: detect via `serve/funnel status --json` (proxy handlers), not text only
- Clarify: website Funnel toggle only *allows* Funnel; node still needs `funnel --bg <port>`
- Start Host now starts **local host first**, then attaches Funnel (so Start is not blocked/hung by Funnel)
- STOP stays clickable while Start/Funnel is running

### Changed
- Bigger START/STOP buttons; **Lam moi** status refresh; clearer Host/Funnel status lines
## [1.0.2] - 2026-07-15

### Fixed
- **Serve/Funnel always OFF on other PCs**: diagnose login state, auto `tailscale up`, open login GUI, surface Funnel-disabled errors
- Status line shows *why* Serve is TAT (chua dang nhap / Funnel admin / not installed)

### Changed
- Host App Start Host / Bat Funnel now display Tailscale result instead of silent failure
## [1.0.1] - 2026-07-15

### Fixed
- **charmap / UnicodeEncodeError** on non-UTF-8 Windows consoles during install and host launch
- Desktop / Start Menu **shortcut not opening** (PowerShell 5.1 parse error from Unicode em-dash in `.ps1`)
- Safer `start-app.ps1` launcher (MessageBox on error, detach GUI, UTF-8 env)

### Added
- **Bundled Tailscale MSI** in Setup (`vendor/tailscale/`); install offline if missing, then open app for login
- `scripts/bump-version.ps1` - semver bump for VERSION / `__init__.py` / CHANGELOG / ISS
- Build flag: `build-exe-installer.ps1 -Bump patch|minor|major`

## [1.0.0] - 2026-07-15


First public release of **DRemoteAI** (formerly ToolRemoteAI).

### Features
- Desktop **Host App**: Start/Stop host, QR join code, Tailscale Funnel
- Web chat from phone (LAN or Funnel public HTTPS)
- Workspace folder picker from phone (browse drives & directories on PC)
- WebSocket keep-alive + auto-reconnect for mobile browsers
- Fresh Grok agent session when workspace changes
- Optional Telegram bot control
- **Full Windows installer**:
  - **`DRemoteAI-1.0.0-Setup.exe`** (Inno Setup wizard + Add/Remove Programs)
  - ZIP fallback (`Setup-DRemoteAI.bat`)
  - Auto-install **Python 3.11/3.12** (winget / python.org) if missing
  - Offline **pip wheels** when bundled (`vendor/wheels`)
  - Auto-install **Grok Build** (`winget xAI.GrokBuild`) if missing
  - Auto-install **Tailscale** if missing (bundled MSI in Setup; then open app for login)

### Requirements
- Windows 10/11 (winget recommended)
- Internet on first install (unless wheels + runtime fully bundled)
- After Grok install: login once (`grok login` / Grok Build app)
