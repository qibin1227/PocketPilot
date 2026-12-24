from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

from .config import BASE_DIR, load_config, save_config

# Official modular plugin registry for PocketPilot v2.0.
# Each module can be toggled ON/OFF at runtime and installed independently via requirements/<mod>.txt.
MODULE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "clipboard",
        "name": "Universal Clipboard",
        "zh_name": "隔空双向剪贴板",
        "icon": "📋",
        "desc": "Copy From PC / Paste To PC for text & HEIC/PNG screenshots",
        "zh_desc": "电脑 ↔ 手机双向文字与截图同步（支持 HEIC / PNG / JPG）",
        "tier": "core",
        "size_hint": "核心内置",
        "req_file": "requirements/core.txt",
        "check_imports": [("pyperclip", "pyperclip"), ("PIL", "Pillow")],
    },
    {
        "id": "otp",
        "name": "Auto SMS & Email OTP",
        "zh_name": "短信 + 邮箱验证码自动粘贴",
        "icon": "📩",
        "desc": "Zero-click SMS & direct Gmail/IMAP Email OTP sync to PC Ctrl+V with dedup & toast",
        "zh_desc": "短信或 Gmail/邮箱收到验证码后 1 秒自动进电脑 Ctrl+V（60秒防重）",
        "tier": "core",
        "size_hint": "核心内置",
        "req_file": "requirements/core.txt",
        "check_imports": [("pyperclip", "pyperclip")],
    },
    {
        "id": "airdrop",
        "name": "Send to PC (AirDrop & Handoff)",
        "zh_name": "无损 AirDrop 与网页接力",
        "icon": "🪂",
        "desc": "iOS Share Sheet lossless photos/videos/PDFs & open webpages on PC",
        "zh_desc": "iOS 系统分享菜单无损传多图/视频/文件 + 网页大屏秒开",
        "tier": "core",
        "size_hint": "核心内置",
        "req_file": "requirements/core.txt",
        "check_imports": [("PIL", "Pillow")],
    },
    {
        "id": "remote",
        "name": "Phone Remote & Screen",
        "zh_name": "手机遥控、触控板与实时屏幕",
        "icon": "🎛️",
        "desc": "Volume, brightness, media keys, 1-tap scenes, trackpad & live screen",
        "zh_desc": "音量/亮度滑块、一键追剧/锁屏/游戏场景、无线触控板、看屏幕",
        "tier": "plugin",
        "size_hint": "+15 MB",
        "req_file": "requirements/remote.txt",
        "check_imports": [
            ("mss", "mss"),
            ("pycaw", "pycaw"),
            ("screen_brightness_control", "screen-brightness-control"),
        ],
    },
    {
        "id": "files",
        "name": "File Finder & Offline PDF",
        "zh_name": "电脑搜文件与离线 PDF",
        "icon": "📁",
        "desc": "Search/download PC files, photos-to-PDF, merge & compress PDFs",
        "zh_desc": "手机搜电脑文件下载、照片一键转 PDF、离线合并/压缩 PDF",
        "tier": "plugin",
        "size_hint": "+20 MB",
        "req_file": "requirements/files.txt",
        "check_imports": [
            ("pypdf", "pypdf"),
            ("docx", "python-docx"),
            ("pptx", "python-pptx"),
        ],
    },
    {
        "id": "ai",
        "name": "AI Agent, Voice & Telegram",
        "zh_name": "本地 AI、离线语音与 Telegram",
        "icon": "🤖",
        "desc": "Local Ollama / Gemini / Groq chat, Telegram bot & offline Whisper voice",
        "zh_desc": "本地 Ollama / 云端免费 AI 对话、Telegram 4G/5G 控电脑、离线语音",
        "tier": "plugin",
        "size_hint": "+250 MB",
        "req_file": "requirements/ai.txt",
        "check_imports": [
            ("httpx", "httpx"),
            ("faster_whisper", "faster-whisper"),
        ],
    },
]

MODULE_MAP: dict[str, dict[str, Any]] = {m["id"]: m for m in MODULE_CATALOG}


def get_missing_packages(mod_id: str) -> list[str]:
    spec_info = MODULE_MAP.get(mod_id)
    if not spec_info:
        return []
    missing: list[str] = []
    for mod_name, pkg_name in spec_info.get("check_imports", []):
        try:
            spec = importlib.util.find_spec(mod_name)
        except Exception:
            spec = None
        if spec is None:
            missing.append(pkg_name)
    return missing


def is_module_installed(mod_id: str) -> bool:
    return len(get_missing_packages(mod_id)) == 0


def get_enabled_modules(cfg: dict[str, Any] | None = None) -> dict[str, bool]:
    """Return effective {module_id: enabled_bool} map.
    For existing users without a 'modules' key, every installed module defaults to ON (100% backward compatible)."""
    c = cfg if cfg is not None else load_config()
    saved = c.get("modules")
    if not isinstance(saved, dict):
        saved = {}
    out: dict[str, bool] = {}
    for m in MODULE_CATALOG:
        mid = m["id"]
        if mid in saved:
            out[mid] = bool(saved[mid])
        else:
            out[mid] = True if m["tier"] == "core" else is_module_installed(mid)
    return out


def is_module_active(mod_id: str, cfg: dict[str, Any] | None = None) -> bool:
    return bool(get_enabled_modules(cfg).get(mod_id, False))


def set_module_enabled(mod_id: str, enabled: bool) -> dict[str, Any]:
    if mod_id not in MODULE_MAP:
        return {"ok": False, "error": f"Unknown module: {mod_id}"}
    cfg = load_config()
    mods = get_enabled_modules(cfg)
    mods[mod_id] = bool(enabled)
    cfg["modules"] = mods
    save_config(cfg)
    return {"ok": True, "module": mod_id, "enabled": mods[mod_id], "modules": list_modules_status(cfg)}


def list_modules_status(cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    c = cfg if cfg is not None else load_config()
    enabled_map = get_enabled_modules(c)
    items: list[dict[str, Any]] = []
    for m in MODULE_CATALOG:
        mid = m["id"]
        missing = get_missing_packages(mid)
        installed = len(missing) == 0
        items.append({
            "id": mid,
            "name": m["name"],
            "zh_name": m["zh_name"],
            "icon": m["icon"],
            "desc": m["desc"],
            "zh_desc": m["zh_desc"],
            "tier": m["tier"],
            "size_hint": m["size_hint"],
            "req_file": m["req_file"],
            "installed": installed,
            "missing": missing,
            "enabled": bool(enabled_map.get(mid, False)),
        })
    return items


def install_module_packages(mod_id: str) -> dict[str, Any]:
    """Install optional dependencies for a plugin module into the active Python environment."""
    info = MODULE_MAP.get(mod_id)
    if not info:
        return {"ok": False, "error": f"Unknown module: {mod_id}"}
    req_path = BASE_DIR / info["req_file"]
    if not req_path.exists():
        return {"ok": False, "error": f"Requirements file missing: {req_path.name}"}
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", str(req_path)],
            capture_output=True,
            text=True,
            timeout=300,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip()[-400:]
            return {"ok": False, "error": f"pip install failed: {tail}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    # Auto-enable the module right after successful install
    cfg = load_config()
    mods = get_enabled_modules(cfg)
    mods[mod_id] = True
    cfg["modules"] = mods
    save_config(cfg)
    return {"ok": True, "module": mod_id, "modules": list_modules_status(cfg)}
