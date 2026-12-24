from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

try:
    import httpx
except ImportError:
    httpx = None  # type: ignore[assignment]

from .ai_agent import run_agent_turn
from .config import DROP_DIR, load_config, save_config
from .files_docs import images_to_pdf, recent_drop_images, search_files
from .pc_controls import (
    capture_screenshot_bytes,
    get_system_vitals,
    media_action,
    power_action,
    run_scene,
    set_volume,
)
from .safety import approval_gate
from .voice import transcribe_audio_file
from .watcher import watcher_manager


MAIN_KEYBOARD = {
    "keyboard": [
        [{"text": "🎯 Valo模式"}, {"text": "🎬 追剧模式"}, {"text": "🖥️ 看屏幕"}],
        [{"text": "📊 电脑状态"}, {"text": "⏯ 播放/暂停"}, {"text": "🔇 静音"}],
        [{"text": "🔒 一键锁屏"}, {"text": "⏱ 跑完通知我"}, {"text": "📸 照片转PDF"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
}


class TelegramBridge:
    """Zero-dependency async Telegram long-polling bridge locked strictly to the owner's User ID."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._offset: int = 0
        self.running: bool = False
        self.bot_username: str = ""
        self.last_error: str = ""
        self._file_pick_cache: dict[str, str] = {}

    def status(self) -> dict[str, Any]:
        cfg = load_config()
        return {
            "enabled": bool(cfg.get("telegram_enabled")),
            "running": self.running,
            "bot_username": self.bot_username,
            "allowed_user_id": str(cfg.get("telegram_allowed_user_id", "")),
            "last_error": self.last_error,
        }

    async def start_if_enabled(self) -> None:
        await self.stop()
        if httpx is None:
            return
        cfg = load_config()
        if not cfg.get("telegram_enabled"):
            return
        token = (cfg.get("telegram_bot_token") or "").strip()
        uid = str(cfg.get("telegram_allowed_user_id") or "").strip()
        if not token or not uid:
            self.last_error = "Bot token or Telegram User ID missing."
            return
        self.last_error = ""
        self._task = asyncio.create_task(self._poll_loop(token, uid))

    async def stop(self) -> None:
        self.running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except Exception:
                pass
        self._task = None

    async def detect_my_user_id(self, bot_token: str, timeout_sec: int = 35) -> dict[str, Any]:
        """Wait for the user to send /start to their bot, then auto-save & lock their numeric User ID."""
        if httpx is None:
            return {"ok": False, "error": "AI/Telegram module ('httpx') is not installed. Install the 'ai' module in PC Hub."}
        token = bot_token.strip()
        if not token:
            return {"ok": False, "error": "Please paste your @BotFather token first."}
        was_running = self.running
        await self.stop()
        api = f"https://api.telegram.org/bot{token}"
        async with httpx.AsyncClient(timeout=20.0) as client:
            me = await client.get(f"{api}/getMe")
            if me.status_code != 200 or not me.json().get("ok"):
                return {"ok": False, "error": "Invalid bot token. Check what @BotFather gave you."}
            username = me.json()["result"].get("username", "")
            # Drain old updates first so we catch the fresh /start
            drain = await client.get(f"{api}/getUpdates", params={"timeout": 0})
            offset = 0
            if drain.status_code == 200:
                ups = drain.json().get("result", [])
                if ups:
                    offset = ups[-1]["update_id"] + 1

            deadline = time.time() + timeout_sec
            while time.time() < deadline:
                r = await client.get(f"{api}/getUpdates", params={"offset": offset, "timeout": 8})
                if r.status_code == 200:
                    for up in r.json().get("result", []):
                        offset = up["update_id"] + 1
                        msg = up.get("message") or {}
                        sender = msg.get("from") or {}
                        uid = str(sender.get("id", ""))
                        if uid:
                            cfg = load_config()
                            cfg["telegram_bot_token"] = token
                            cfg["telegram_allowed_user_id"] = uid
                            cfg["telegram_enabled"] = True
                            save_config(cfg)
                            self.bot_username = username
                            await self._send_text(
                                client, api, uid,
                                f"✅ Paired with PocketPilot on your laptop!\nLocked exclusively to your Telegram ID (`{uid}`).\n\nTry texting:\n• \"Find my FYP report and send it to me\"\n• \"Take a screenshot\"\n• /status  /screen  /bed  /gaming  /help",
                            )
                            await self.start_if_enabled()
                            return {"ok": True, "user_id": uid, "bot_username": username}
            if was_running:
                await self.start_if_enabled()
            return {"ok": False, "error": f"Timed out waiting for /start. Open @{username} in Telegram, tap Start, and try again."}

    async def notify_owner(self, title: str, message: str) -> None:
        cfg = load_config()
        if not cfg.get("telegram_enabled"):
            return
        token = (cfg.get("telegram_bot_token") or "").strip()
        uid = str(cfg.get("telegram_allowed_user_id") or "").strip()
        if not token or not uid:
            return
        api = f"https://api.telegram.org/bot{token}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            await self._send_text(client, api, uid, f"🔔 *{title}*\n{message}")

    async def _send_text(
        self, client: httpx.AsyncClient, api: str, chat_id: str, text: str, reply_markup: dict | None = None
    ) -> None:
        # Split very long messages cleanly
        chunks = [text[i:i + 3900] for i in range(0, max(1, len(text)), 3900)]
        for idx, chunk in enumerate(chunks):
            payload: dict[str, Any] = {"chat_id": chat_id, "text": chunk}
            if reply_markup and idx == len(chunks) - 1:
                payload["reply_markup"] = reply_markup
            try:
                await client.post(f"{api}/sendMessage", json=payload)
            except Exception:
                pass

    async def _send_photo(self, client: httpx.AsyncClient, api: str, chat_id: str, img_bytes: bytes, caption: str = "") -> None:
        try:
            await client.post(
                f"{api}/sendPhoto",
                data={"chat_id": chat_id, "caption": caption[:1000]},
                files={"photo": ("screen.jpg", img_bytes, "image/jpeg")},
                timeout=30.0,
            )
        except Exception:
            pass

    async def _send_file(self, client: httpx.AsyncClient, api: str, chat_id: str, file_path: Path, caption: str = "") -> None:
        if not file_path.exists():
            return
        size_mb = file_path.stat().st_size / (1024 * 1024)
        if size_mb > 49.0:
            await self._send_text(
                client, api, chat_id,
                f"⚠️ '{file_path.name}' is {size_mb:.1f} MB (Telegram bots cap uploads at 50 MB). Download it directly from the PocketPilot Mobile Web App on Wi-Fi!",
            )
            return
        try:
            with open(file_path, "rb") as f:
                await client.post(
                    f"{api}/sendDocument",
                    data={"chat_id": chat_id, "caption": caption[:1000]},
                    files={"document": (file_path.name, f)},
                    timeout=90.0,
                )
        except Exception as exc:
            await self._send_text(client, api, chat_id, f"⚠️ Could not upload '{file_path.name}': {exc}")

    async def _download_incoming_file(self, client: httpx.AsyncClient, token: str, file_id: str, filename: str) -> Path:
        api = f"https://api.telegram.org/bot{token}"
        r = await client.get(f"{api}/getFile", params={"file_id": file_id})
        r.raise_for_status()
        tg_path = r.json()["result"]["file_path"]
        file_url = f"https://api.telegram.org/file/bot{token}/{tg_path}"
        dl = await client.get(file_url, timeout=60.0)
        dl.raise_for_status()
        cfg = load_config()
        drop = Path(cfg.get("drop_dir", str(DROP_DIR)))
        drop.mkdir(parents=True, exist_ok=True)
        out = drop / filename
        out.write_bytes(dl.content)
        return out

    async def _poll_loop(self, token: str, allowed_uid: str) -> None:
        api = f"https://api.telegram.org/bot{token}"
        async with httpx.AsyncClient(timeout=40.0) as client:
            try:
                me = await client.get(f"{api}/getMe")
                if me.status_code == 200 and me.json().get("ok"):
                    self.bot_username = me.json()["result"].get("username", "")
                    # Register native Telegram command menu in Chinese & push persistent button panel!
                    await client.post(f"{api}/setMyCommands", json={"commands": [
                        {"command": "menu", "description": "打开底部一键快捷大按钮"},
                        {"command": "valo", "description": "Valo Mode 开关（开/关瓦罗兰特）"},
                        {"command": "screen", "description": "截取电脑当前实时屏幕"},
                        {"command": "status", "description": "查 CPU / 内存 / 显卡温度 / 电量"},
                        {"command": "find", "description": "搜电脑文件并点一下发送"},
                        {"command": "bed", "description": "追剧模式（调暗+调轻音量）"},
                        {"command": "gaming", "description": "游戏加速（清后台+高性能）"},
                        {"command": "lock", "description": "立刻静音并锁屏"},
                        {"command": "makepdf", "description": "把刚发的照片合并成1份PDF"},
                    ]})
                    await self._send_text(
                        client, api, allowed_uid,
                        "🤖 PocketPilot 已上线！底部已为你打开一键大按钮，也支持直接按住 🎤 语音用中文/英文指挥电脑（无需打 / 命令）！",
                        reply_markup=MAIN_KEYBOARD,
                    )
                else:
                    self.last_error = "Invalid Telegram bot token."
                    return
            except Exception as exc:
                self.last_error = str(exc)
                return

            self.running = True
            while self.running:
                try:
                    r = await client.get(
                        f"{api}/getUpdates",
                        params={"offset": self._offset, "timeout": 25},
                        timeout=35.0,
                    )
                    if r.status_code != 200:
                        await asyncio.sleep(3)
                        continue
                    for up in r.json().get("result", []):
                        self._offset = up["update_id"] + 1
                        await self._handle_update(client, api, token, allowed_uid, up)
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    self.last_error = str(exc)
                    await asyncio.sleep(4)
            self.running = False

    async def _handle_update(
        self, client: httpx.AsyncClient, api: str, token: str, allowed_uid: str, up: dict[str, Any]
    ) -> None:
        # 1. Handle inline button taps (Approve/Deny or Send File pick)
        if "callback_query" in up:
            cq = up["callback_query"]
            sender_id = str(cq.get("from", {}).get("id", ""))
            if sender_id != allowed_uid:
                return
            data = cq.get("data", "")
            cq_id = cq.get("id", "")
            await client.post(f"{api}/answerCallbackQuery", json={"callback_query_id": cq_id})

            if data.startswith("approve:"):
                aid = data.split(":", 1)[1]
                res = approval_gate.approve(aid)
                txt = f"✅ Approved & executed: {res.get('result', res)}" if res.get("ok") else f"⚠️ {res.get('error')}"
                await self._send_text(client, api, allowed_uid, txt)
            elif data.startswith("deny:"):
                aid = data.split(":", 1)[1]
                approval_gate.deny(aid)
                await self._send_text(client, api, allowed_uid, "❌ Action cancelled.")
            elif data.startswith("getfile:"):
                fid = data.split(":", 1)[1]
                fpath = self._file_pick_cache.get(fid)
                if fpath:
                    await self._send_file(client, api, allowed_uid, Path(fpath), caption=f"📎 {Path(fpath).name}")
                else:
                    await self._send_text(client, api, allowed_uid, "File link expired — run /find again.")
            return

        # 2. Handle regular messages
        msg = up.get("message")
        if not msg:
            return
        sender_id = str(msg.get("from", {}).get("id", ""))
        if sender_id != allowed_uid:
            return  # Strictly ignore unauthorized Telegram users

        # Handle incoming photos/documents dropped from phone -> save directly to PC Drop folder!
        if "photo" in msg:
            largest = msg["photo"][-1]
            fname = f"phone_photo_{time.strftime('%Y%m%d_%H%M%S')}.jpg"
            saved = await self._download_incoming_file(client, token, largest["file_id"], fname)
            await self._send_text(
                client, api, allowed_uid,
                f"📸 Saved to laptop: {saved.name}\n(Inside Downloads\\PocketPilot Drop)\nTip: Send more whiteboard photos, then type /makepdf to combine them into 1 PDF!",
            )
            return

        if "document" in msg:
            doc = msg["document"]
            fname = doc.get("file_name") or f"phone_file_{int(time.time())}"
            saved = await self._download_incoming_file(client, token, doc["file_id"], fname)
            await self._send_text(client, api, allowed_uid, f"📥 Saved to laptop: {saved.name}\n(Inside Downloads\\PocketPilot Drop)")
            return

        # Handle incoming Telegram Voice Notes / Audio -> offline Whisper transcription!
        text = (msg.get("text") or "").strip()
        if not text and ("voice" in msg or "audio" in msg):
            vobj = msg.get("voice") or msg.get("audio")
            await client.post(f"{api}/sendChatAction", json={"chat_id": allowed_uid, "action": "typing"})
            tmp_dir = Path(load_config().get("drop_dir", str(DROP_DIR))).parent / ".pp_voice_tmp"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            tmp_file = tmp_dir / f"voice_{int(time.time())}.ogg"
            try:
                api_base = f"https://api.telegram.org/bot{token}"
                r = await client.get(f"{api_base}/getFile", params={"file_id": vobj["file_id"]})
                r.raise_for_status()
                tg_path = r.json()["result"]["file_path"]
                dl = await client.get(f"https://api.telegram.org/file/bot{token}/{tg_path}", timeout=45.0)
                dl.raise_for_status()
                tmp_file.write_bytes(dl.content)

                text = await asyncio.to_thread(transcribe_audio_file, tmp_file)
                if not text:
                    await self._send_text(client, api, allowed_uid, "🎙️ I couldn't hear clear speech in that voice note — try speaking a bit closer!")
                    return
                await self._send_text(client, api, allowed_uid, f"🎙️ Heard: \"{text}\"")
            except Exception as exc:
                await self._send_text(client, api, allowed_uid, f"⚠️ Voice transcription error: {exc}")
                return
            finally:
                try:
                    tmp_file.unlink(missing_ok=True)
                except Exception:
                    pass

        if not text:
            return

        # Map persistent Chinese thumb buttons to zero-latency actions
        btn_map = {
            "🎯 Valo模式": "/valo",
            "🖥️ 看屏幕": "/screen",
            "📊 电脑状态": "/status",
            "🎬 追剧模式": "/bed",
            "🎮 游戏加速": "/gaming",
            "⏯ 播放/暂停": "/play",
            "🔇 静音": "/mute",
            "🔒 一键锁屏": "/lock",
            "⏱ 跑完通知我": "/watch",
            "📸 照片转PDF": "/makepdf",
        }
        if text in btn_map:
            text = btn_map[text]

        # Instant zero-GPU slash commands
        low = text.lower()
        if low in ("/start", "/help", "/menu"):
            await self._send_text(
                client, api, allowed_uid,
                "🤖 PocketPilot 已连接你的电脑！\n\n"
                "不需要背命令——直接点底部按钮，或按住 🎤 语音说自然中文/英文就行：\n"
                "• 「把我的报告 PDF 发给我」\n"
                "• 「看看屏幕」 / 「音量调到30」 / 「暂停一下」\n"
                "• 「帮我读一下最新课件总结重点并出3道题」\n"
                "• 「打开 YouTube」 / 「游戏加速」 / 「30分钟后休眠」\n"
                "• 直接发白板照片过来，再点「📸 照片转PDF」一键合成！",
                reply_markup=MAIN_KEYBOARD,
            )
            return

        if low == "/status":
            v = get_system_vitals()
            g = v.get("gpu", {})
            gpu_line = f"🎮 GPU: {g['load_pct']}% | {g['temp_c']}°C | {g['vram_used_mb']}/{g['vram_total_mb']} MB" if g.get("available") else ""
            await self._send_text(
                client, api, allowed_uid,
                f"💻 Laptop Vitals\n"
                f"⚡ CPU: {v['cpu_pct']}% | 🧠 RAM: {v['ram_used_gb']}/{v['ram_total_gb']} GB ({v['ram_pct']}%)\n"
                f"{gpu_line}\n"
                f"🔋 Battery: {v['battery_pct']}% ({'Plugged' if v['battery_plugged'] else 'On Battery'})\n"
                f"💾 C: {v['disk_free_gb']} GB free | 🔊 Vol: {v['volume']['level']}%",
            )
            return

        if low == "/screen":
            raw = capture_screenshot_bytes(max_width=1280, quality=72)
            await self._send_photo(client, api, allowed_uid, raw, caption=f"🖥️ Laptop Screen ({time.strftime('%H:%M:%S')})")
            return

        if low.startswith("/find"):
            q = text[5:].strip()
            if not q:
                await self._send_text(client, api, allowed_uid, "Usage: /find report")
                return
            hits = search_files(q, max_results=6)
            if not hits:
                await self._send_text(client, api, allowed_uid, f"No files matched '{q}'.")
                return
            buttons = []
            for idx, h in enumerate(hits):
                key = f"{int(time.time())}_{idx}"
                self._file_pick_cache[key] = h["path"]
                label = f"📄 {h['name'][:38]} ({h['size_mb']} MB)"
                buttons.append([{"text": label, "callback_data": f"getfile:{key}"}])
            await self._send_text(
                client, api, allowed_uid,
                f"🔍 Found {len(hits)} file(s) for '{q}'. Tap one to receive it:",
                reply_markup={"inline_keyboard": buttons},
            )
            return

        if low in ("/bed", "/gaming", "/study", "/lock", "/valo"):
            mapping = {"/bed": "bed_movie", "/gaming": "gaming_boost", "/study": "study_mode", "/lock": "away_lock", "/valo": "valo_mode"}
            res = run_scene(mapping[low])
            await self._send_text(client, api, allowed_uid, f"✨ {res.get('scene')}\n• " + "\n• ".join(res.get("steps", [])))
            return

        if low.startswith("/vol"):
            parts = text.split()
            if len(parts) >= 2 and parts[1].isdigit():
                res = set_volume(int(parts[1]))
                await self._send_text(client, api, allowed_uid, f"🔊 Volume set to {res.get('level')}%")
                return
        if low == "/mute":
            media_action("mute")
            await self._send_text(client, api, allowed_uid, "🔇 Toggled mute.")
            return
        if low in ("/play", "/pause"):
            media_action("play_pause")
            await self._send_text(client, api, allowed_uid, "⏯️ Play/Pause toggled.")
            return
        if low == "/next":
            media_action("next")
            await self._send_text(client, api, allowed_uid, "⏭️ Skipped to next track.")
            return
        if low == "/makepdf":
            imgs = recent_drop_images(minutes=180)
            if not imgs:
                await self._send_text(client, api, allowed_uid, "No recent photos in PocketPilot Drop. Send me 1+ photos first!")
                return
            res = images_to_pdf(imgs)
            if res.get("ok"):
                await self._send_file(client, api, allowed_uid, Path(res["output_path"]), caption=f"📚 Combined {res['pages']} photo(s) into {res['output_name']} ({res['size_mb']} MB)")
            else:
                await self._send_text(client, api, allowed_uid, f"⚠️ {res.get('error')}")
            return
        if low.startswith("/watch"):
            lbl = text[6:].strip() or "Laptop Task"
            watcher_manager.start_idle_watcher(label=lbl)
            await self._send_text(client, api, allowed_uid, f"⏱️ Watching '{lbl}' — I'll message you here when CPU & GPU go idle!")
            return

        # Natural Language AI Agent Turn!
        await client.post(f"{api}/sendChatAction", json={"chat_id": allowed_uid, "action": "typing"})
        res = await run_agent_turn(text, source="telegram")
        att = res.get("attachments", {})
        await self._send_text(client, api, allowed_uid, res.get("reply", "Done!"))

        for sh in att.get("screenshots", []):
            p = Path(sh["path"])
            if p.exists():
                await self._send_photo(client, api, allowed_uid, p.read_bytes(), caption="🖥️ Live Screenshot")

        for fi in att.get("files", []):
            await self._send_file(client, api, allowed_uid, Path(fi["path"]), caption=f"📎 {fi['name']} ({fi['size_mb']} MB)")

        for ap in att.get("approvals", []):
            kb = {
                "inline_keyboard": [[
                    {"text": "✅ Approve", "callback_data": f"approve:{ap['id']}"},
                    {"text": "❌ Cancel", "callback_data": f"deny:{ap['id']}"},
                ]]
            }
            await self._send_text(
                client, api, allowed_uid,
                f"🛡️ Safety Confirmation Required\n{ap['title']}\n{ap['description']}",
                reply_markup=kb,
            )


telegram_bridge = TelegramBridge()
watcher_manager.register_callback(telegram_bridge.notify_owner)
