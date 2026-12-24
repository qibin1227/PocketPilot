# PocketPilot 🚀

**Turn your phone into a local AI remote & universal clipboard for Windows — 100% free, self-hosted, and ultra-lightweight (~50 MB RAM idle).**

> **中文简介**：专为 **Windows + iPhone / Android** 打造的免费开源「本地 AI 电脑遥控器 + 隔空文字/截图剪贴板」。无需云服务、不吃内存，支持局域网扫码即用、iPhone 控制中心一键双向传文字与高清截图（原生支持苹果 HEIC 截图）、可选 Tailscale 4G/5G 全球控制、以及可选本地 Ollama / 离线 Whisper 语音控制。

---

## ✨ Why PocketPilot?

| Feature | What it does |
| :--- | :--- |
| 📋 **iPhone ↔ Windows Universal Clipboard** | Copy text or `Win+Shift+S` screenshots on Windows → paste on iPhone. Take a screenshot or copy text on iPhone → tap **one** Control Center button (`Paste To PC`) → press **`Ctrl+V`** on Windows! Supports **iOS HEIC**, PNG, JPEG, WEBP, TIFF, and UTF-8 text automatically. |
| 📱 **Zero-Install Mobile Remote (PWA)** | Scan the Desktop QR Code to open a dark-mode phone app: wireless trackpad & keyboard, live PC screen preview, volume/brightness/media controls, and 1-tap scenes (`Bed/Movie`, `Gaming Boost`, `Study Focus`, `Goodnight Auto-Sleep`, `Away Lock`). |
| 📁 **Smart File Finder & Offline PDF Studio** | Fuzzy-search files across OneDrive, Downloads, Desktop, and Documents from your phone and download them instantly. Merge PDFs or convert whiteboard photos into a single PDF 100% offline. |
| 🤖 **Local AI Agent & Offline Voice (Optional)** | Chat or send voice notes (offline `faster-whisper` CPU) in English or Chinese to find files, summarize/quiz local PDFs/DOCX/PPTX, or control your PC. Works with local **Ollama** (auto-unloads after 2 min idle → zero gaming lag) or free **Gemini / Groq** APIs. |
| ✈️ **Telegram Bot + Safety Gate (Optional)** | Control your PC from Telegram anywhere on 4G/5G, strictly locked to your personal Telegram user ID, with a confirmation gate for destructive actions (sleep/shutdown/kill apps/clean temp). |
| 🌍 **Works on Wi-Fi or Anywhere on 4G/5G** | Zero extra apps needed on home Wi-Fi. Install free **Tailscale** and PocketPilot auto-detects your private `100.x.x.x` IP for instant global 4G/5G access. |

---

## ⚡ 1-Minute Quick Start (Windows 10 / 11)

