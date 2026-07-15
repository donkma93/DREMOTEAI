# DRemoteAI

**Version:** see `VERSION` file (current: **1.0.1**)

**Gateway điều khiển Grok Build (AI Agent trên PC) từ điện thoại** — qua **Web chat** và **Telegram**.

## Cài đặt từ bản release (Windows)

### Khuyến nghị — Setup.exe

1. Chạy **`DRemoteAI-<version>-Setup.exe`** (vd. `DRemoteAI-1.0.1-Setup.exe`)
2. Giữ tick **Auto-install missing deps** (Python / Grok / Tailscale / pip packages)
3. Sau cài: **DRemoteAI Host** → **Start Host** → quét QR  
4. Gỡ: Settings → Apps → DRemoteAI (hoặc Start Menu → Uninstall)

### ZIP (tuỳ chọn)

1. Giải nén `DRemoteAI-<version>-windows.zip`
2. Chạy **`Setup-DRemoteAI.bat`**

### Versioning (mỗi bản update mới)

```powershell
# Bugfix / small update  -> 1.0.x
powershell -ExecutionPolicy Bypass -File .\scripts\bump-version.ps1 -Part patch -Message "Mo ta ngan"

# Feature moi             -> 1.x.0
powershell -ExecutionPolicy Bypass -File .\scripts\bump-version.ps1 -Part minor -Message "..."

# Build Setup.exe va tu bump patch
powershell -ExecutionPolicy Bypass -File .\scripts\build-exe-installer.ps1 -Bump patch -BumpMessage "..."
```

Cap nhat: `VERSION`, `app\__init__.py`, `CHANGELOG.md`, `installer\DRemoteAI.iss`.

Build lai tu source:

```powershell
# ZIP + wheels offline
powershell -ExecutionPolicy Bypass -File .\scripts\build-release.ps1

# Setup.exe (can Inno Setup 6: winget install JRSoftware.InnoSetup)
powershell -ExecutionPolicy Bypass -File .\scripts\build-exe-installer.ps1
```

Output:
- `dist\DRemoteAI-<version>-windows.zip`
- `dist\DRemoteAI-<version>-Setup.exe`

Máy Windows của bạn là **host**: Grok agent chạy local với full tools (file, shell, …). Điện thoại chỉ là remote control.

```
  Điện thoại (Telegram) ──► Telegram Cloud ──► DRemoteAI (PC)
  Điện thoại (Browser)  ──► Tunnel/LAN     ──► DRemoteAI (PC)
                                                    │
                                                    ▼
                                              grok -p --yolo
                                           (Grok Build headless)
```

---

## Yêu cầu

