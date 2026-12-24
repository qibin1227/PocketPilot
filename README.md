# PocketPilot

Free, modular, self-hosted tool that connects your iPhone (or Android) with your Windows PC.
Install only what you actually need — from a **~35 MB Lite install** (clipboard + OTP + AirDrop only) up to the full remote & local AI suite.

> 专为 Windows + iPhone / Android 打造的免费模块化本地工具：支持按需只装你需要的功能（最低 35 MB 极简版），随时可在面板一键开关或加装插件。

---

## Modular Editions (Pick Only What You Need)

When you run `install.bat`, pick the preset that fits you — or turn any module ON/OFF later from the PC Hub (**Modules** panel, no reinstall needed):

| Edition | Modules Included | Download Size |
| :--- | :--- | :---: |
| **Lite** | Universal Clipboard + Auto SMS & Email OTP + Send to PC (AirDrop/Handoff) | **~35 MB** (~15s) |
| **Standard** | Lite + Phone Remote, Trackpad, Live Screen + File Search & PDF | ~70 MB |
| **Full** | Everything + Local AI (Ollama), Offline Voice & Telegram Bot | ~320 MB |
| **Custom** | Pick each of the 6 modules individually (`Y/N`) | Up to you |

- Turning a module **OFF** disables its endpoints, stops its background threads, and hides it from your phone UI & Quick Links.
- Started with **Lite** and want Phone Remote or PDF tools later? Click **Install** next to that module right inside the PC Hub.

---

## Modules / Features

### 1. Universal Clipboard (`clipboard` — Core)
- **PC → iPhone**: copy text or take a screenshot (`Win + Shift + S`) on Windows, tap **Copy From PC** on iPhone, and paste anywhere.
- **iPhone → PC**: copy text or take a screenshot (swipe the thumbnail away), tap **Paste To PC**, and press `Ctrl + V` on Windows.
- Supports iPhone HEIC screenshots, PNG, JPG, and plain text on the same two Control Center buttons.

### 2. Auto SMS & Email OTP (`otp` — Core)
- **Direct Email OTP (Zero Phone Setup)**: connect Gmail, iCloud, QQ, or 163 Mail right inside the PC Hub using a 16-char App Password. When a verification email arrives, the code is copied to Windows `Ctrl + V` in under 1 second via read-only IMAP IDLE (never marks unread emails as read).
- **SMS OTP (iPhone Background Automation)**: when your iPhone receives an SMS code (Maybank TAC, CIMB, TnG, Shopee, Grab, Google, Apple, WeChat, etc.), it silently copies the 4–8 digit code to Windows `Ctrl + V` with a desktop toast.
- **Smart Dedup & Spam Guard**: ignores promos/newsletters, and deduplicates identical codes across SMS + Email for 60 seconds so you never get double popups.

### 3. Send to PC — AirDrop & Webpage Handoff (`airdrop` — Core)
Works from iPhone's built-in **Share** menu (takes zero Control Center space):
- **Photos, videos, PDFs**: select multiple files and send them uncompressed straight into your PC folder.
- **Webpages**: share from Chrome, Safari, or YouTube to open the page directly in your Windows browser.
- **Custom save folder**: pick any folder from the PC Hub (`Browse Folder`, default `Downloads\PocketPilot Drop`).

### 4. Phone Remote & Live Screen (`remote` — Optional Plugin, +15 MB)
Scan the PC QR code to open PocketPilot on your phone (on iPhone Safari, tap **Share → Add to Home Screen** to use it as a full-screen standalone app):
- Volume and brightness sliders + play/pause, next/prev, and mute.
- 1-tap scenes: Movie Mode, Instant Lock, Screen Off, Gaming Toggle, Study Mode, Sleep Timer.
- Live PC screen preview, wireless phone trackpad, and remote keyboard.

### 5. PC File Search & Offline PDF (`files` — Optional Plugin, +20 MB)
- Search files across OneDrive, Downloads, Desktop, and Documents from your phone and download them directly.
- Upload phone photos to your PC or combine them into a single PDF offline.
- Merge or compress PDFs locally on your PC.