### Prerequisites
- **Windows 10 or Windows 11**
- **Python 3.10+** ([python.org/downloads](https://www.python.org/downloads/) — check **"Add Python to PATH"**)

### Install & Run
1. Download or clone this repo:
   ```bash
   git clone https://github.com/qibin1227/PocketPilot.git
   cd PocketPilot
   ```
2. Double-click **`install.bat`**!
   - Automatically creates `.venv`, installs dependencies, adds a **PocketPilot** Desktop shortcut, optionally enables Windows Startup, and launches PocketPilot in the system tray.
3. A **PC Pairing Hub** opens in your browser with a **QR Code**.
4. Point your phone camera at the QR Code → tap **Share → Add to Home Screen** (optional).
   - Default manual PIN: **`2026`** (change anytime in **System → Settings**).
   - If Windows Firewall asks on first run, click **Allow access** (Private networks).

> 💡 **No GPU, No Ollama, No Tailscale required** for Level 1! The Mobile Remote, Trackpad, Live Screen, File Finder, PDF Studio, and Universal Clipboard all work immediately.

---

## 📋 iPhone Control Center: 2-in-1 Universal Clipboard (Text + Screenshots!)

Make your Windows PC + iPhone feel like Apple's native Universal Clipboard — right from **iPhone Control Center**!

First, open the **PC Pairing Hub** (`http://127.0.0.1:8765/desktop`) and copy your personal **`Copy From PC` / `Paste To PC`** URL:
```text
http://<YOUR_PC_IP>:8765/q/clip?k=<YOUR_SECRET_KEY>
```

> 🔗 **1-Click Install on iPhone (Recommended — 10 Seconds!):**
> Just tap each link on your iPhone, paste your `/q/clip?k=...` URL from the PC Pairing Hub when prompted, and tap **Add Shortcut**:
> - 📥 **[Install `PocketPilot - Copy From PC`](https://www.icloud.com/shortcuts/82885bc316404ec4b30b150a8c8dffbd)** *(PC Text / `Win+Shift+S` Screenshot → iPhone Paste)*
> - 📤 **[Install `PocketPilot - Paste To PC`](https://www.icloud.com/shortcuts/23e33996d3e74c57a8c197d08159bfb0)** *(Smart 2-in-1: iPhone Text OR Fresh Screenshot → PC `Ctrl+V`)*

### Or Build in 60 Seconds in Apple Shortcuts

#### 1. `Copy From PC` (PC Text or `Win+Shift+S` Screenshot → iPhone Paste)
1. **Get Contents of URL** → paste your `/q/clip?k=...` URL (`Method`: `GET`)
2. **Copy to Clipboard** *(takes `Contents of URL` automatically)*

#### 2. `Paste To PC` (Smart 2-in-1: iPhone Text OR Fresh Screenshot → PC `Ctrl+V`)
No `If` blocks needed! PocketPilot's server uses SHA-256 fingerprinting + `Date Taken` to automatically detect whether you just copied text or took a new screenshot:
1. **Get Clipboard**
2. **Get Latest Screenshots** (`1 screenshot`)
3. **Get Contents of URL** → paste your `/q/clip?k=...` URL:
   - `Method`: **`POST`**
   - `Request Body`: **`Form`**
   - Add 3 fields:
     - `File` | Key: **`clip`** | Value: **`Clipboard`**
     - `File` | Key: **`shot`** | Value: **`Latest Screenshots`**
     - `Text` | Key: **`shot_time`** | Value: **`Latest Screenshots`** *(tap it → set property to **`Date Taken`**)*

#### 3. Pin to iPhone Control Center
Swipe down from the top-right corner → tap **`+`** → **`+ Add a Control`** → search **`Run Shortcut`** → add **`Copy From PC`** and **`Paste To PC`**.

**How to use every day:**
- **PC → iPhone:** Press `Ctrl+C` (text/image file) or `Win+Shift+S` (screenshot) → swipe down on iPhone → tap **`Copy From PC`** → Paste anywhere!
- **iPhone → PC (Screenshot):** Take a screenshot → swipe the bottom-left thumbnail away to save → swipe down → tap **`Paste To PC`** → press **`Ctrl+V`** on Windows!
- **iPhone → PC (Text):** Copy any text/OTP/link → swipe down → tap **`Paste To PC`** → press **`Ctrl+V`** on Windows!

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
2. PocketPilot connects to `http://127.0.0.1:11434` automatically and unloads the model after 2 minutes idle (`OLLAMA_KEEP_ALIVE=2m`) so your GPU stays 100% free for gaming.
   - *Tip:* On older NVIDIA drivers where CUDA fails, set `"ollama_force_vulkan": true` in `data/config.json`.
   - *No GPU?* Switch **AI Brain Provider** in Settings to free **Google Gemini API** or **Groq API**.

### 3. Telegram Bot Control (with Offline Voice Notes)
1. Message `@BotFather` on Telegram → `/newbot` → copy your Bot Token.
2. Paste it into PocketPilot's **PC Pairing Hub** (or Settings) → click **Auto-Detect My Telegram ID & Pair** → tap **Start** in your bot.
3. Send text or voice notes (`"Send me my latest report PDF"`, `"Set volume to 30"`, `"Check PC status"`).

---

## 🔒 Privacy & Security Architecture

- **100% Self-Hosted:** Runs strictly on your own Windows machine; zero cloud accounts or telemetry required.
- **Secrets Isolated:** Your PIN, signing keys, Telegram token, chat history, and logs live exclusively inside `data/` (excluded via `.gitignore`).
- **Path Sandbox:** File browsing and search are restricted to your own user home directory and block access to PocketPilot's internal config/database.
- **Safety Approval Gate:** Potentially disruptive actions (Sleep, Shutdown, Kill Process, Clean Temp) require explicit confirmation before executing.

---

## 🗂️ Project Structure

```text
PocketPilot/
├── run_pocketpilot.py     # Windowless launcher + Windows system tray icon
├── install.bat            # 1-click Windows venv & shortcut installer
├── requirements.txt       # Python dependencies
├── app/
│   ├── server.py          # FastAPI server, PWA routes & /q/* Quick Triggers
│   ├── pc_controls.py     # Win32 clipboard (CF_DIB + HEIC), audio, brightness, trackpad, scenes
│   ├── ai_agent.py        # Hybrid deterministic + LLM tool-calling agent
│   ├── files_docs.py      # Fuzzy file search, PDF/DOCX/PPTX reader & offline PDF tools
│   ├── telegram_bot.py    # Single-user locked Telegram bridge with persistent keyboard
│   ├── voice.py           # Offline faster-whisper CPU voice transcription
│   ├── watcher.py         # Task completion watcher & timed reminders/auto-sleep
│   ├── safety.py          # Confirmation gate for destructive actions
│   ├── auth.py            # PIN, HMAC session cookies & rate limiting
│   └── config.py          # Config management, LAN & Tailscale IP auto-detection
└── static/                # Mobile PWA & Desktop QR Pairing Hub (HTML/CSS/JS)
```

---

## 📄 License

[MIT License](LICENSE) — free to use, modify, and share!
