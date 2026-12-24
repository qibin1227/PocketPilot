from __future__ import annotations

import ctypes
import io
import os
import shutil
import subprocess
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path
from typing import Any

import psutil
import pyperclip
from PIL import Image, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:
    pass

from .config import load_config

# Protected system processes that PocketPilot will NEVER kill
PROTECTED_PROCESSES = {
    "system", "idle", "registry", "smss.exe", "csrss.exe", "wininit.exe",
    "services.exe", "lsass.exe", "svchost.exe", "winlogon.exe", "dwm.exe",
    "explorer.exe", "taskmgr.exe", "msmpeng.exe", "securityhealthservice.exe",
    "audiodg.exe", "fontdrvhost.exe", "memory compression", "sihost.exe",
    "ctfmon.exe", "python.exe", "pythonw.exe",
}

# Win32 Virtual Key codes for media & remote keyboard
VK_MAP = {
    "play_pause": 0xB3,
    "next": 0xB0,
    "prev": 0xB1,
    "mute": 0xAD,
    "vol_up": 0xAF,
    "vol_down": 0xAE,
    "space": 0x20,
    "enter": 0x0D,
    "backspace": 0x08,
    "esc": 0x1B,
    "tab": 0x09,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "f": 0x46,
    "m": 0x4D,
    "f11": 0x7A,
    "pageup": 0x21,
    "pagedown": 0x22,
}

user32 = ctypes.windll.user32


def _send_vk(vk_code: int) -> None:
    KEYEVENTF_KEYUP = 0x0002
    user32.keybd_event(vk_code, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)