- Windows (đã test), Python **3.11+**
- [Grok Build](https://grok.x.ai) đã cài và đăng nhập (`grok` có trong PATH hoặc `~\.grok\bin\grok.exe`)
- (Tuỳ chọn) Telegram Bot token từ [@BotFather](https://t.me/BotFather)

---

## Cài đặt nhanh

### App desktop (khuyến nghị) — Start/Stop + QR

```powershell
cd path\to\DRemoteAI
powershell -ExecutionPolicy Bypass -File .\scripts\start-app.ps1
```

Trong app:

1. **Start Host** — chạy Grok gateway + bật Tailscale Serve  
2. **Quét QR** trên điện thoại (Tailscale đã Connected) → vào chat ngay  
3. **Stop Host** — tắt server  

Tạo shortcut Desktop:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\create-desktop-shortcut.ps1
```

### Chỉ chạy host (không GUI)

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1
```

Lần đầu script sẽ tạo `.venv`, cài dependency, và `.env` + **HOST_TOKEN**.

Hoặc thủ công:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# Sửa HOST_TOKEN, GROK_CWD trong .env
python host_app.py   # GUI
# hoặc: python run.py
```

---

## Cấu hình `.env`

| Biến | Ý nghĩa |
|------|---------|
| `HOST_TOKEN` | Mật khẩu truy cập Web/API (**bắt buộc đổi**) |
| `HOST_BIND` / `HOST_PORT` | Mặc định `127.0.0.1:8787` |
| `GROK_CWD` | Workspace mặc định cho agent |
| `GROK_YOLO` | `true` = auto-approve tools (cần cho remote unattended) |
| `GROK_RULES` | Guardrail text thêm vào mỗi prompt |
| `TELEGRAM_BOT_TOKEN` | Bật bot Telegram |
| `TELEGRAM_ALLOWED_USER_IDS` | Allowlist user id (từ [@userinfobot](https://t.me/userinfobot)) |

---

## Dùng Web từ điện thoại

### A. Cùng Wi‑Fi (LAN)

1. Sửa `.env`: `HOST_BIND=0.0.0.0`
2. Mở firewall port 8787 (Private network)
3. Trên phone: `http://<IP-máy-PC>:8787`
4. Dán `HOST_TOKEN`

### B. Ra ngoài internet — Tailscale Funnel (mọi mạng 4G/Wi‑Fi)

DRemoteAI listen `127.0.0.1`. **Tailscale Funnel** đưa HTTPS ra public MagicDNS — **điện thoại không bắt buộc cài Tailscale**, chỉ cần Internet.

```powershell
cd path\to\DRemoteAI
powershell -ExecutionPolicy Bypass -File .\scripts\setup-tailscale.ps1
# hoặc trong app Host: "Bật Funnel (mọi mạng)" / Start Host
```

URL (MagicDNS của máy bạn, xem trong app Host / `tailscale status`):

- `https://<your-machine>.ts.net/`
- QR join: `https://<your-machine>.ts.net/j/<CODE>`

**Bảo mật:** Funnel = trang login mở được từ internet; vẫn cần join code / `HOST_TOKEN`. Không share QR công khai. Stop Host khi không dùng.

Chỉ tailnet (an toàn hơn, phone cần app Tailscale cùng account):

```powershell
& "C:\Program Files\Tailscale\tailscale.exe" funnel reset
& "C:\Program Files\Tailscale\tailscale.exe" serve --bg 8787
```

---

## Dùng Telegram

1. Chat với [@BotFather](https://t.me/BotFather) → `/newbot` → lấy token  
2. Lấy user id qua [@userinfobot](https://t.me/userinfobot)  
3. Trong `.env`:

```env
TELEGRAM_BOT_TOKEN=123456:ABC...
TELEGRAM_ALLOWED_USER_IDS=123456789
```

4. Restart host  
5. Mở bot trên phone → `/start` → gõ lệnh tiếng Việt/Anh  

Lệnh bot:

| Lệnh | Mô tả |
|------|--------|
| `/start` | Giới thiệu |
| `/status` | Host + session |
| `/new` | Reset context Grok |
| `/cwd` | Workspace |
| `/help` | Trợ giúp |

---

## API nhanh

```http
GET  /api/health
GET  /api/me                 Authorization: Bearer <HOST_TOKEN>
POST /api/chat               { "message": "list files", "client_id": "phone1" }
WS   /ws/chat?token=<TOKEN>&client_id=phone1
```

WebSocket events: `ready`, `job_start`, `text`, `thought`, `tool`, `error`, `end`, `job_done`.

---

## Bảo mật (quan trọng)

Vì bạn chọn **quyền rộng** (`GROK_YOLO=true`):

1. Token dài, không commit `.env`
2. Chỉ allowlist Telegram user id của bạn
3. Ưu tiên **Tailscale** hơn public URL
4. Đặt `GROK_RULES` chặt (không `rm -rf`, không force-push, …)
5. `GROK_CWD` trỏ vào thư mục làm việc, không phải cả ổ `C:\`
6. Tắt host khi không dùng

Grok vẫn tôn trọng `--deny` rules nếu bạn thêm vào `grok_runner` sau này; mặc định YOLO + rules text.

---

## Kiến trúc code

```
DRemoteAI/
  app/
    main.py           # FastAPI + WebSocket
    grok_runner.py    # Spawn: grok -p --yolo --output-format streaming-json
    session_store.py  # Lưu hội thoại + grok sessionId (--resume)
    telegram_bot.py   # aiogram bridge
    auth.py           # Bearer / query token
    static/           # Mobile web UI
  run.py
  scripts/start.ps1
  .env.example
```

Mỗi tin nhắn remote → một process headless Grok. Session được **resume** (`--resume <sessionId>`) để giữ ngữ cảnh trong cùng hội thoại.

---

## Xử lý lỗi thường gặp

| Vấn đề | Cách xử lý |
|--------|------------|
| `Could not find grok binary` | Thêm Grok vào PATH hoặc set `GROK_BIN=C:\Users\...\ .grok\bin\grok.exe` |
| Auth Grok fail | Chạy `grok login` trên PC, hoặc set `XAI_API_KEY` |
| Telegram “Unauthorized” | Thêm đúng user id vào `TELEGRAM_ALLOWED_USER_IDS` |
| Phone không vào được | Kiểm tra bind `0.0.0.0`, firewall, hoặc dùng Tailscale |
| Agent quá “tự do” | `GROK_YOLO=false` (sẽ fail tool cần approve) hoặc siết `GROK_RULES` / `GROK_CWD` |

---

## Roadmap gợi ý

- [ ] Nút Cancel job trên Web/Telegram  
- [ ] Upload ảnh/file từ phone → agent  
- [ ] Multi-workspace picker  
- [ ] Bridge tới `grok agent serve` (ACP WebSocket) thay vì spawn từng `-p`  
- [ ] Windows Service / startup on login  

---

MIT — dùng trên máy của bạn, tự chịu trách nhiệm với quyền agent.
