# PocketPilot 🚀

**Bring Apple Continuity (Universal Clipboard, Auto SMS OTP, Lossless AirDrop, Handoff) + a Local AI Phone Remote to Windows + iPhone — 100% free, self-hosted, and ~50 MB RAM idle.**

> **中文简介**：专为 **Windows + iPhone / Android** 打造的免费开源「苹果生态补完计划 + 本地 AI 电脑遥控器」。100% 纯本地运行、不吃内存，支持 **iPhone ↔ Windows 隔空双向文字/HEIC截图剪贴板**、**短信验证码 0 点击自动进电脑 `Ctrl+V`**、**系统分享菜单无损批量 AirDrop 原图/视频/文件 + 网页大屏接力**、**小白极简独立桌面 App（PWA）**，以及可选 Tailscale 4G/5G 全球遥控和本地免费 Ollama AI / 离线 Whisper 语音。

---

## 🎉 What's New in `v1.1` (100% Backward Compatible with `v1.0`)

- 📩 **Zero-Click SMS OTP Auto-Paste (`/q/otp`)**: Background iPhone Automation automatically extracts 4–8 digit OTP/TAC codes (Maybank, CIMB, TnG, Shopee, Grab, Google, Apple, GitHub, WeChat, Alipay, etc.), copies to Windows `Ctrl+V`, and shows a non-intrusive Windows desktop toast — **zero taps on your phone!**
- 🪂 **iOS Share Sheet `Send to PC` (`/q/send`)**: Share multiple photos, 4K videos, PDFs, or Chrome/Safari/YouTube links straight from Apple's native Share Sheet (uses **0 Control Center slots**). Files save 100% lossless into a **customizable PC folder** (`📁 Browse Folder` picker in PC Hub + tray quick-open), and webpages pop open instantly in your Windows browser!
- 📱 **Beginner-Friendly Mobile App Redesign**: Crisp Home-Screen App icons, Control-Center-style Volume/Brightness sliders & 4 big 1-tap scene cards as the default Home tab, clean 3-tab navigation, slide-over Settings sheet (geeky options neatly tucked away), and 1-tap `Add to Home Screen` guide.

---

## ✨ Full Feature Overview

| Feature | What it does |
| :--- | :--- |
| 📋 **Universal Clipboard (Text + Screenshots)** | Copy text or `Win+Shift+S` screenshots on Windows → paste on iPhone. Take a screenshot or copy text on iPhone → tap **one** Control Center button (`Paste To PC`) → press **`Ctrl+V`** on Windows! Native support for **iOS HEIC**, PNG, JPEG, WEBP, TIFF, and UTF-8 text. |
| 📩 **Zero-Click SMS OTP Sync** | Receive an OTP/TAC SMS on iPhone → silently extracts the exact code (filtering amounts, dates, ref numbers, hotlines & spam) → auto-copies to Windows `Ctrl+V` + desktop toast notification. |
| 🪂 **Lossless AirDrop & Webpage Handoff** | Share 10 original photos, videos, or PDFs from iPhone Share Sheet → saved uncompressed to your chosen PC folder. Share any Chrome / Safari / YouTube webpage → opens immediately on your PC browser. |
| 📱 **Standalone Mobile App (Zero App Store)** | Scan the Desktop QR Code → tap **Share → Add to Home Screen** for a full-screen dark-mode remote app: big volume/brightness sliders, 1-tap scenes, live screen preview, wireless trackpad & keyboard, file search & offline PDF studio. |
| 🤖 **Local AI Agent & Offline Voice (Optional)** | Chat or send voice notes (`faster-whisper` CPU) in English/Chinese to find files, summarize/quiz local PDFs/DOCX/PPTX, or control your PC. Works with local **Ollama** (auto-unloads after 2 min idle → zero gaming lag) or free **Gemini / Groq** APIs. |
| 🌍 **Works on Wi-Fi or Anywhere on 4G/5G** | Works on local Wi-Fi out of the box with zero extra software. Install free **Tailscale** and PocketPilot auto-detects your permanent `100.x.x.x` IP for global 4G/5G control. |

---

## ⚡ 1-Minute Quick Start (Windows 10 / 11)