def _send_combo(vk1: int, vk2: int) -> None:
    KEYEVENTF_KEYUP = 0x0002
    user32.keybd_event(vk1, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(vk2, 0, 0, 0)
    time.sleep(0.02)
    user32.keybd_event(vk2, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(vk1, 0, KEYEVENTF_KEYUP, 0)


# ---------- System Vitals & Processes ----------

def get_gpu_stats() -> dict[str, Any]:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            stderr=subprocess.DEVNULL,
            timeout=2.5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).decode("utf-8", errors="ignore").strip()
        if out:
            parts = [p.strip() for p in out.splitlines()[0].split(",")]
            if len(parts) >= 5:
                return {
                    "available": True,
                    "name": parts[0],
                    "load_pct": int(float(parts[1])),
                    "temp_c": int(float(parts[2])),
                    "vram_used_mb": int(float(parts[3])),
                    "vram_total_mb": int(float(parts[4])),
                }
    except Exception:
        pass
    return {"available": False}


def get_system_vitals() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage("C:\\")
    bat = psutil.sensors_battery()
    cpu_pct = psutil.cpu_percent(interval=0.15)
    gpu = get_gpu_stats()
    vol_info = get_volume()
    bright = get_brightness()
    uptime_s = int(time.time() - psutil.boot_time())
    return {
        "cpu_pct": round(cpu_pct, 1),
        "ram_used_gb": round(vm.used / (1024**3), 2),
        "ram_total_gb": round(vm.total / (1024**3), 2),
        "ram_pct": round(vm.percent, 1),
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "disk_total_gb": round(disk.total / (1024**3), 2),
        "disk_pct": round(disk.percent, 1),
        "battery_pct": int(bat.percent) if bat else None,
        "battery_plugged": bool(bat.power_plugged) if bat else True,
        "gpu": gpu,
        "volume": vol_info,
        "brightness": bright,
        "uptime_hours": round(uptime_s / 3600, 1),
    }


def get_top_processes(limit: int = 12) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            name = proc.info["name"] or "unknown"
            mem = proc.info["memory_info"]
            ram_mb = (mem.rss / (1024 * 1024)) if mem else 0.0
            key = name.lower()
            if key not in grouped:
                grouped[key] = {
                    "name": name,
                    "ram_mb": 0.0,
                    "count": 0,
                    "protected": key in PROTECTED_PROCESSES,
                }
            grouped[key]["ram_mb"] += ram_mb
            grouped[key]["count"] += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    items = sorted(grouped.values(), key=lambda x: x["ram_mb"], reverse=True)[:limit]
    for it in items:
        it["ram_mb"] = round(it["ram_mb"], 1)
    return items


def kill_process_by_name(process_name: str) -> dict[str, Any]:
    target = process_name.strip().lower()
    if not target:
        return {"ok": False, "error": "Process name is empty."}
    if not target.endswith(".exe"):
        target_exe = target + ".exe"
    else:
        target_exe = target
    if target in PROTECTED_PROCESSES or target_exe in PROTECTED_PROCESSES:
        return {"ok": False, "error": f"Blocked: '{process_name}' is a protected Windows system process."}
    killed = 0
    freed_mb = 0.0
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            pname = (proc.info["name"] or "").lower()
            if pname == target or pname == target_exe:
                mem = proc.info["memory_info"]
                if mem:
                    freed_mb += mem.rss / (1024 * 1024)
                proc.terminate()
                killed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    if killed == 0:
        return {"ok": False, "error": f"No running app named '{process_name}' found."}
    return {"ok": True, "killed_count": killed, "freed_mb": round(freed_mb, 1), "name": process_name}


# ---------- Audio & Media ----------

def _with_audio_endpoint(fn):
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    from ctypes import POINTER, cast

    comtypes.CoInitialize()
    ep = None
    try:
        devices = AudioUtilities.GetSpeakers()
        if hasattr(devices, "EndpointVolume"):
            ep = devices.EndpointVolume
        else:
            interface = devices.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
            ep = cast(interface, POINTER(IAudioEndpointVolume))
        return fn(ep)
    finally:
        ep = None
        try:
            comtypes.CoUninitialize()
        except Exception:
            pass


def get_volume() -> dict[str, Any]:
    try:
        return _with_audio_endpoint(
            lambda ep: {"level": int(round(ep.GetMasterVolumeLevelScalar() * 100)), "muted": bool(ep.GetMute())}
        )
    except Exception:
        return {"level": 50, "muted": False}


def set_volume(level: int | None = None, mute: bool | None = None) -> dict[str, Any]:
    def _apply(ep):
        if level is not None:
            clamped = max(0, min(100, int(level)))
            ep.SetMasterVolumeLevelScalar(clamped / 100.0, None)
            if clamped > 0 and mute is None:
                ep.SetMute(0, None)
        if mute is not None:
            ep.SetMute(1 if mute else 0, None)
        return {"ok": True, "level": int(round(ep.GetMasterVolumeLevelScalar() * 100)), "muted": bool(ep.GetMute())}

    try:
        return _with_audio_endpoint(_apply)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def media_action(action: str) -> dict[str, Any]:
    act = action.strip().lower()
    if act in ("play_pause", "play", "pause", "toggle"):
        _send_vk(VK_MAP["play_pause"])
        return {"ok": True, "action": "play_pause"}
    if act in ("next", "skip"):
        _send_vk(VK_MAP["next"])
        return {"ok": True, "action": "next"}
    if act in ("prev", "previous", "back"):
        _send_vk(VK_MAP["prev"])
        return {"ok": True, "action": "prev"}
    if act == "mute":
        _send_vk(VK_MAP["mute"])
        return {"ok": True, "action": "mute"}
    return {"ok": False, "error": f"Unknown media action: {action}"}


# ---------- Display & Screenshot ----------

def get_brightness() -> int | None:
    try:
        import screen_brightness_control as sbc
        vals = sbc.get_brightness()
        if isinstance(vals, list) and vals:
            return int(vals[0])
        if isinstance(vals, (int, float)):
            return int(vals)
    except Exception:
        pass
    return None


def set_brightness(level: int) -> dict[str, Any]:
    clamped = max(0, min(100, int(level)))
    try:
        import screen_brightness_control as sbc
        sbc.set_brightness(clamped)
        return {"ok": True, "brightness": clamped}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def turn_off_display() -> dict[str, Any]:
    HWND_BROADCAST = 0xFFFF
    WM_SYSCOMMAND = 0x0112
    SC_MONITORPOWER = 0xF170
    user32.SendMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, 2)
    return {"ok": True, "message": "Display turned off (move mouse or press a key to wake)."}


def capture_screenshot_bytes(max_width: int = 1280, quality: int = 72) -> bytes:
    try:
        import mss
    except ImportError as exc:
        raise RuntimeError("Remote screen module ('mss') is not installed. Enable/install 'remote' in PC Hub.") from exc
    with mss.mss() as sct:
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        raw = sct.grab(mon)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    if img.width > max_width:
        ratio = max_width / float(img.width)
        img = img.resize((max_width, int(img.height * ratio)), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


# ---------- Wireless Trackpad & Remote Keyboard ----------

def mouse_move_relative(dx: float, dy: float) -> dict[str, Any]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)
    nx = max(0, min(sw - 1, int(pt.x + dx)))
    ny = max(0, min(sh - 1, int(pt.y + dy)))
    user32.SetCursorPos(nx, ny)
    return {"ok": True, "x": nx, "y": ny}


def mouse_click(button: str = "left", double: bool = False) -> dict[str, Any]:
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    if button == "right":
        user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
    else:
        times = 2 if double else 1
        for _ in range(times):
            user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
            if double:
                time.sleep(0.05)
    return {"ok": True, "button": button, "double": double}


def mouse_scroll(delta: int) -> dict[str, Any]:
    MOUSEEVENTF_WHEEL = 0x0800
    # Positive scrolls up, negative scrolls down; 120 = 1 notch
    user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(delta) * 120, 0)
    return {"ok": True, "delta": delta}


