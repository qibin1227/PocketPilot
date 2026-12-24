# PocketPilot

Free, self-hosted tool that connects your iPhone (or Android) with your Windows PC.
Lightweight (~50 MB RAM idle), runs locally on your own computer, no paid subscription or cloud account needed.

> 专为 Windows + iPhone / Android 打造的免费本地工具：补齐隔空剪贴板、自动同步短信验证码、无损传图/视频、手机遥控与文件互传。

---

## Features

### 1. Universal Clipboard (Text + Screenshots)
- **PC → iPhone**: copy text or take a screenshot (`Win + Shift + S`) on Windows, tap **Copy From PC** on iPhone, and paste anywhere.
- **iPhone → PC**: copy text or take a screenshot (swipe the preview away), tap **Paste To PC**, and press `Ctrl + V` on Windows.
- Handles iPhone HEIC screenshots, PNG, JPG, and plain text using the same two Control Center buttons.

### 2. Auto SMS OTP to PC (`Ctrl + V`)
- When your iPhone receives an SMS verification code (Maybank TAC, CIMB, TnG, Shopee, Grab, Google, Apple, WeChat, etc.), it automatically copies the 4–8 digit code to your Windows clipboard and shows a desktop notification.
- Runs silently in the background via iOS Shortcuts Automation — no need to touch or unlock your phone.
- Filters out normal and promotional SMS so spam never overwrites your clipboard.

### 3. Send to PC (AirDrop + Open Link on PC)
Works straight from iPhone's native **Share** menu (uses zero Control Center space):
- **Photos, videos, PDFs**: select multiple files and send them uncompressed to your PC folder.
- **Webpages**: share from Chrome, Safari, or YouTube to open the same page immediately in your Windows browser.
- **Custom folder**: change where received files are saved anytime from the PC dashboard (`Browse Folder`, default `Downloads\PocketPilot Drop`).

### 4. Phone Remote & Standalone App
Scan the QR code on your PC to open PocketPilot on your phone (on iPhone Safari, tap **Share → Add to Home Screen** to use it like a normal full-screen app):
- Volume and brightness sliders + media play/pause, next/prev, and mute.
- 1-tap scenes: Movie Mode, Instant Lock, Screen Off, Gaming Toggle, Study Mode, and 30-min Sleep Timer.
- Live PC screen view, wireless touch trackpad, and remote keyboard.

### 5. PC File Search & Offline PDF Tools
- Search files across OneDrive, Downloads, Desktop, and Documents from your phone and download them directly.
- Upload phone photos to your PC or combine them into a single PDF offline.
- Merge or compress PDFs locally on your PC.

### 6. Home Wi-Fi Ready, Optional 4G/5G Anywhere
- **Same Wi-Fi**: works out of the box with no extra software.
- **Outside on 4G/5G**: install free [Tailscale](https://tailscale.com/download) on both devices — PocketPilot detects your `100.x.x.x` IP automatically.

### 7. Optional Local AI & Telegram Control
Completely optional — all features above work without setting these up:
- **Local AI**: connects to [Ollama](https://ollama.com/download) (`qwen2.5:3b`) and auto-unloads after 2 minutes idle so it won't affect gaming. Free Gemini / Groq API keys are also supported.
- **Telegram Bot**: control your PC or send voice notes (transcribed offline via `faster-whisper`) from Telegram anywhere. Locked strictly to your own Telegram ID.
- **Safety Confirmation**: sleep, shutdown, closing apps, and temp cleanup ask for confirmation first.

---

## Quick Install (Windows 10 / 11)

Requires **Python 3.10+** ([python.org/downloads](https://www.python.org/downloads/) — tick **"Add Python to PATH"** during setup).

1. Click green **`<> Code` → `Download ZIP`** and extract it (or run `git clone https://github.com/qibin1227/PocketPilot.git`).
2. Double-click **`install.bat`**.
   - Creates `.venv`, installs dependencies, adds a Desktop shortcut, and starts PocketPilot in your system tray.
3. A browser page opens with your **QR Code** and personal links.
4. Scan the QR code with your phone camera (default PIN if asked: `2026`).
   - On iPhone Safari, tap **Share (`↑`) → Add to Home Screen** to save it as a standalone app.
   - If Windows Firewall asks once, click **Allow**.

---

## iPhone Shortcuts Setup

Open the PC dashboard (`http://127.0.0.1:8765/desktop`) to copy your personal links.

### A. Universal Clipboard (1-Click Install)
Tap each link on your iPhone, paste your `/q/clip?k=...` link when prompted, then pin both to **Control Center** (`+ Add a Control → Run Shortcut`):
- [Install `PocketPilot - Copy From PC`](https://www.icloud.com/shortcuts/82885bc316404ec4b30b150a8c8dffbd)
- [Install `PocketPilot - Paste To PC`](https://www.icloud.com/shortcuts/23e33996d3e74c57a8c197d08159bfb0)

### B. Auto SMS OTP (Background Automation)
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

- Runs 100% locally on your own Windows PC — no cloud relay or tracking.
- Your PIN, tokens, chat history, and logs stay inside `data/` (excluded via `.gitignore`).
- [MIT License](LICENSE)
