from __future__ import annotations

import json
import secrets
import socket
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = DATA_DIR / "config.json"
DB_PATH = DATA_DIR / "pocketpilot.db"

USER_HOME = Path.home()
DROP_DIR = USER_HOME / "Downloads" / "PocketPilot Drop"
try:
    DROP_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass

def _default_docs_dir() -> Path:
    """Auto-detect the user's primary OneDrive or Documents folder on any Windows PC."""
    try:
        for p in sorted(USER_HOME.iterdir()):
            if p.is_dir() and p.name.lower().startswith("onedrive"):
                return p
    except OSError:
        pass
    docs = USER_HOME / "Documents"
    return docs if docs.exists() else USER_HOME


DEFAULT_LAUNCHERS = [
    {"id": "chrome", "name": "Chrome", "icon": "🌐", "target": r"C:\Program Files\Google\Chrome\Application\chrome.exe"},
    {"id": "vscode", "name": "VS Code", "icon": "💻", "target": str(USER_HOME / r"AppData\Local\Programs\Microsoft VS Code\Code.exe")},
    {"id": "capcut", "name": "CapCut", "icon": "🎬", "target": str(USER_HOME / r"AppData\Local\CapCut\Apps\CapCut.exe")},
    {"id": "valorant", "name": "VALORANT", "icon": "🎯", "target": r"C:\Riot Games\Riot Client\RiotClientServices.exe", "args": "--launch-product=valorant --launch-patchline=live"},
    {"id": "explorer", "name": "My Docs", "icon": "📁", "target": str(_default_docs_dir())},
    {"id": "youtube", "name": "YouTube", "icon": "▶️", "target": "https://www.youtube.com"},
    {"id": "spotify", "name": "Spotify Web", "icon": "🎵", "target": "https://open.spotify.com"},
]

DEFAULT_CONFIG: dict[str, Any] = {
    "pin": "2026",
    "secret_key": "",
    "pair_token": "",
    "port": 8765,
    "ai_provider": "ollama",  # "ollama" | "gemini" | "groq"
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "qwen2.5:3b",
    "ollama_keep_alive": "2m",
    "ollama_force_vulkan": False,
    "gemini_api_key": "",
    "gemini_model": "gemini-2.5-flash",
    "groq_api_key": "",
    "groq_model": "llama-3.3-70b-versatile",
    "telegram_enabled": False,
    "telegram_bot_token": "",
    "telegram_allowed_user_id": "",
    "email_otp_enabled": False,
    "email_otp_address": "",
    "email_otp_password": "",
    "email_otp_host": "",
    "drop_dir": str(DROP_DIR),
    "send_auto_open_folder": True,
    "launchers": DEFAULT_LAUNCHERS,
}


def load_config() -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        try:
            saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    changed = False
    if not cfg.get("secret_key"):
        cfg["secret_key"] = secrets.token_hex(32)
        changed = True
    if not cfg.get("pair_token"):
        cfg["pair_token"] = secrets.token_urlsafe(16)
        changed = True
    if changed or not CONFIG_PATH.exists():
        save_config(cfg)
    return cfg


def save_config(cfg: dict[str, Any]) -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    return cfg


def get_lan_ip() -> str:
    """Return the primary local Wi-Fi/LAN IPv4 address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except Exception:
        pass
    return "127.0.0.1"


def get_tailscale_ip() -> str:
    """Detect local Tailscale CGNAT IPv4 (100.64.0.0/10) if Tailscale is connected."""
    try:
        import psutil
        for ifname, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if a.family == socket.AF_INET and a.address.startswith("100."):
                    parts = a.address.split(".")
                    if len(parts) == 4 and 64 <= int(parts[1]) <= 127:
                        return a.address
    except Exception:
        pass
    return ""


def get_public_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return config safe for sending to authenticated UI (masks secrets lightly where helpful)."""
    return {
        "pin_set": bool(cfg.get("pin")),
        "port": cfg.get("port", 8765),
        "ai_provider": cfg.get("ai_provider", "ollama"),
        "ollama_url": cfg.get("ollama_url", "http://127.0.0.1:11434"),
        "ollama_model": cfg.get("ollama_model", "qwen2.5:3b"),
        "ollama_keep_alive": cfg.get("ollama_keep_alive", "2m"),
        "gemini_api_key_set": bool(cfg.get("gemini_api_key")),
        "gemini_model": cfg.get("gemini_model", "gemini-2.5-flash"),
        "groq_api_key_set": bool(cfg.get("groq_api_key")),
        "groq_model": cfg.get("groq_model", "llama-3.3-70b-versatile"),
        "telegram_enabled": bool(cfg.get("telegram_enabled")),
        "telegram_bot_token_set": bool(cfg.get("telegram_bot_token")),
        "telegram_allowed_user_id": str(cfg.get("telegram_allowed_user_id", "")),
        "email_otp_enabled": bool(cfg.get("email_otp_enabled")),
        "email_otp_address": str(cfg.get("email_otp_address", "")),
        "email_otp_password_set": bool(cfg.get("email_otp_password")),
        "email_otp_host": str(cfg.get("email_otp_host", "")),
        "drop_dir": cfg.get("drop_dir", str(DROP_DIR)),
        "send_auto_open_folder": bool(cfg.get("send_auto_open_folder", True)),
        "launchers": cfg.get("launchers", DEFAULT_LAUNCHERS),
        "lan_ip": get_lan_ip(),
    }