def keyboard_type_text(text: str, press_enter: bool = False) -> dict[str, Any]:
    """Safely type any Unicode text (including Chinese/symbols) via clipboard paste or SendInput."""
    if not text:
        return {"ok": True}
    # Save previous clipboard, paste via Ctrl+V (handles Unicode cleanly), restore clipboard
    prev = ""
    try:
        prev = pyperclip.paste()
    except Exception:
        pass
    try:
        pyperclip.copy(text)
        time.sleep(0.03)
        _send_combo(0x11, 0x56)  # Ctrl+V
        if press_enter:
            time.sleep(0.04)
            _send_vk(VK_MAP["enter"])
        time.sleep(0.08)
    finally:
        try:
            pyperclip.copy(prev)
        except Exception:
            pass
    return {"ok": True, "typed_len": len(text)}


def keyboard_press_key(key: str) -> dict[str, Any]:
    k = key.strip().lower()
    if k == "alt_tab":
        _send_combo(0x12, 0x09)
        return {"ok": True, "key": k}
    if k == "win_d":
        _send_combo(0x5B, 0x44)
        return {"ok": True, "key": k}
    if k == "ctrl_w":
        _send_combo(0x11, 0x57)
        return {"ok": True, "key": k}
    if k == "alt_f4":
        _send_combo(0x12, 0x73)
        return {"ok": True, "key": k}
    if k in VK_MAP:
        _send_vk(VK_MAP[k])
        return {"ok": True, "key": k}
    return {"ok": False, "error": f"Unsupported key: {key}"}


# ---------- Power, Launchers, Clipboard, Cleaner & Scenes ----------

def power_action(action: str, delay_minutes: int = 0) -> dict[str, Any]:
    act = action.strip().lower()
    if act == "lock":
        user32.LockWorkStation()
        return {"ok": True, "message": "Laptop locked."}
    if act == "display_off":
        return turn_off_display()
    if act == "sleep":
        if delay_minutes > 0:
            # Schedule a background sleep thread cleanly handled by watcher/timer
            return {"ok": True, "scheduled_sleep_minutes": delay_minutes}
        # SetSuspendState(Hibernate=False, ForceCritical=False, DisableWakeEvent=False)
        subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command",
             "Start-Sleep -Seconds 1; Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)"],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return {"ok": True, "message": "Putting laptop to sleep..."}
    if act == "shutdown":
        secs = max(60, int(delay_minutes) * 60) if delay_minutes > 0 else 60
        subprocess.run(["shutdown", "/s", "/t", str(secs)], check=False, creationflags=subprocess.CREATE_NO_WINDOW)
        return {"ok": True, "message": f"Shutdown scheduled in {secs // 60} minute(s). Tap Cancel Shutdown anytime."}
    if act == "cancel_shutdown":
        subprocess.run(["shutdown", "/a"], check=False, creationflags=subprocess.CREATE_NO_WINDOW)
        return {"ok": True, "message": "Scheduled shutdown cancelled."}
    return {"ok": False, "error": f"Unknown power action: {action}"}