### 6. Local AI, Offline Voice & Telegram (`ai` — Optional Plugin, +250 MB)
- **Local AI**: connects to [Ollama](https://ollama.com/download) (`qwen2.5:3b`) and auto-unloads after 2 minutes idle so games stay smooth. Free Gemini / Groq API keys are also supported.
- **Telegram Bot**: control your PC or send voice notes (transcribed offline via `faster-whisper`) from Telegram anywhere. Locked strictly to your own Telegram ID.
- **Safety Gate**: sleep, shutdown, closing apps, and temp cleanup ask for confirmation first.

### Works on Home Wi-Fi, or Anywhere via Tailscale (Optional)
- **Same Wi-Fi**: works out of the box with no extra app.
- **4G / 5G / Outside Wi-Fi**: install free [Tailscale](https://tailscale.com/download) on both devices — PocketPilot detects your `100.x.x.x` IP automatically.

---

## Quick Install (Windows 10 / 11)

Requires **Python 3.10+** ([python.org/downloads](https://www.python.org/downloads/) — tick **"Add Python to PATH"**).

1. Click green **`<> Code` → `Download ZIP`** and unzip it (or `git clone https://github.com/qibin1227/PocketPilot.git`).
2. Double-click **`install.bat`** and pick **Lite**, **Standard**, **Full**, or **Custom**.
3. The **PC Hub** opens in your browser with your QR Code, module switches, and personal links.
4. Scan the QR code with your phone camera (default PIN if asked: `2026`).
   - On iPhone Safari, tap **Share (`↑`) → Add to Home Screen** to pin it like a native app.
   - If Windows Firewall asks once, click **Allow**.

---

## iPhone Shortcuts Setup

Open the PC Hub (`http://127.0.0.1:8765/desktop`) to copy your personal links.

### A. Universal Clipboard (1-Click Install)
Tap each link on your iPhone, paste your `/q/clip?k=...` link when prompted, then add both to **Control Center** (`+ Add a Control → Run Shortcut`):
- [Install `PocketPilot - Copy From PC`](https://www.icloud.com/shortcuts/82885bc316404ec4b30b150a8c8dffbd)
- [Install `PocketPilot - Paste To PC`](https://www.icloud.com/shortcuts/23e33996d3e74c57a8c197d08159bfb0)

### B. Auto Email & SMS OTP

**Direct Email OTP (PC-only, ~20 seconds, no phone setup needed):**
1. Open the PC Hub (`http://127.0.0.1:8765/desktop`) and scroll to the **Email OTP** card.
2. For Gmail, open [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) (requires Google 2-Step Verification) and generate a 16-character App Password (for QQ / 163 Mail, use your IMAP authorization code; for iCloud, generate an App-Specific Password at `account.apple.com`).
3. Paste your email and 16-character App Password, then click **Test & Enable**. Your password stays locally inside `data/config.json`.

**Auto SMS OTP (iPhone Background Automation):**
1. Open **Shortcuts → Automation → `+` → Message**.
2. Change `Sender` to `Message contains` **`code`** (remove any extra `Sender` row), turn **Automation ON**, and **Confirm Before Run OFF**.
3. Add **Get Contents of URL**:
   - URL: your `/q/otp?k=...` link
   - Method: `POST` | Request Body: `JSON` | `Text` field: Key `text` = `Shortcut Input` (`Content`)
4. Optional: duplicate this automation and change `code` to `OTP`, `TAC`, and `验证码`.

### C. Send to PC (iOS Share Sheet)
1. Open **Shortcuts → `+`**, rename to **`Send to PC`**.
2. Tap **`ⓘ`** at the bottom → turn **Show in Share Sheet** ON.
3. Add **Repeat with Each** (`Shortcut Input`), and inside it add:
   - **Get Type** of `Repeat Item`
   - **If Any are true**: `Type is URL` or `Type contains Web`
     - **Get Contents of URL** → `/q/send?k=...` (`POST`, `Form`, `Text` field: `u` = `Repeat Item`)
   - **Otherwise**:
     - **Get Contents of URL** → `/q/send?k=...` (`POST`, `Form`, `File` field: `file` = `Repeat Item`)
   - **End If** → **End Repeat**

---

## Privacy & License

- Runs 100% locally on your own Windows PC — no external server or tracking.
- Your PIN, tokens, chat history, and logs stay inside `data/` (excluded via `.gitignore`).
- [MIT License](LICENSE)
