from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any, Awaitable, Callable

import psutil

from .pc_controls import get_gpu_stats, power_action


class WatcherManager:
    """Handles 'Notify Me When Done' PC idle watchers, reminders, and sleep timers."""

    def __init__(self) -> None:
        self.notifications: list[dict[str, Any]] = []
        self.reminders: dict[str, dict[str, Any]] = {}
        self.watchers: dict[str, dict[str, Any]] = {}
        self._notify_callbacks: list[Callable[[str, str], Awaitable[None]]] = []
        self._task: asyncio.Task | None = None

    def register_callback(self, cb: Callable[[str, str], Awaitable[None]]) -> None:
        self._notify_callbacks.append(cb)

    async def push_notification(self, title: str, message: str) -> None:
        item = {
            "id": secrets.token_hex(4),
            "title": title,
            "message": message,
            "time": time.strftime("%H:%M:%S"),
            "ts": time.time(),
        }
        self.notifications.insert(0, item)
        self.notifications = self.notifications[:40]
        for cb in self._notify_callbacks:
            try:
                await cb(title, message)
            except Exception:
                pass

    def add_reminder(self, message: str, minutes: float, action: str = "notify") -> dict[str, Any]:
        rid = secrets.token_hex(4)
        due = time.time() + max(0.1, float(minutes)) * 60.0
        rec = {
            "id": rid,
            "message": message,
            "action": action,  # "notify" | "sleep"
            "due_ts": due,
            "due_str": time.strftime("%H:%M", time.localtime(due)),
            "status": "active",
        }
        self.reminders[rid] = rec
        return rec

    def cancel_reminder(self, rid: str) -> bool:
        if rid in self.reminders:
            self.reminders.pop(rid, None)
            return True
        return False

    def start_idle_watcher(
        self,
        label: str = "Background Task",
        cpu_threshold: float = 12.0,
        gpu_threshold: float = 15.0,
        calm_seconds: int = 30,
        auto_sleep: bool = False,
    ) -> dict[str, Any]:
        wid = secrets.token_hex(4)
        rec = {
            "id": wid,
            "label": label,
            "cpu_threshold": float(cpu_threshold),
            "gpu_threshold": float(gpu_threshold),
            "calm_seconds": max(15, int(calm_seconds)),
            "auto_sleep": bool(auto_sleep),
            "started_at": time.time(),
            "calm_streak": 0,
            "status": "watching",
        }
        self.watchers[wid] = rec
        return rec

    def cancel_watcher(self, wid: str) -> bool:
        if wid in self.watchers:
            self.watchers.pop(wid, None)
            return True
        return False

    def list_state(self) -> dict[str, Any]:
        now = time.time()
        rems = []
        for r in self.reminders.values():
            rc = dict(r)
            rc["remaining_sec"] = max(0, int(r["due_ts"] - now))
            rems.append(rc)
        return {
            "reminders": rems,
            "watchers": list(self.watchers.values()),
            "notifications": self.notifications[:20],
        }

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()

    async def _loop(self) -> None:
        while True:
            try:
                now = time.time()
                # 1. Check due reminders / scheduled sleep timers
                for rid, rec in list(self.reminders.items()):
                    if now >= rec["due_ts"]:
                        self.reminders.pop(rid, None)
                        if rec["action"] == "sleep":
                            await self.push_notification("😴 Sleep Timer Triggered", f"Putting laptop to sleep: {rec['message']}")
                            power_action("sleep")
                        else:
                            await self.push_notification("⏰ Reminder", rec["message"])

                # 2. Check active 'Notify Me When Done' watchers every 5 seconds
                if self.watchers:
                    cpu = psutil.cpu_percent(interval=None)
                    gpu = get_gpu_stats()
                    gpu_load = gpu.get("load_pct", 0) if gpu.get("available") else 0
                    for wid, w in list(self.watchers.items()):
                        # Wait at least 15s grace period after starting before triggering
                        if (now - w["started_at"]) < 15:
                            continue
                        if cpu <= w["cpu_threshold"] and gpu_load <= w["gpu_threshold"]:
                            w["calm_streak"] += 5
                        else:
                            w["calm_streak"] = 0
                        if w["calm_streak"] >= w["calm_seconds"]:
                            self.watchers.pop(wid, None)
                            msg = f"'{w['label']}' looks finished! (CPU {cpu:.0f}%, GPU {gpu_load}%)"
                            if w["auto_sleep"]:
                                msg += " — Putting laptop to sleep now."
                            await self.push_notification("✅ Task Finished!", msg)
                            if w["auto_sleep"]:
                                power_action("sleep")
            except asyncio.CancelledError:
                break
            except Exception:
                pass
            await asyncio.sleep(5)


watcher_manager = WatcherManager()