def open_app_or_url(target: str, args: str = "") -> dict[str, Any]:
    t = target.strip()
    if not t:
        return {"ok": False, "error": "Empty target."}
    # Check configured launchers by id or name first
    cfg = load_config()
    for item in cfg.get("launchers", []):
        if t.lower() in (item.get("id", "").lower(), item.get("name", "").lower()):
            t = item.get("target", t)
            args = args or item.get("args", "")
            break

    if t.lower().startswith(("http://", "https://")):
        webbrowser.open(t)
        return {"ok": True, "opened": t, "type": "url"}

    p = Path(t)
    if p.exists():
        if p.is_dir():
            os.startfile(str(p))
            return {"ok": True, "opened": str(p), "type": "folder"}
        if args:
            subprocess.Popen(f'"{p}" {args}', shell=True, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            os.startfile(str(p))
        return {"ok": True, "opened": str(p), "type": "app"}

    # Try resolving well-known Windows commands safely
    resolved = shutil.which(t)
    if resolved:
        subprocess.Popen([resolved], creationflags=subprocess.CREATE_NO_WINDOW)
        return {"ok": True, "opened": resolved, "type": "app"}
    return {"ok": False, "error": f"Could not find app or path: {target}"}


def get_clipboard() -> dict[str, Any]:
    try:
        txt = pyperclip.paste() or ""
        return {"ok": True, "text": txt[:20000]}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def get_clipboard_smart() -> dict[str, Any]:
    """Return either clipboard image (PNG bytes, e.g. from Win+Shift+S) or clipboard text."""
    try:
        from PIL import ImageGrab

        grabbed = ImageGrab.grabclipboard()
        if isinstance(grabbed, Image.Image):
            im = grabbed
            if im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGBA")
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            return {"ok": True, "kind": "image", "bytes": buf.getvalue(), "mime": "image/png"}
        if isinstance(grabbed, list) and grabbed:
            first = Path(str(grabbed[0]))
            if first.exists() and first.is_file() and first.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif"):
                with Image.open(first) as raw_im:
                    im = ImageOps.exif_transpose(raw_im)
                    if im.mode not in ("RGB", "RGBA", "L"):
                        im = im.convert("RGBA")
                    buf = io.BytesIO()
                    im.save(buf, format="PNG")
                    return {"ok": True, "kind": "image", "bytes": buf.getvalue(), "mime": "image/png"}
    except Exception:
        pass
    res = get_clipboard()
    return {"ok": res.get("ok", False), "kind": "text", "text": res.get("text", ""), "error": res.get("error")}


def set_clipboard_image(img_bytes: bytes) -> dict[str, Any]:
    """Write raw PNG/JPEG/HEIC/WEBP/TIFF/BMP image bytes directly into the Windows CF_DIB clipboard so Ctrl+V pastes the image."""
    try:
        with Image.open(io.BytesIO(img_bytes)) as raw_im:
            im = ImageOps.exif_transpose(raw_im)
            if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[-1])
                rgb = bg
            else:
                rgb = im.convert("RGB")
            bmp_buf = io.BytesIO()
            rgb.save(bmp_buf, format="BMP")
            dib_data = bmp_buf.getvalue()[14:]  # Strip 14-byte BITMAPFILEHEADER -> CF_DIB
            w, h = rgb.size
    except Exception as exc:
        return {"ok": False, "error": f"Invalid image data: {exc}"}

    CF_DIB = 8
    GMEM_MOVEABLE = 0x0002
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE

    h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dib_data))
    if not h_mem:
        return {"ok": False, "error": "GlobalAlloc failed"}
    ptr = kernel32.GlobalLock(h_mem)
    if not ptr:
        kernel32.GlobalFree(h_mem)
        return {"ok": False, "error": "GlobalLock failed"}
    ctypes.memmove(ptr, dib_data, len(dib_data))
    kernel32.GlobalUnlock(h_mem)

    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)
    if not opened:
        kernel32.GlobalFree(h_mem)
        return {"ok": False, "error": "Clipboard busy, retry."}
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_DIB, h_mem):
            kernel32.GlobalFree(h_mem)
            return {"ok": False, "error": "SetClipboardData failed"}
        return {"ok": True, "kind": "image", "width": w, "height": h}
    finally:
        user32.CloseClipboard()


def is_image_bytes(data: bytes) -> bool:
    if not data or len(data) < 12:
        return False
    return (
        data.startswith(b"\x89PNG\r\n\x1a\n")
        or data.startswith(b"\xff\xd8\xff")
        or data.startswith(b"GIF87a")
        or data.startswith(b"GIF89a")
        or data.startswith(b"BM")
        or data.startswith(b"II*\x00")
        or data.startswith(b"MM\x00*")
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
        or (data[4:8] == b"ftyp")
    )


