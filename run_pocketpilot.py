from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
os.chdir(BASE_DIR)

LOG_FILE = BASE_DIR / "data" / "startup.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

# Fix pythonw.exe windowless mode where sys.stdout / sys.stderr are None (causes uvicorn isatty() crash!)
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(LOG_FILE, "a", encoding="utf-8")


def _log(msg: str) -> None:
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except Exception:
        pass


def _is_port_live(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/auth/check", timeout=1.2) as r:
            return r.status == 200
    except Exception:
        return False


def _make_tray_icon():
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (15, 23, 42, 255))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([4, 4, 60, 60], radius=14, fill=(14, 165, 233, 255))
    d.rounded_rectangle([14, 18, 50, 44], radius=8, fill=(15, 23, 42, 255))
    d.ellipse([21, 26, 29, 34], fill=(52, 211, 153, 255))
    d.ellipse([35, 26, 43, 34], fill=(52, 211, 153, 255))
    d.rectangle([26, 48, 38, 52], fill=(241, 245, 249, 255))
    return img


def main() -> None:
    from app.config import load_config
    import uvicorn

    cfg = load_config()
    port = int(cfg.get("port", 8765))
    no_browser = "--no-browser" in sys.argv
    no_tray = "--no-tray" in sys.argv

    # Ensure Ollama auto-unloads after idle; optionally force Vulkan for older NVIDIA drivers
    os.environ.setdefault("OLLAMA_KEEP_ALIVE", cfg.get("ollama_keep_alive", "2m"))
    if cfg.get("ollama_force_vulkan"):
        os.environ.setdefault("OLLAMA_VULKAN", "1")
        os.environ.setdefault("OLLAMA_LLM_LIBRARY", "vulkan")
        os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")

    # Single-instance check: if PocketPilot is ALREADY running, just open the PC Hub so user sees it immediately!
    if _is_port_live(port):
        _log("PocketPilot already running on port %d; opening PC Hub." % port)
        if not no_browser:
            webbrowser.open(f"http://127.0.0.1:{port}/desktop")
        return

    _log(f"Starting PocketPilot on port {port} (no_browser={no_browser}, no_tray={no_tray})")
    config = uvicorn.Config("app.server:app", host="0.0.0.0", port=port, log_level="warning", use_colors=False, log_config=None)
    server = uvicorn.Server(config)

    if no_tray:
        server.run()
        return

    srv_thread = threading.Thread(target=server.run, daemon=True)
    srv_thread.start()

    # Wait until HTTP server actually responds, then open PC Hub browser tab
    def _wait_and_open(tray_ref):
        for _ in range(30):
            if _is_port_live(port):
                _log("Server is LIVE on port %d." % port)
                if not no_browser:
                    webbrowser.open(f"http://127.0.0.1:{port}/desktop")
                try:
                    if tray_ref[0]:
                        tray_ref[0].notify("Telegram 与 iPhone 快捷开关已在线", "PocketPilot 已启动")
                except Exception:
                    pass
                return
            time.sleep(0.35)
        _log("Warning: server did not respond within 10s.")

    tray_holder: list = [None]
    threading.Thread(target=_wait_and_open, args=(tray_holder,), daemon=True).start()

    try:
        import pystray

        def on_open(icon, item):
            webbrowser.open(f"http://127.0.0.1:{port}/desktop")

        def on_open_web(icon, item):
            webbrowser.open(f"http://127.0.0.1:{port}/")

        def on_open_drop(icon, item):
            from app.config import DROP_DIR
            cur_cfg = load_config()
            d = Path(cur_cfg.get("drop_dir", str(DROP_DIR))).expanduser()
            d.mkdir(parents=True, exist_ok=True)
            os.startfile(str(d))

        def on_restart(icon, item):
            server.should_exit = True
            icon.stop()
            pyw = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
            subprocess.Popen([str(pyw), str(BASE_DIR / "run_pocketpilot.py")], cwd=str(BASE_DIR))

        def on_quit(icon, item):
            server.should_exit = True
            icon.stop()

        menu = pystray.Menu(
            pystray.MenuItem("打开二维码与控制中心面板", on_open, default=True),
            pystray.MenuItem("打开 AirDrop 文件接收目录", on_open_drop),
            pystray.MenuItem("打开手机版界面", on_open_web),
            pystray.MenuItem("重启 PocketPilot", on_restart),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出 PocketPilot", on_quit),
        )
        tray = pystray.Icon("PocketPilot", _make_tray_icon(), f"PocketPilot 运行中 (端口 {port})", menu)
        tray_holder[0] = tray
        from app.pc_controls import register_desktop_notifier
        register_desktop_notifier(lambda title, msg: tray.notify(msg, title))
        tray.run()
    except Exception:
        _log("Tray error:\n" + traceback.format_exc())
        while srv_thread.is_alive():
            time.sleep(0.5)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        err = traceback.format_exc()
        _log("FATAL STARTUP ERROR:\n" + err)
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                f"PocketPilot 启动失败，请查看 data\\startup.log：\n\n{err[:600]}",
                "PocketPilot 启动错误",
                0x10,
            )
        except Exception:
            pass