### Prerequisites
- **Windows 10 or Windows 11**
- **Python 3.10+** ([python.org/downloads](https://www.python.org/downloads/) — check **"Add Python to PATH"**)

### Install & Run
1. Download ZIP (`Code → Download ZIP` & Extract) or clone:
   ```bash
   git clone https://github.com/qibin1227/PocketPilot.git
   cd PocketPilot
   ```
2. Double-click **`install.bat`**!
   - Automatically creates `.venv`, installs dependencies, creates a **PocketPilot** Desktop shortcut, optionally enables Windows Startup, and launches PocketPilot in the system tray.
3. A **PC Pairing Hub** opens in your browser with a **QR Code**.
4. Point your phone camera at the QR Code → tap **Share (`↑`) → Add to Home Screen** to install PocketPilot as a standalone full-screen app!
   - Default manual PIN: **`2026`** (change anytime in **⚙️ Settings**).
   - If Windows Firewall asks on first run, click **Allow access** (Private networks).

> 💡 **No GPU, No Ollama, No Tailscale required** for everyday Wi-Fi use!

---

## 📋 iPhone Continuity Setup (Zero Clutter!)

Open your **PC Pairing Hub** (`http://127.0.0.1:8765/desktop`) to copy your personal `/q/clip`, `/q/otp`, and `/q/send` URLs.

### 1. Control Center: 2-in-1 Universal Clipboard (Text + Screenshots!)
> 🔗 **1-Click Install on iPhone (Recommended — 10 Seconds!):**
> Tap each link on iPhone, paste your `/q/clip?k=...` URL from the PC Pairing Hub when prompted, and tap **Add Shortcut**:
> - 📥 **[Install `PocketPilot - Copy From PC`](https://www.icloud.com/shortcuts/82885bc316404ec4b30b150a8c8dffbd)** *(PC Text / `Win+Shift+S` Screenshot → iPhone Paste)*
> - 📤 **[Install `PocketPilot - Paste To PC`](https://www.icloud.com/shortcuts/23e33996d3e74c57a8c197d08159bfb0)** *(Smart 2-in-1: iPhone Text OR Fresh Screenshot → PC `Ctrl+V`)*

Pin both to **iPhone Control Center** (swipe down top-right → `+` → `+ Add a Control` → `Run Shortcut`).

<details>
<summary>Or build manually in Apple Shortcuts (60 seconds)</summary>

- **`Copy From PC`**:
  1. `Get Contents of URL` → your `/q/clip?k=...` URL (`Method: GET`)
  2. `Copy to Clipboard`
- **`Paste To PC`** (Smart 2-in-1 — server SHA-256 + `Date Taken` auto-detects text vs fresh screenshot, zero `If` needed!):
  1. `Get Clipboard`
  2. `Get Latest Screenshots` (`1 screenshot`)
  3. `Get Contents of URL` → your `/q/clip?k=...` URL (`Method: POST`, `Request Body: Form`):
     - `File` | Key: `clip` | Value: `Clipboard`
     - `File` | Key: `shot` | Value: `Latest Screenshots`
     - `Text` | Key: `shot_time` | Value: `Latest Screenshots` *(tap → `Date Taken`)*

</details>

---

### 2. Background Auto SMS OTP → PC `Ctrl+V` (0 Control Center Slots!)
Runs silently in the background whenever an OTP/TAC SMS arrives — you don't even have to unlock your phone:

1. Open iPhone **Shortcuts** → **`Automation`** tab → **`+`** → **`Message`**.
2. Change `Sender` to **`Message`** → `contains` **`code`** (delete any extra `Sender` row).
3. Turn **`Automation` ON** and **`Confirm Before Run` OFF** (`Run Immediately`).
4. Add 1 action: **`Get Contents of URL`**:
   - URL: your `/q/otp?k=...` URL from PC Pairing Hub
   - `Method`: **`POST`** | `Request Body`: **`JSON`**
   - Add `Text` field → Key: **`text`** | Value: **`Shortcut Input`** *(property: `Content`)*
5. *(Optional)* Long-press → **`Duplicate`** 3 times and change `code` to **`OTP`**, **`TAC`**, and **`验证码`** to cover all local banks & apps!

---

### 3. Share Sheet `Send to PC` — Lossless AirDrop & Webpage Handoff (0 Control Center Slots!)
Lives cleanly inside iOS's native **Share Sheet** (Photos, Chrome, Safari, YouTube, Files/PDF):

1. Open iPhone **Shortcuts** → **`+`** → rename to **`Send to PC`**.
2. Tap **`ⓘ`** at bottom → toggle **`Show in Share Sheet`** **ON**.
3. Add **`Repeat with Each`** (`Shortcut Input`).
4. Inside the loop:
   - Add **`Get Type`** of **`Repeat Item`**.
   - Add **`If Any are true`**: `Type` **`is`** `URL` **OR** `Type` **`contains`** `Web`
     - Inside `If`: **`Get Contents of URL`** → your `/q/send?k=...` URL (`POST`, `Form`, **`Text`** field: Key **`u`** = **`Repeat Item`**)
   - **`Otherwise`**:
     - Inside `Otherwise`: **`Get Contents of URL`** → your `/q/send?k=...` URL (`POST`, `Form`, **`File`** field: Key **`file`** = **`Repeat Item`**)
   - **`End If`** → **`End Repeat`**.
5. Customize where received files go anytime via **`📁 Browse Folder`** on the PC Pairing Hub (default: `Downloads\PocketPilot Drop`)!

---

## 🌍 Optional Upgrades (Zero Cost)

### 1. Control Anywhere on 4G/5G (Tailscale)
1. Install free [Tailscale](https://tailscale.com/download) on both Windows and your phone and sign in with the same account.
2. Refresh PocketPilot's PC Pairing Hub — it **automatically detects** your permanent `100.x.x.x` Tailscale IP and updates all Quick Shortcut URLs!

### 2. Local Offline AI Brain (Ollama)
1. Install [Ollama](https://ollama.com/download) and pull a lightweight model:
   ```bash
   ollama pull qwen2.5:3b
   ```
2. PocketPilot connects to `http://127.0.0.1:11434` automatically and unloads after 2 minutes idle (`OLLAMA_KEEP_ALIVE=2m`) for 0% gaming lag.
   - *Tip:* On older NVIDIA drivers where CUDA fails, set `"ollama_force_vulkan": true` in `data/config.json`.
   - *No GPU?* Switch **AI Brain** in **⚙️ Settings** to free **Google Gemini API** or **Groq API**.

### 3. Telegram Bot Control (with Offline Voice Notes)
1. Message `@BotFather` on Telegram → `/newbot` → copy your Bot Token.
2. Paste it into PocketPilot's **PC Pairing Hub** (or **⚙️ Settings**) → click **Auto-Detect My Telegram ID & Pair** → tap **Start** in your bot.

---

## 🔒 Privacy & Security Architecture

- **100% Self-Hosted:** Runs strictly on your own Windows machine; zero cloud servers or telemetry.
- **Secrets Isolated:** Your PIN, signing keys, Telegram token, chat history, and logs live exclusively inside `data/` (excluded via `.gitignore`).
- **Path Sandbox:** File browsing/search is restricted to your home folder and blocks access to PocketPilot's internal config/database.
- **Safety Approval Gate:** Potentially disruptive actions (Sleep, Shutdown, Kill Process, Clean Temp) require explicit confirmation before executing.

---

## 🗂️ Project Structure

```text
PocketPilot/
├── run_pocketpilot.py     # Windowless launcher + Windows system tray icon & desktop toasts
├── install.bat            # 1-click Windows venv & shortcut installer
├── requirements.txt       # Python dependencies
├── app/
│   ├── server.py          # FastAPI server, PWA routes & /q/* (clip, otp, send, quick triggers)
│   ├── pc_controls.py     # Win32 clipboard (CF_DIB + HEIC), OTP extractor, audio, brightness, scenes
│   ├── ai_agent.py        # Hybrid deterministic + LLM tool-calling agent
│   ├── files_docs.py      # Fuzzy file search, PDF/DOCX/PPTX reader & offline PDF tools
│   ├── telegram_bot.py    # Single-user locked Telegram bridge with persistent keyboard
│   ├── voice.py           # Offline faster-whisper CPU voice transcription
│   ├── watcher.py         # Task completion watcher & timed reminders/auto-sleep
│   ├── safety.py          # Confirmation gate for destructive actions
│   ├── auth.py            # PIN, HMAC session cookies & rate limiting
│   └── config.py          # Config management, LAN & Tailscale IP auto-detection
└── static/                # Beginner-friendly Mobile PWA (w/ icons) & Desktop PC Hub
```

---

## 📄 License

[MIT License](LICENSE) — free to use, modify, and share!