def set_clipboard(text: str) -> dict[str, Any]:
    global _last_seen_pc_clip
    try:
        pyperclip.copy(text)
        _last_seen_pc_clip = text
        return {"ok": True, "length": len(text)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


# ---------- Desktop Toast Notifications & Smart SMS OTP Extraction ----------

import re as _re

_desktop_notifier_cb = None


def register_desktop_notifier(cb) -> None:
    """Register a tray/desktop notification callback taking (title, message)."""
    global _desktop_notifier_cb
    _desktop_notifier_cb = cb


def notify_desktop(title: str, message: str) -> bool:
    """Show a non-intrusive Windows desktop toast notification without stealing focus."""
    cb = _desktop_notifier_cb
    if cb is not None:
        def _fire():
            try:
                cb(title, message)
            except Exception:
                pass
        _threading.Thread(target=_fire, daemon=True).start()
        return True
    return False


_OTP_KEYWORD_RE = _re.compile(
    r"(?:\b(?:otp|tac|code|pin|passcode|one[-\s]?time|onetime|verify|verification|2fa|auth(?:entication)?|security|login|sign[-\s]?in)\b"
    r"|验证码|校验码|动态码|确认码|安全码|登录码|随机码|激活码|口令|认证码|短信码)",
    _re.IGNORECASE,
)

_OTP_NOISE_PATTERNS = [
    _re.compile(r"https?://[^\s<>\"']+", _re.IGNORECASE),
    _re.compile(r"#[0-9a-fA-F]{3,8}\b"),
    _re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"),
    _re.compile(r"(?:©|copyright)\s*\d{4}", _re.IGNORECASE),
    _re.compile(r"\b\d+(?:\.\d+)?\s*(?:px|pt|em|rem|ms|sec|secs|seconds|min|mins|minutes|hrs|hours|mb|kb|gb)\b", _re.IGNORECASE),
    _re.compile(r"(?:RM|MYR|USD|SGD|CNY|RMB|\$|¥|€|£)\s*\d[\d,]*(?:\.\d+)?", _re.IGNORECASE),
    _re.compile(r"\b(?:ref(?:erence)?|acct?|account|card|ending(?:\s+in)?|order|trx|txn|id|suite|zip|postal)\s*[#:：.\-]?\s*\d{3,16}\b", _re.IGNORECASE),
    _re.compile(r"(?:尾号|卡号|单号|订单号|流水号|编号|邮编)\s*[:：]?\s*\d{3,16}"),
    _re.compile(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b"),
    _re.compile(r"\b\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b"),
    _re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"),
    _re.compile(r"(?:\+?\d{1,3}[-\s]?)?\b0?\d{2,4}[-\s]\d{2,4}[-\s]\d{3,4}\b"),
    _re.compile(r"\b0\d-\d{7,8}\b"),
    _re.compile(r"\+?\b\d{10,16}\b"),
]


def _clean_email_or_sms_text(raw: str) -> str:
    """Strip HTML tags, style/script blocks, and decode HTML entities cleanly for Email OTPs."""
    import html as _html

    s = (raw or "").strip()
    if not s:
        return ""
    if "<" in s and ">" in s:
        s = _re.sub(r"<(style|script)\b[^>]*>.*?</\1>", " ", s, flags=_re.IGNORECASE | _re.DOTALL)
        s = _re.sub(r"<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", s, flags=_re.IGNORECASE)
        s = _re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s)
    return s.strip()


def _extract_otp_sender(text: str) -> str:
    m = _re.search(r"【([^】]{1,24})】", text)
    if m:
        return m.group(1).strip()
    m = _re.match(r"^\s*\[([^\]]{2,24})\]", text)
    if m:
        return m.group(1).strip()
    m = _re.match(r"^\s*(?:RM0(?:\.00)?\s+)?([A-Za-z][A-Za-z0-9 '&.\-]{1,24})\s*[:：]", text)
    if m:
        cand = m.group(1).strip()
        if cand.lower() not in ("your", "use", "enter", "code", "otp", "tac", "verification", "security", "alert", "subject", "re", "fwd"):
            return cand
    for brand in (
        "Maybank", "CIMB", "Public Bank", "RHB", "Hong Leong", "AmBank", "Bank Islam",
        "Touch 'n Go", "TnG", "Grab", "Shopee", "Lazada", "Google", "Apple", "Microsoft",
        "GitHub", "NVIDIA", "OpenAI", "Discord", "Telegram", "WhatsApp", "WeChat", "Alipay", "Taobao", "TikTok", "Steam",
    ):
        if brand.lower() in text.lower():
            return brand
    return ""


def extract_otp_code(text: str, sender_hint: str = "", subject: str = "") -> tuple[str | None, str]:
    """Extract a 4-8 digit OTP/TAC verification code from an SMS or Email (plain text or HTML).
    Returns (code, sender_label) or (None, '') if the message is not an OTP message."""
    subj_clean = _clean_email_or_sms_text(subject)
    body_clean = _clean_email_or_sms_text(text)

    # Try subject first if subject itself carries an explicit OTP (zero body noise!)
    if subj_clean:
        code_s, sender_s = _extract_otp_from_single_text(subj_clean, sender_hint=sender_hint)
        if code_s:
            return code_s, sender_s or _extract_otp_sender(body_clean)

    combined = f"{subj_clean}\n{body_clean}".strip() if subj_clean else body_clean
    return _extract_otp_from_single_text(combined, sender_hint=sender_hint)


def _extract_otp_from_single_text(raw: str, sender_hint: str = "") -> tuple[str | None, str]:
    raw = (raw or "").strip()
    if not raw:
        return None, ""

    sender = (sender_hint or "").strip() or _extract_otp_sender(raw)

    # 1. Bare 4-8 digit code sent directly (e.g. "482910" or "482-910" or "482 910")
    bare = _re.fullmatch(r"(?:[A-Za-z]-)?(\d{4,8}|\d{3}[-\s]\d{3})", raw)
    if bare:
        return _re.sub(r"[-\s]", "", bare.group(1)), sender

    # 2. Require at least one OTP/verification keyword so random marketing SMS never clobbers clipboard
    if not _OTP_KEYWORD_RE.search(raw):
        return None, ""

    cleaned = raw
    for pat in _OTP_NOISE_PATTERNS:
        cleaned = pat.sub(" ", cleaned)

    # 3a. Keyword strictly followed by connectors (is/:/为/是/spaces) + code (highest precision)
    strict_kw_before = _re.search(
        r"(?:otp|tac|(?:verification|security|login|sign[-\s]?in|auth(?:entication)?|one[-\s]?time)\s*(?:code|password|pin)|passcode|code|pin"
        r"|动态验证码|验证码|校验码|动态码|确认码|安全码|登录码|随机码|激活码|认证码|口令)"
        r"(?:[\s:：=\-（(\[]|(?:is|are|for|as|of|为|是|的)\b){0,8}(?:[A-Za-z]-)?(\d{4,8}|\d{3}[-\s]\d{3})(?!\d)",
        cleaned,
        _re.IGNORECASE,
    )
    if strict_kw_before:
        return _re.sub(r"[-\s]", "", strict_kw_before.group(1)), sender

    # 3b. Code directly BEFORE keyword ("G-394812 is your Google verification code" / "639201 is your OTP")
    kw_after = _re.search(
        r"(?<!\d)(?:[A-Za-z]-)?(\d{4,8}|\d{3}[-\s]\d{3})(?:[^0-9]{0,25}?)"
        r"(?:is\s+your|as\s+your|for\s+your|为您的|是您的)?"
        r"(?:[^0-9]{0,25}?)"
        r"(?:otp|tac|code|pin|passcode|one[-\s]?time|verification|验证码|校验码|动态码|安全码)",
        cleaned,
        _re.IGNORECASE,
    )
    if kw_after:
        return _re.sub(r"[-\s]", "", kw_after.group(1)), sender

    # 4. Predicate connector ("... is 904128" / "...: 928374") when OTP keyword already confirmed in SMS
    pred_match = _re.search(
        r"(?:\bis\b|\bare\b|[:：]|为|是)\s*(?:[A-Za-z]-)?(\d{4,8}|\d{3}[-\s]\d{3})(?!\d)",
        cleaned,
        _re.IGNORECASE,
    )
    if pred_match:
        return _re.sub(r"[-\s]", "", pred_match.group(1)), sender

    # 5. Prefixed codes like "G-582910"
    m = _re.search(r"\b[A-Za-z]-(\d{4,8})\b", cleaned)
    if m:
        return m.group(1), sender

    # 6. Fallback: best 4-8 digit candidate left after stripping currency/dates/phones/refs
    cands = [_re.sub(r"[-\s]", "", c) for c in _re.findall(r"(?<!\d)(\d{4,8}|\d{3}[-\s]\d{3})(?!\d)", cleaned)]
    cands = [c for c in cands if not (len(c) == 4 and 2020 <= int(c) <= 2035)]
    if not cands:
        return None, ""
    # Prefer 6-digit codes (standard TOTP/TAC/SMS OTP), then 4-digit, then others
    cands.sort(key=lambda c: (0 if len(c) == 6 else (1 if len(c) == 4 else 2)))
    return cands[0], sender


# ---------- Smart 1-Gesture Bidirectional Clipboard Sync ----------

import threading as _threading

_clip_lock = _threading.Lock()
_last_seen_pc_clip: str = ""
_last_synced_clip: str = ""
_pc_changed_at: float = 0.0
_clip_watcher_started: bool = False


def start_clipboard_watcher() -> None:
    """Tiny 1-second background watcher that timestamps when the user presses Ctrl+C on Windows."""
    global _clip_watcher_started, _last_seen_pc_clip, _pc_changed_at
    with _clip_lock:
        if _clip_watcher_started:
            return
        _clip_watcher_started = True
        try:
            _last_seen_pc_clip = (pyperclip.paste() or "")[:20000]
        except Exception:
            _last_seen_pc_clip = ""
        _pc_changed_at = 0.0

    def _poll():
        global _last_seen_pc_clip, _pc_changed_at
        while True:
            try:
                cur = (pyperclip.paste() or "")[:20000]
                with _clip_lock:
                    if cur and cur != _last_seen_pc_clip:
                        _last_seen_pc_clip = cur
                        _pc_changed_at = time.time()
            except Exception:
                pass
            time.sleep(1.0)

    t = _threading.Thread(target=_poll, daemon=True)
    t.start()


def smart_sync_clipboard(phone_text: str, recent_window_sec: float = 12.0) -> dict[str, Any]:
    """
    One-gesture bidirectional sync for iPhone Back Tap (Triple Tap):
      - If you just pressed Ctrl+C on PC -> pulls PC clipboard to iPhone.
      - If you just copied on iPhone (PC didn't change recently) -> pushes iPhone clipboard to PC Ctrl+V.
    Returns the winning text so iPhone's 'Copy to Clipboard' keeps both devices identical.
    """
    global _last_seen_pc_clip, _last_synced_clip, _pc_changed_at
    p_txt = (phone_text or "").strip()
    now = time.time()

    with _clip_lock:
        try:
            pc_txt = (pyperclip.paste() or "")[:20000]
        except Exception:
            pc_txt = _last_seen_pc_clip

        if pc_txt and pc_txt != _last_seen_pc_clip:
            _last_seen_pc_clip = pc_txt
            _pc_changed_at = now

        # Case 1: iPhone clipboard empty -> pull from PC
        if not p_txt:
            _last_synced_clip = pc_txt
            return {"ok": True, "direction": "pc_to_phone", "text": pc_txt}

        # Case 2: Already identical
        if pc_txt == p_txt:
            _last_synced_clip = pc_txt
            return {"ok": True, "direction": "already_synced", "text": pc_txt}

        # Case 3: PC unchanged since last sync, iPhone changed -> iPhone to PC
        if pc_txt == _last_synced_clip and p_txt != _last_synced_clip:
            try:
                pyperclip.copy(p_txt)
            except Exception:
                pass
            _last_seen_pc_clip = p_txt
            _last_synced_clip = p_txt
            _pc_changed_at = 0.0
            return {"ok": True, "direction": "phone_to_pc", "text": p_txt}

        # Case 4: iPhone unchanged since last sync, PC changed -> PC to iPhone
        if p_txt == _last_synced_clip and pc_txt != _last_synced_clip:
            _last_synced_clip = pc_txt
            return {"ok": True, "direction": "pc_to_phone", "text": pc_txt}

        # Case 5: Both differ from last sync -> if PC copied within last 30s, PC wins; else iPhone wins!
        if pc_txt and (now - _pc_changed_at) <= recent_window_sec:
            _last_synced_clip = pc_txt
            return {"ok": True, "direction": "pc_to_phone", "text": pc_txt}

        try:
            pyperclip.copy(p_txt)
        except Exception:
            pass
        _last_seen_pc_clip = p_txt
        _last_synced_clip = p_txt
        _pc_changed_at = 0.0
        return {"ok": True, "direction": "phone_to_pc", "text": p_txt}


def preview_temp_clean() -> dict[str, Any]:
    targets = [
        ("User Temp", Path(os.environ.get("TEMP", ""))),
        ("CrashDumps", Path(os.environ.get("LOCALAPPDATA", "")) / "CrashDumps"),
    ]
    total_bytes = 0
    total_files = 0
    details = []
    for label, p in targets:
        if not p.exists():
            continue
        sz = 0
        cnt = 0
        for f in p.rglob("*"):
            if f.is_file():
                try:
                    sz += f.stat().st_size
                    cnt += 1
                except OSError:
                    pass
        total_bytes += sz
        total_files += cnt
        details.append({"label": label, "files": cnt, "mb": round(sz / (1024 * 1024), 1)})
    return {"ok": True, "total_mb": round(total_bytes / (1024 * 1024), 1), "total_files": total_files, "details": details}


def run_temp_clean() -> dict[str, Any]:
    targets = [
        Path(os.environ.get("TEMP", "")),
        Path(os.environ.get("LOCALAPPDATA", "")) / "CrashDumps",
    ]
    freed = 0
    deleted = 0
    skipped = 0
    for root in targets:
        if not root.exists():
            continue
        for item in list(root.iterdir()):
            try:
                if item.is_file():
                    sz = item.stat().st_size
                    item.unlink()
                    freed += sz
                    deleted += 1
                elif item.is_dir():
                    sz = sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
                    shutil.rmtree(item)
                    freed += sz
                    deleted += 1
            except Exception:
                skipped += 1
    return {
        "ok": True,
        "freed_mb": round(freed / (1024 * 1024), 1),
        "deleted_items": deleted,
        "skipped_in_use": skipped,
    }


def run_scene(scene_name: str) -> dict[str, Any]:
    """Execute a 1-tap multi-action lifestyle Scene."""
    s = scene_name.strip().lower()
    steps: list[str] = []

    if s in ("bed", "bed_movie", "movie"):
        set_brightness(30)
        steps.append("Brightness set to 30%")
        set_volume(10, mute=False)
        steps.append("Volume set to 10%")
        return {
            "ok": True,
            "scene": "Bed / Movie Mode",
            "steps": steps,
            "tip": "Tap Sleep Timer (30m/45m) in Power if you want auto-sleep!",
        }

    if s in ("gaming", "gaming_boost", "game"):
        # Close common heavy non-essential background bloat safely
        bloat = ["Grammarly.Desktop.exe", "Superhuman.WebUI.exe", "wps.exe", "promecefpluginhost.exe", "FilmoraTray.exe", "GameAssist.exe"]
        closed = []
        freed = 0.0
        for b in bloat:
            res = kill_process_by_name(b)
            if res.get("ok"):
                closed.append(b.replace(".exe", ""))
                freed += res.get("freed_mb", 0.0)
        # Switch power plan to Balanced/Recommended if available
        subprocess.run(
            ["powercfg", "/setactive", "381b4222-f694-41f0-9685-ff5bb260df2e"],
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        steps.append("Power plan ensured: Balanced / Recommended")
        if closed:
            steps.append(f"Closed background bloat ({', '.join(closed)}), freed ~{round(freed)} MB RAM")
        else:
            steps.append("No heavy background bloat running (already clean!)")
        gpu = get_gpu_stats()
        if gpu.get("available"):
            gpu_name = gpu.get("name", "GPU")
            steps.append(f"{gpu_name}: {gpu['temp_c']}°C, {gpu['vram_used_mb']}/{gpu['vram_total_mb']} MB VRAM")
        return {"ok": True, "scene": "Gaming Boost Mode", "steps": steps}

    if s in ("study", "study_mode", "focus"):
        set_volume(20, mute=False)
        steps.append("Volume lowered to 20% for focus")
        set_brightness(70)
        steps.append("Brightness set to comfortable 70%")
        docs_dir = None
        try:
            for p in sorted(Path.home().iterdir()):
                if p.is_dir() and p.name.lower().startswith("onedrive"):
                    docs_dir = p
                    break
        except OSError:
            pass
        if not docs_dir:
            cand = Path.home() / "Documents"
            if cand.exists():
                docs_dir = cand
        if docs_dir and docs_dir.exists():
            os.startfile(str(docs_dir))
            steps.append(f"Opened your study folder ({docs_dir.name})")
        return {"ok": True, "scene": "Study Focus Mode", "steps": steps}

    if s in ("away", "away_lock", "privacy"):
        set_volume(mute=True)
        steps.append("Speakers muted")
        user32.LockWorkStation()
        steps.append("Laptop locked immediately")
        return {"ok": True, "scene": "Away / Privacy Lock", "steps": steps}

    if s in ("valo", "valorant", "valo_mode"):
        return toggle_valo_mode()

    return {"ok": False, "error": f"Unknown scene: {scene_name}. Use bed_movie, gaming_boost, study_mode, away_lock, or valo_mode."}


_VALO_STATE_PATH = Path(__file__).resolve().parent.parent / "data" / "valo_state.json"


def _is_valo_running() -> bool:
    targets = {"valorant-win64-shipping.exe", "valorant.exe", "riotclientux.exe", "riotclientservices.exe"}
    for proc in psutil.process_iter(["name"]):
        try:
            if (proc.info["name"] or "").lower() in targets:
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return False


def toggle_valo_mode() -> dict[str, Any]:
    """Smart 1-button toggle: ON (100% bright, 30% vol, boost, launch VALORANT) <-> OFF (quit VALORANT, restore normal)."""
    import json

    saved: dict[str, Any] = {}
    if _VALO_STATE_PATH.exists():
        try:
            saved = json.loads(_VALO_STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            saved = {}

    is_on = bool(saved.get("active")) or _is_valo_running()
    steps: list[str] = []

    if not is_on:
        # Save current normal brightness/volume before entering Valo Mode
        cur_b = get_brightness()
        cur_v = get_volume().get("level", 15)
        prev_b = cur_b if (cur_b is not None and cur_b < 90) else 65
        prev_v = cur_v if (cur_v is not None and cur_v != 30) else 15

        _VALO_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _VALO_STATE_PATH.write_text(
            json.dumps({"active": True, "prev_brightness": prev_b, "prev_volume": prev_v}),
            encoding="utf-8",
        )

        # Close common RAM bloat before launching VALORANT
        for b in ["Grammarly.Desktop.exe", "Superhuman.WebUI.exe", "wps.exe", "promecefpluginhost.exe", "FilmoraTray.exe", "GameAssist.exe"]:
            kill_process_by_name(b)
        set_brightness(100)
        steps.append("亮度已拉满至 100%")
        set_volume(30, mute=False)
        steps.append("音量已调至 30%")
        launch = open_app_or_url("valorant")
        if launch.get("ok"):
            steps.append("正在启动 VALORANT 🎯")
        else:
            steps.append(f"启动 VALORANT 提示: {launch.get('error')}")
        return {"ok": True, "state": "ON", "scene": "🎯 Valo Mode ON", "steps": steps}

    # Currently ON -> Turn OFF cleanly and restore normal settings
    closed_any = False
    for pname in [
        "VALORANT-Win64-Shipping.exe",
        "VALORANT.exe",
        "RiotClientUx.exe",
        "RiotClientUxRender.exe",
        "RiotClientServices.exe",
        "RiotClientCrashHandler.exe",
    ]:
        res = kill_process_by_name(pname)
        if res.get("ok"):
            closed_any = True

    restore_b = int(saved.get("prev_brightness", 65))
    restore_v = int(saved.get("prev_volume", 15))
    set_brightness(restore_b)
    set_volume(restore_v, mute=False)
    try:
        _VALO_STATE_PATH.write_text(json.dumps({"active": False}), encoding="utf-8")
    except Exception:
        pass

    steps.append("已退出 VALORANT & Riot Client" if closed_any else "VALORANT 已关闭")
    steps.append(f"亮度已恢复正常 ({restore_b}%)")
    steps.append(f"音量已恢复正常 ({restore_v}%)")
    return {"ok": True, "state": "OFF", "scene": "✅ Valo Mode OFF", "steps": steps}
