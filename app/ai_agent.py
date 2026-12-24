from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

try:
    import httpx
except ImportError:
    httpx = None  # type: ignore[assignment]

from .config import DB_PATH, load_config
from .files_docs import (
    compress_pdf,
    images_to_pdf,
    merge_pdfs,
    read_document_text,
    recent_drop_images,
    resolve_file_query,
    search_files,
)
from .pc_controls import (
    capture_screenshot_bytes,
    get_clipboard,
    get_system_vitals,
    get_top_processes,
    kill_process_by_name,
    media_action,
    open_app_or_url,
    power_action,
    preview_temp_clean,
    run_scene,
    run_temp_clean,
    set_brightness,
    set_clipboard,
    set_volume,
)
from .safety import approval_gate
from .watcher import watcher_manager

# Register risky action executors with the Safety Approval Gate
approval_gate.register_executor("kill_app", lambda a: kill_process_by_name(a.get("app_name", "")))
approval_gate.register_executor(
    "power_action",
    lambda a: (
        watcher_manager.add_reminder(f"Scheduled sleep ({a.get('delay_minutes')}m)", a.get("delay_minutes", 0), action="sleep")
        if a.get("action") == "sleep" and int(a.get("delay_minutes", 0)) > 0
        else power_action(a.get("action", ""), int(a.get("delay_minutes", 0)))
    ),
)
approval_gate.register_executor("clean_temp_files", lambda a: run_temp_clean())


# ---------- SQLite History & Audit DB ----------

def init_db() -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                meta_json TEXT DEFAULT '{}',
                source TEXT DEFAULT 'web',
                created_at REAL NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def save_message(role: str, content: str, meta: dict[str, Any] | None = None, source: str = "web") -> int:
    init_db()
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.execute(
            "INSERT INTO messages (role, content, meta_json, source, created_at) VALUES (?, ?, ?, ?, ?)",
            (role, content, json.dumps(meta or {}, ensure_ascii=False), source, time.time()),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def get_chat_history(limit: int = 40) -> list[dict[str, Any]]:
    init_db()
    conn = sqlite3.connect(DB_PATH)
    try:
        rows = conn.execute(
            "SELECT id, role, content, meta_json, source, created_at FROM messages ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    finally:
        conn.close()
    rows.reverse()
    out = []
    for r in rows:
        try:
            meta = json.loads(r[3] or "{}")
        except Exception:
            meta = {}
        out.append({
            "id": r[0],
            "role": r[1],
            "content": r[2],
            "meta": meta,
            "source": r[4],
            "created_at": r[5],
        })
    return out


def clear_chat_history() -> None:
    init_db()
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute("DELETE FROM messages")
        conn.commit()
    finally:
        conn.close()


# ---------- Tool Definitions (OpenAI / Ollama / Gemini compatible) ----------

TOOL_SPECS = [
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Search for files on the user's laptop across OneDrive, Downloads, Desktop, Documents, and Pictures.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filename or keywords, e.g. 'project report', 'lecture notes', 'slides'"},
                    "ext_filter": {"type": "string", "description": "Optional extension like 'pdf', 'docx', 'pptx'"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_file_to_phone",
            "description": "Find a file on the laptop and send it straight to the user's phone or Telegram chat. Accepts either a full path or search keywords.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query_or_path": {"type": "string", "description": "File path or keywords to find and send"},
                },
                "required": ["query_or_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_document",
            "description": "Read text from a local PDF, Word (.docx), PowerPoint (.pptx), or text/code file on the laptop so you can summarize it, explain it, or generate quiz questions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query_or_path": {"type": "string", "description": "File path or keywords like 'fuzzy logic intro' or 'FYP report'"},
                },
                "required": ["query_or_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "take_screenshot",
            "description": "Capture a live screenshot of the laptop screen and show it to the user on their phone/Telegram.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_status",
            "description": "Check laptop CPU %, RAM usage, RTX GPU temp & load, battery %, C: free space, volume, brightness, and top RAM apps.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_volume",
            "description": "Set laptop speaker volume (0-100) or mute/unmute.",
            "parameters": {
                "type": "object",
                "properties": {
                    "level": {"type": "integer", "description": "Volume percentage 0 to 100"},
                    "mute": {"type": "boolean", "description": "True to mute, False to unmute"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "media_control",
            "description": "Control playing video/music on the laptop: play_pause, next, prev, or mute.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["play_pause", "next", "prev", "mute"]},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_brightness",
            "description": "Set laptop screen brightness from 0 to 100.",
            "parameters": {
                "type": "object",
                "properties": {
                    "level": {"type": "integer", "description": "Brightness 0 to 100"},
                },
                "required": ["level"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_app_or_url",
            "description": "Open an app (chrome, vscode, capcut, valorant, minecraft, explorer, spotify, youtube) or any https:// website URL on the laptop.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "App name or https:// URL"},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_scene",
            "description": "Run a 1-tap multi-action lifestyle Scene: bed_movie (dim screen + chill volume), gaming_boost (close bloat + performance), study_mode (focus settings + uni folder), or away_lock (mute + lock PC).",
            "parameters": {
                "type": "object",
                "properties": {
                    "scene": {"type": "string", "enum": ["bed_movie", "gaming_boost", "study_mode", "away_lock"]},
                },
                "required": ["scene"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clipboard_tool",
            "description": "Read the laptop clipboard or copy new text onto the laptop clipboard.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["get", "set"]},
                    "text": {"type": "string", "description": "Text to copy to PC clipboard when mode is set"},
                },
                "required": ["mode"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_reminder",
            "description": "Set a reminder or timer that notifies the user's phone/Telegram after X minutes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "What to remind the user about"},
                    "minutes": {"type": "number", "description": "Minutes from now"},
                },
                "required": ["message", "minutes"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "watch_until_done",
            "description": "Watch the laptop CPU/GPU and send a phone/Telegram notification when a heavy download, render, or training script finishes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "label": {"type": "string", "description": "Name of task being watched, e.g. 'CapCut Export' or 'Model Training'"},
                    "auto_sleep": {"type": "boolean", "description": "Optional: put laptop to sleep automatically after it finishes"},
                },
                "required": ["label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "make_pdf_from_recent_photos",
            "description": "Combine recently dropped phone photos in PocketPilot Drop into 1 clean PDF and send it to the user.",
            "parameters": {
                "type": "object",
                "properties": {
                    "output_name": {"type": "string", "description": "Optional filename for the PDF"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kill_app",
            "description": "Close/kill a heavy or frozen app on the laptop (requires user phone approval first).",
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {"type": "string", "description": "Process or app name, e.g. 'chrome', 'Grammarly.Desktop', 'wps'"},
                },
                "required": ["app_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "power_action",
            "description": "Lock laptop immediately, or schedule sleep/shutdown (sleep and shutdown require user phone approval first).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["lock", "display_off", "sleep", "shutdown", "cancel_shutdown"]},
                    "delay_minutes": {"type": "integer", "description": "Optional delay in minutes for sleep or shutdown"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clean_temp_files",
            "description": "Preview and request approval to safely clean Windows temporary files and crash dumps.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

SYSTEM_PROMPT = """You are PocketPilot, the user's fast, friendly personal AI assistant running locally on their Windows PC.
You communicate with the user on their phone (Mobile App or Telegram) so keep replies concise, clear, and easy to scan on a phone screen.
Use your tools whenever the user asks to find/send files, read/summarize/quiz local PDFs or documents, check PC stats, take screenshots, control volume/media/brightness/apps/scenes/clipboard, set reminders, watch long tasks, or manage power/apps.
Rules:
1. When the user asks to send a file to their phone/Telegram, ALWAYS call `send_file_to_phone`.
2. When the user asks to summarize, explain, or make quiz questions from a local file/PDF/slides, ALWAYS call `read_document` first, then answer directly using its content.
3. Never invent file names or system numbers — always call the appropriate tool first.
4. Reply in the same language/style the user uses (English, Chinese, or mixed)."""


# ---------- Ollama Lifecycle Helper ----------

async def ensure_ollama_ready(cfg: dict[str, Any]) -> tuple[bool, str]:
    if httpx is None:
        return False, "AI module ('httpx') not installed."
    base = cfg.get("ollama_url", "http://127.0.0.1:11434").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            r = await client.get(f"{base}/api/tags")
            if r.status_code == 200:
                return True, "running"
    except Exception:
        pass

    # Try auto-starting local Ollama server hidden with OLLAMA_KEEP_ALIVE=2m
    exe = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    if exe.exists():
        env = os.environ.copy()
        env["OLLAMA_KEEP_ALIVE"] = cfg.get("ollama_keep_alive", "2m")
        env["OLLAMA_VULKAN"] = "1"
        env["OLLAMA_LLM_LIBRARY"] = "vulkan"
        env["CUDA_VISIBLE_DEVICES"] = "-1"
        subprocess.Popen([str(exe), "serve"], env=env, creationflags=subprocess.CREATE_NO_WINDOW)
        for _ in range(10):
            await asyncio.sleep(0.6)
            try:
                async with httpx.AsyncClient(timeout=2.0) as client:
                    r = await client.get(f"{base}/api/tags")
                    if r.status_code == 200:
                        return True, "started"
            except Exception:
                continue
    return False, "Ollama is not running or not installed. Switch to Gemini/Groq in Settings or start Ollama."


async def list_ollama_models(cfg: dict[str, Any]) -> list[str]:
    if httpx is None:
        return []
    base = cfg.get("ollama_url", "http://127.0.0.1:11434").rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            r = await client.get(f"{base}/api/tags")
            if r.status_code == 200:
                return [m.get("name", "") for m in r.json().get("models", []) if m.get("name")]
    except Exception:
        pass
    return []


# ---------- Tool Execution Dispatcher ----------

def execute_tool(name: str, args: dict[str, Any], source: str, attachments: dict[str, list[Any]]) -> dict[str, Any]:
    try:
        if name == "search_files":
            hits = search_files(args.get("query", ""), args.get("ext_filter", ""), max_results=10)
            return {"ok": True, "count": len(hits), "files": hits}

        if name == "send_file_to_phone":
            q = args.get("query_or_path", "")
            resolved = resolve_file_query(q)
            if not resolved:
                return {"ok": False, "error": f"No file found matching '{q}'."}
            info = {
                "name": resolved.name,
                "path": str(resolved),
                "size_mb": round(resolved.stat().st_size / (1024 * 1024), 2),
            }
            attachments["files"].append(info)
            return {"ok": True, "sent_file": info}

        if name == "read_document":
            return read_document_text(args.get("query_or_path", ""), max_chars=9000)

        if name == "take_screenshot":
            raw = capture_screenshot_bytes(max_width=1280, quality=72)
            sid = f"shot_{int(time.time())}.jpg"
            shot_dir = DB_PATH.parent / "shots"
            shot_dir.mkdir(parents=True, exist_ok=True)
            # Keep only last 15 screenshots so disk never grows
            old_shots = sorted(shot_dir.glob("*.jpg"), key=lambda p: p.stat().st_mtime)
            for old in old_shots[:-14]:
                try:
                    old.unlink()
                except Exception:
                    pass
            shot_path = shot_dir / sid
            shot_path.write_bytes(raw)
            attachments["screenshots"].append({"id": sid, "path": str(shot_path)})
            return {"ok": True, "screenshot_id": sid, "message": "Captured live screenshot."}

        if name == "get_system_status":
            return {
                "ok": True,
                "vitals": get_system_vitals(),
                "top_apps": get_top_processes(limit=6),
            }

        if name == "set_volume":
            return set_volume(args.get("level"), args.get("mute"))

        if name == "media_control":
            return media_action(args.get("action", "play_pause"))

        if name == "set_brightness":
            return set_brightness(int(args.get("level", 50)))

        if name == "open_app_or_url":
            return open_app_or_url(args.get("target", ""))

        if name == "run_scene":
            return run_scene(args.get("scene", ""))

        if name == "clipboard_tool":
            if args.get("mode") == "set":
                return set_clipboard(args.get("text", ""))
            return get_clipboard()

        if name == "set_reminder":
            rec = watcher_manager.add_reminder(args.get("message", "Reminder"), float(args.get("minutes", 10)))
            return {"ok": True, "reminder": rec}

        if name == "watch_until_done":
            rec = watcher_manager.start_idle_watcher(
                label=args.get("label", "Laptop Task"),
                auto_sleep=bool(args.get("auto_sleep", False)),
            )
            return {"ok": True, "watcher": rec}

        if name == "make_pdf_from_recent_photos":
            imgs = recent_drop_images(minutes=180)
            if not imgs:
                return {"ok": False, "error": "No recent phone photos found in PocketPilot Drop folder."}
            res = images_to_pdf(imgs, args.get("output_name", ""))
            if res.get("ok"):
                attachments["files"].append({
                    "name": res["output_name"],
                    "path": res["output_path"],
                    "size_mb": res["size_mb"],
                })
            return res

        # --- Risky Actions routed through Safety Approval Gate ---
        if name == "kill_app":
            app_name = str(args.get("app_name", "")).strip()
            act = approval_gate.request_approval(
                "kill_app",
                f"Close '{app_name}'?",
                f"Terminate running app '{app_name}' on your laptop.",
                {"app_name": app_name},
                source=source,
            )
            attachments["approvals"].append(act.to_dict())
            return {"ok": True, "requires_approval": True, "approval": act.to_dict()}

        if name == "power_action":
            p_act = str(args.get("action", "")).strip().lower()
            delay = int(args.get("delay_minutes", 0) or 0)
            if p_act in ("lock", "display_off", "cancel_shutdown"):
                return power_action(p_act, delay)
            desc = f"Put laptop to {p_act}" + (f" in {delay} minute(s)" if delay > 0 else " now")
            act = approval_gate.request_approval(
                "power_action",
                f"Confirm {p_act.title()}?",
                desc,
                {"action": p_act, "delay_minutes": delay},
                source=source,
            )
            attachments["approvals"].append(act.to_dict())
            return {"ok": True, "requires_approval": True, "approval": act.to_dict()}

        if name == "clean_temp_files":
            prev = preview_temp_clean()
            act = approval_gate.request_approval(
                "clean_temp_files",
                f"Clean ~{prev['total_mb']} MB Temp Files?",
                f"Safely delete {prev['total_files']} temporary & crash-dump files (~{prev['total_mb']} MB).",
                {},
                source=source,
            )
            attachments["approvals"].append(act.to_dict())
            return {"ok": True, "requires_approval": True, "preview": prev, "approval": act.to_dict()}

        return {"ok": False, "error": f"Unknown tool: {name}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _extract_inline_tool_call(text: str) -> list[dict[str, Any]]:
    """Fallback parser if a small local model prints a JSON tool call inside plain text."""
    known = {t["function"]["name"] for t in TOOL_SPECS}
    found: list[dict[str, Any]] = []
    for m in re.finditer(r"\{[^{}]*\"name\"\s*:\s*\"([a-zA-Z0-9_]+)\"[^{}]*\}", text, re.DOTALL):
        try:
            obj = json.loads(m.group(0))
            fname = obj.get("name")
            if fname in known:
                fargs = obj.get("arguments") or obj.get("parameters") or {}
                if isinstance(fargs, str):
                    fargs = json.loads(fargs)
                found.append({"function": {"name": fname, "arguments": fargs}})
        except Exception:
            continue
    return found


# ---------- LLM Providers ----------

def _extract_query_phrase(text: str, strip_words: list[str]) -> str:
    """Clean filler words from a natural-language file/document request to get crisp search keywords."""
    cleaned = text.strip()
    # If user quoted a filename/path, prefer the quoted phrase
    qmatch = re.search(r'["\']([^"\']+)["\']', cleaned)
    if qmatch:
        return qmatch.group(1).strip()
    low = cleaned.lower()
    for pat in strip_words:
        low = re.sub(pat, " ", low, flags=re.IGNORECASE)
    low = re.sub(r"[^\w\s\.\-\u4e00-\u9fff]+", " ", low)
    tokens = [t for t in low.split() if len(t) > 1 or t.isdigit()]
    return " ".join(tokens[:8]).strip()


def _cn_to_digits(text: str) -> str:
    """Convert common spoken Chinese numbers (e.g. 三十, 五十, 十五, 一百) to digits for voice commands."""
    s = text
    special = [
        ("一百", "100"), ("九十", "90"), ("八十", "80"), ("七十", "70"), ("六十", "60"),
        ("五十", "50"), ("四十", "40"), ("三十", "30"), ("二十", "20"),
        ("十五", "15"), ("十二", "12"), ("十", "10"),
    ]
    for k, v in special:
        s = s.replace(k, v)
    return s


def _smart_local_route(user_text: str, source: str, attachments: dict[str, list[Any]]) -> tuple[str | None, str | None]:
    """
    Deterministic + LLM-assisted router for local 3B models & Chinese/English voice commands.
    Returns (direct_reply, llm_context_injection).
    """
    t = user_text.strip()
    t_num = _cn_to_digits(t)
    low = t_num.lower()

    # 1. Live screenshot
    if re.search(r"\b(screenshot|screen\s*shot|snap\s*screen|show\s+(my\s+)?screen|see\s+(my\s+)?screen|what.?s\s+on\s+(my\s+)?(screen|laptop))\b|截屏|截图|(?:看|拍|显示|发).{0,6}屏幕|屏幕画面|电脑画面", low):
        res = execute_tool("take_screenshot", {}, source, attachments)
        if res.get("ok"):
            return "🖥️ 已经截取你电脑现在的实时屏幕！", None
        return f"⚠️ Screenshot error: {res.get('error')}", None

    # 2. Read / summarize / quiz local document or PDF -> extract REAL text & let Ollama write notes/quiz!
    if re.search(r"\b(summarize|summary|quiz|explain|read|notes|revision|key\s*points)\b|总结|出题|复习|重点|读一下|帮我读|概括", low) and re.search(
        r"\b(pdf|docx|pptx|doc|file|slide|slides|tuto|tutorial|report|intro|notes|fuzzy|fyp\d*|wid\d+|wia\d+|wix\d+)\b|\.pdf|\.docx|\.pptx|课件|报告|作业|笔记|文档",
        low,
    ):
        q = _extract_query_phrase(
            t,
            [
                r"\b(please|can|could|you|me|my|the|and|give|make|create|generate|write|from|about|of|for|in|on|a|an|to)\b",
                r"\b(read|summarize|summary|bullet|bullets|bullet-point|notes|quiz|questions|question|explain|key|points|revision|file|document|local)\b",
                r"\b\d+\s*(bullet|quiz|question|questions|notes|points)\w*\b",
                r"请|帮我|给我|读一下|总结一下|总结|概括|出题|复习|重点|笔记|一下|这个|那个|里的|电脑里|课件|文档",
            ],
        )
        res = execute_tool("read_document", {"query_or_path": q or t}, source, attachments)
        attachments["tools_used"].append({"name": "read_document", "args": {"query_or_path": q}, "ok": res.get("ok", False)})
        if not res.get("ok"):
            return f"⚠️ {res.get('error')}", None
        meta = res["meta"]
        ctx = (
            f"The user asked: {t}\n\n"
            f"I read the REAL local file '{meta['name']}' from the user's laptop. "
            f"Answer the user's request strictly using this extracted document text:\n\n"
            f"{res['text'][:4200]}"
        )
        return None, ctx

    # 3. Find & SEND a file to phone/Telegram
    if re.search(r"\b(send|sent|download|give|fetch|get|grab|pass)\b|发给我|发送|传给我|发过来|拿给我|发到手机|发我", low) and re.search(
        r"\b(file|pdf|doc|docx|ppt|pptx|zip|photo|image|slide|report|fyp\d*|assignment|tuto\d*|tutorial|notes|paper|resume|cv|letter|fuzzy)\b|文件|报告|作业|课件|资料|简历|笔记",
        low,
    ):
        q = _extract_query_phrase(
            t,
            [
                r"\b(please|can|could|you|find|search|locate|look|for|and|send|sent|give|download|fetch|get|grab|pass|it|me|my|to|phone|telegram|laptop|pc|computer|file|the|a)\b",
                r"请|帮我|把|我的|那个|找|找到|发给我|发送|传给我|发过来|发到手机|发我|文件|电脑里|并",
            ],
        )
        res = execute_tool("send_file_to_phone", {"query_or_path": q or t}, source, attachments)
        attachments["tools_used"].append({"name": "send_file_to_phone", "args": {"query_or_path": q}, "ok": res.get("ok", False)})
        if res.get("ok"):
            f = res["sent_file"]
            return f"📎 找到并发送：**{f['name']}** ({f['size_mb']} MB)!\n路径: `{f['path']}`", None
        hits = search_files(q or t, max_results=5)
        if hits:
            lines = "\n".join(f"• {h['name']} ({h['size_mb']} MB — in {h['folder']})" for h in hits)
            return f"找到这些相近文件，告诉我发哪一个：\n{lines}", None
        return f"⚠️ 没找到匹配「{q}」的文件，换个短一点的关键词试试（比如 report 或 notes）。", None

    # 4. Search files only (without send)
    if re.search(r"\b(find|search|where\s+is|locate)\b|找一下|搜一下|搜索|找文件|查找", low) and re.search(
        r"\b(file|files|pdf|doc|docx|ppt|pptx|folder|report|fyp\d*|tuto|assignment|notes|slides)\b|文件|报告|作业|课件|资料",
        low,
    ):
        q = _extract_query_phrase(
            t,
            [r"\b(please|can|you|find|search|where|is|locate|for|my|the|file|files|on|laptop|pc)\b", r"请|帮我|找一下|搜一下|搜索|找文件|查找|电脑里|我的|文件"],
        )
        res = execute_tool("search_files", {"query": q or t}, source, attachments)
        attachments["tools_used"].append({"name": "search_files", "args": {"query": q}, "ok": True})
        files = res.get("files", [])
        if not files:
            return f"🔍 没找到包含「{q}」的文件。", None
        lines = "\n".join(f"• {f['name']} ({f['size_mb']} MB · {f['folder']})" for f in files[:8])
        return f"🔍 找到 {len(files)} 个匹配「{q}」的文件：\n{lines}\n\n直接说「把某某发给我」就能下载！", None

    # 5. Live System Status (CPU, RAM, GPU, Battery, Disk)
    if re.search(r"\b(cpu|ram|memory|gpu|temp|temperature|battery|disk|storage|status|vitals|health|heavy\s*apps|eating\s*ram)\b|内存|电量|温度|电脑状态|硬件|卡不卡|剩余空间|空间还剩", low):
        res = execute_tool("get_system_status", {}, source, attachments)
        attachments["tools_used"].append({"name": "get_system_status", "args": {}, "ok": True})
        v = res["vitals"]
        g = v.get("gpu", {})
        top = res.get("top_apps", [])[:5]
        gpu_name = g.get("name", "GPU")
        gpu_txt = f"🎮 **{gpu_name}:** {g['load_pct']}% · {g['temp_c']}°C · {g['vram_used_mb']}/{g['vram_total_mb']} MB 显存" if g.get("available") else "🎮 GPU: N/A"
        bat_txt = f"🔋 **电量:** {v['battery_pct']}% ({'充电中 ⚡' if v['battery_plugged'] else '电池供电'})" if v.get("battery_pct") is not None else "🔋 接通电源"
        top_txt = "\n".join(f"  • {p['name']}: {p['ram_mb']} MB" for p in top)
        return (
            f"💻 **电脑实时状态**\n"
            f"⚡ **CPU:** {v['cpu_pct']}% | 🧠 **内存:** {v['ram_used_gb']}/{v['ram_total_gb']} GB ({v['ram_pct']}%)\n"
            f"{gpu_txt}\n"
            f"{bat_txt}\n"
            f"💾 **C 盘空闲:** {v['disk_free_gb']} GB / {v['disk_total_gb']} GB\n"
            f"🔊 **音量:** {v['volume']['level']}% {'(已静音)' if v['volume']['muted'] else ''}\n\n"
            f"**最占内存的应用:**\n{top_txt}"
        ), None

    # 6. Smart Scenes (Valo Toggle / Bed / Gaming / Study / Away)
    if re.search(r"\b(valo\s*mode|valorant\s*mode|toggle\s*valo)\b|打瓦|开瓦|退出瓦|关瓦|瓦模式|瓦罗兰特模式", low):
        res = execute_tool("run_scene", {"scene": "valo_mode"}, source, attachments)
        attachments["tools_used"].append({"name": "run_scene", "args": {"scene": "valo_mode"}, "ok": res.get("ok", False)})
        if res.get("ok"):
            return f"**{res['scene']}**\n• " + "\n• ".join(res.get("steps", [])), None
        return f"⚠️ {res.get('error')}", None

    if re.search(r"\b(bed\s*mode|movie\s*mode|gaming\s*boost|game\s*mode|study\s*mode|focus\s*mode|away\s*mode|away\s*lock)\b|追剧模式|观影模式|睡觉模式|床头模式|游戏加速|游戏模式|学习模式|专注模式|离开模式", low):
        scene = "bed_movie" if re.search(r"bed|movie|追剧|观影|睡觉|床头", low) else (
            "gaming_boost" if re.search(r"gam|游戏", low) else ("study_mode" if re.search(r"study|focus|学习|专注", low) else "away_lock")
        )
        res = execute_tool("run_scene", {"scene": scene}, source, attachments)
        attachments["tools_used"].append({"name": "run_scene", "args": {"scene": scene}, "ok": res.get("ok", False)})
        if res.get("ok"):
            return f"✨ **{res['scene']} 已开启！**\n• " + "\n• ".join(res.get("steps", [])), None
        return f"⚠️ {res.get('error')}", None

    # 7. Volume & Brightness & Media
    vol_m = re.search(r"(?:\bvol(?:ume)?\b|音量|声音)[^\d]{0,12}(\d{1,3})", low)
    if vol_m:
        lvl = int(vol_m.group(1))
        res = execute_tool("set_volume", {"level": lvl}, source, attachments)
        attachments["tools_used"].append({"name": "set_volume", "args": {"level": lvl}, "ok": res.get("ok", False)})
        return f"🔊 音量已调到 **{res.get('level')}%**。", None
    if re.search(r"(声音|音量).*(大一点|调大|加一点|升高)", low):
        cur = get_system_vitals()["volume"]["level"]
        res = execute_tool("set_volume", {"level": min(100, cur + 15)}, source, attachments)
        return f"🔊 音量已调大到 **{res.get('level')}%**。", None
    if re.search(r"(声音|音量).*(小一点|调小|低一点|轻一点)", low):
        cur = get_system_vitals()["volume"]["level"]
        res = execute_tool("set_volume", {"level": max(0, cur - 15)}, source, attachments)
        return f"🔉 音量已调小到 **{res.get('level')}%**。", None
    if re.search(r"\b(mute|unmute)\b|静音|取消静音|闭麦", low) and not re.search(r"\b(app|tab)\b", low):
        m_val = not bool(re.search(r"unmute|取消静音|开声音", low))
        res = execute_tool("set_volume", {"mute": m_val}, source, attachments)
        attachments["tools_used"].append({"name": "set_volume", "args": {"mute": m_val}, "ok": res.get("ok", False)})
        return "🔇 电脑已静音。" if m_val else "🔊 已取消静音。", None

    br_m = re.search(r"(?:\bbright(?:ness)?\b|亮度)[^\d]{0,12}(\d{1,3})", low)
    if br_m:
        lvl = int(br_m.group(1))
        res = execute_tool("set_brightness", {"level": lvl}, source, attachments)
        attachments["tools_used"].append({"name": "set_brightness", "args": {"level": lvl}, "ok": res.get("ok", False)})
        return f"☀️ 屏幕亮度已调到 **{lvl}%**。", None
    if re.search(r"亮度.*(暗一点|调暗|低一点)", low):
        res = execute_tool("set_brightness", {"level": 35}, source, attachments)
        return "☀️ 屏幕亮度已调暗到 **35%**。", None
    if re.search(r"亮度.*(亮一点|调亮|高一点)", low):
        res = execute_tool("set_brightness", {"level": 80}, source, attachments)
        return "☀️ 屏幕亮度已调亮到 **80%**。", None

    if re.search(r"\b(pause|resume|play\s*pause|next\s*track|next\s*song|previous\s*song|skip\s*song)\b|暂停|继续播放|播放暂停|下一首|切歌|上一首", low):
        act = "next" if re.search(r"next|skip|下一首|切歌", low) else ("prev" if re.search(r"prev|上一首", low) else "play_pause")
        execute_tool("media_control", {"action": act}, source, attachments)
        attachments["tools_used"].append({"name": "media_control", "args": {"action": act}, "ok": True})
        cn_lbl = {"play_pause": "播放/暂停", "next": "下一首", "prev": "上一首"}[act]
        return f"⏯️ 已执行媒体控制：**{cn_lbl}**。", None

    # 8. Open URL or known app (English + Chinese)
    url_m = re.search(r"(https?://\S+)", t)
    if url_m and re.search(r"\b(open|play|launch|go|show)\b|打开|播放|帮我开", low):
        res = execute_tool("open_app_or_url", {"target": url_m.group(1)}, source, attachments)
        attachments["tools_used"].append({"name": "open_app_or_url", "args": {"target": url_m.group(1)}, "ok": res.get("ok", False)})
        return "🌐 已在电脑上打开该链接！", None
    open_m = re.search(r"(?:open|launch|start|打开|启动|帮我开)\s*(chrome|谷歌浏览器|浏览器|vscode|vs code|capcut|剪映|valorant|瓦罗兰特|无畏契约|minecraft|我的世界|tlauncher|youtube|油管|spotify|uni folder|学习文件夹|explorer)", low)
    if open_m:
        raw_app = open_m.group(1)
        cn_app_map = {
            "谷歌浏览器": "chrome", "浏览器": "chrome", "vs code": "vscode", "剪映": "capcut",
            "瓦罗兰特": "valorant", "无畏契约": "valorant", "我的世界": "minecraft",
            "油管": "youtube", "uni folder": "explorer", "学习文件夹": "explorer",
        }
        target = cn_app_map.get(raw_app, raw_app)
        res = execute_tool("open_app_or_url", {"target": target}, source, attachments)
        attachments["tools_used"].append({"name": "open_app_or_url", "args": {"target": target}, "ok": res.get("ok", False)})
        return f"🚀 已在电脑上打开 **{raw_app}**！" if res.get("ok") else f"⚠️ {res.get('error')}", None

    # 9. Watch until done & Reminders
    if re.search(r"\b(watch|notify\s+me\s+when|tell\s+me\s+when|alert\s+me\s+when)\b|盯住|盯着|跑完叫我|好了叫我|下完叫我|完成通知", low) and re.search(
        r"\b(done|finish|finished|complete|export|render|download|train|training|task|idle)\b|跑完|好了|下完|完成|导出|下载|叫我|通知", low
    ):
        auto_slp = bool(re.search(r"sleep|休眠|睡眠", low))
        res = execute_tool("watch_until_done", {"label": t[:60], "auto_sleep": auto_slp}, source, attachments)
        attachments["tools_used"].append({"name": "watch_until_done", "args": {"auto_sleep": auto_slp}, "ok": True})
        return "⏱️ 正在帮你盯住电脑！CPU/显卡跑完后我会立刻发消息通知你" + ("并自动休眠。" if auto_slp else "。"), None

    rem_m = re.search(r"(?:remind\s+me\s+(?:in\s+)?|提醒我)(\d+(?:\.\d+)?)\s*(?:min|mins|minute|minutes|m|分钟)(?:后|之后)?\s*(?:to\s+)?(.*)", low)
    if rem_m:
        mins = float(rem_m.group(1))
        note = rem_m.group(2).strip() or "定时提醒"
        res = execute_tool("set_reminder", {"message": note, "minutes": mins}, source, attachments)
        attachments["tools_used"].append({"name": "set_reminder", "args": {"minutes": mins}, "ok": True})
        return f"⏰ 已设好 **{mins:g} 分钟** 后提醒（{res['reminder']['due_str']}）：{note}", None

    # 10. Photos -> PDF
    if re.search(r"\b(photo|photos|pictures|whiteboard)\b|照片|图片|白板", low) and "pdf" in low:
        res = execute_tool("make_pdf_from_recent_photos", {}, source, attachments)
        attachments["tools_used"].append({"name": "make_pdf_from_recent_photos", "args": {}, "ok": res.get("ok", False)})
        if res.get("ok"):
            return f"📚 已把 {res['pages']} 张照片合并成 **{res['output_name']}** ({res['size_mb']} MB)！", None
        return f"⚠️ {res.get('error')}", None

    # 11. Risky actions (Safety Approval Gate!)
    if re.search(r"\b(lock\s+(my\s+)?(pc|laptop|screen|computer))\b|锁屏|锁定电脑|锁电脑", low):
        execute_tool("power_action", {"action": "lock"}, source, attachments)
        attachments["tools_used"].append({"name": "power_action", "args": {"action": "lock"}, "ok": True})
        return "🔒 电脑已立刻锁屏！", None

    if re.search(r"关屏幕|熄屏|黑屏|turn\s+off\s+(the\s+)?(screen|display|monitor)", low):
        execute_tool("power_action", {"action": "display_off"}, source, attachments)
        return "🌑 已关闭电脑屏幕（动一下鼠标就会亮）。", None

    pwr_m = re.search(r"\b(sleep|shutdown|shut\s+down)\b|休眠|睡眠|关机", low)
    if pwr_m and re.search(r"\b(pc|laptop|computer|now|in\s+\d+|after)\b|电脑|分钟|现在|后|帮我", low):
        act = "sleep" if re.search(r"sleep|休眠|睡眠", pwr_m.group(0)) else "shutdown"
        dm = re.search(r"(\d+)\s*(?:min|mins|minute|minutes|m|分钟)", low)
        delay = int(dm.group(1)) if dm else 0
        execute_tool("power_action", {"action": act, "delay_minutes": delay}, source, attachments)
        attachments["tools_used"].append({"name": "power_action", "args": {"action": act, "delay_minutes": delay}, "ok": True})
        cn_act = "休眠" if act == "sleep" else "关机"
        return f"🛡️ 安全确认：请点击下方 **Approve** 确认" + (f" {delay} 分钟后{cn_act}。" if delay else f"立刻{cn_act}。"), None

    if re.search(r"\bclean\b.*\b(temp|junk|cache|trash)\b|清理垃圾|清缓存|清理临时文件", low):
        res = execute_tool("clean_temp_files", {}, source, attachments)
        attachments["tools_used"].append({"name": "clean_temp_files", "args": {}, "ok": True})
        prev = res.get("preview", {})
        return f"🛡️ 扫描到约 **{prev.get('total_mb', 0)} MB**（{prev.get('total_files', 0)} 个临时/崩溃文件），点击 **Approve** 安全清理！", None

    kill_m = re.search(r"(?:\b(?:close|kill|stop|end)\s+|关掉|关闭|结束)\s*([a-zA-Z0-9_\.\-]+|谷歌浏览器|浏览器|微信|剪映)", low)
    if kill_m and kill_m.group(1) not in ("my", "the", "a", "it", "this", "all", "heavy", "background"):
        raw_k = kill_m.group(1)
        k_map = {"谷歌浏览器": "chrome", "浏览器": "chrome", "微信": "WeChat", "剪映": "CapCut"}
        app_name = k_map.get(raw_k, raw_k)
        execute_tool("kill_app", {"app_name": app_name}, source, attachments)
        attachments["tools_used"].append({"name": "kill_app", "args": {"app_name": app_name}, "ok": True})
        return f"🛡️ 安全确认：点击 **Approve** 关闭电脑上的 **{app_name}**。", None

    return None, None


async def _call_ollama(messages: list[dict[str, Any]], cfg: dict[str, Any], use_tools: bool = False) -> tuple[str, list[dict[str, Any]]]:
    ok, msg = await ensure_ollama_ready(cfg)
    if not ok:
        raise RuntimeError(msg)
    base = cfg.get("ollama_url", "http://127.0.0.1:11434").rstrip("/")
    payload: dict[str, Any] = {
        "model": cfg.get("ollama_model", "qwen2.5:3b"),
        "messages": messages,
        "stream": False,
        "keep_alive": cfg.get("ollama_keep_alive", "2m"),
        "options": {"temperature": 0.3, "num_ctx": 4096, "num_batch": 128, "num_predict": 600},
    }
    if use_tools:
        payload["tools"] = TOOL_SPECS
    async with httpx.AsyncClient(timeout=120.0) as client:
        r = await client.post(f"{base}/api/chat", json=payload)
        r.raise_for_status()
        data = r.json()
    m = data.get("message", {})
    content = m.get("content", "") or ""
    tcalls = m.get("tool_calls") or []
    return content, tcalls


async def _call_groq(messages: list[dict[str, Any]], cfg: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    api_key = (cfg.get("groq_api_key") or "").strip()
    if not api_key:
        raise RuntimeError("Groq API key is not set. Add your free key in Settings or switch to Ollama.")
    payload = {
        "model": cfg.get("groq_model", "llama-3.3-70b-versatile"),
        "messages": messages,
        "tools": TOOL_SPECS,
        "tool_choice": "auto",
        "temperature": 0.3,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await client.post("https://api.groq.com/openai/v1/chat/completions", json=payload, headers=headers)
        r.raise_for_status()
        data = r.json()
    choice = data["choices"][0]["message"]
    content = choice.get("content") or ""
    tcalls = []
    for tc in choice.get("tool_calls") or []:
        fn = tc.get("function", {})
        raw_args = fn.get("arguments", "{}")
        parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        tcalls.append({"id": tc.get("id", "call_1"), "function": {"name": fn.get("name"), "arguments": parsed}})
    return content, tcalls


async def _call_gemini(messages: list[dict[str, Any]], cfg: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    api_key = (cfg.get("gemini_api_key") or "").strip()
    if not api_key:
        raise RuntimeError("Gemini API key is not set. Add your free Google AI Studio key in Settings or switch to Ollama.")
    model = cfg.get("gemini_model", "gemini-2.5-flash")
    # Convert OpenAI-style messages into Gemini contents
    contents = []
    for m in messages:
        role = m["role"]
        if role == "system":
            continue
        g_role = "model" if role == "assistant" else "user"
        txt = m.get("content") or ""
        if role == "tool":
            txt = f"[Tool Result: {m.get('name', 'tool')}]\n{txt}"
        if txt:
            contents.append({"role": g_role, "parts": [{"text": txt}]})

    decls = []
    for ts in TOOL_SPECS:
        fn = ts["function"]
        decls.append({
            "name": fn["name"],
            "description": fn["description"],
            "parameters": fn["parameters"],
        })

    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": contents,
        "tools": [{"function_declarations": decls}],
        "generationConfig": {"temperature": 0.3},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await client.post(url, json=payload)
        r.raise_for_status()
        data = r.json()

    cand = data.get("candidates", [{}])[0]
    parts = cand.get("content", {}).get("parts", [])
    text_out = []
    tcalls = []
    for part in parts:
        if "text" in part:
            text_out.append(part["text"])
        if "functionCall" in part:
            fc = part["functionCall"]
            tcalls.append({"function": {"name": fc.get("name"), "arguments": fc.get("args", {})}})
    return "\n".join(text_out).strip(), tcalls


async def run_agent_turn(user_text: str, source: str = "web") -> dict[str, Any]:
    """Run a full multi-step AI tool-calling turn and return reply + attachments."""
    cfg = load_config()
    save_message("user", user_text, source=source)

    # Build recent context window (last 10 turns)
    recent = get_chat_history(limit=12)
    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for item in recent[:-1]:
        messages.append({"role": item["role"], "content": item["content"][:1800]})
    messages.append({"role": "user", "content": user_text})

    attachments: dict[str, list[Any]] = {"files": [], "screenshots": [], "approvals": [], "tools_used": []}
    provider = cfg.get("ai_provider", "ollama")

    # Fast, 100%-reliable local PC router (avoids small-model tool hallucinations & handles PDF grounding!)
    direct_reply, llm_ctx = _smart_local_route(user_text, source, attachments)
    if direct_reply is not None:
        msg_id = save_message("assistant", direct_reply, meta=attachments, source=source)
        return {
            "ok": True,
            "id": msg_id,
            "reply": direct_reply,
            "provider": provider,
            "attachments": attachments,
        }

    if llm_ctx is not None:
        messages[-1] = {"role": "user", "content": llm_ctx}

    final_reply = ""
    try:
        for _step in range(4):
            if provider == "gemini":
                content, tcalls = await _call_gemini(messages, cfg)
            elif provider == "groq":
                content, tcalls = await _call_groq(messages, cfg)
            else:
                content, tcalls = await _call_ollama(messages, cfg, use_tools=False)

            if not tcalls:
                final_reply = content.strip() or "Done!"
                break

            # Append assistant tool call notice & execute tools
            messages.append({"role": "assistant", "content": content or ""})
            for tc in tcalls[:3]:
                fn = tc.get("function", {})
                tname = fn.get("name", "")
                targs = fn.get("arguments") or {}
                if isinstance(targs, str):
                    try:
                        targs = json.loads(targs)
                    except Exception:
                        targs = {}
                result = execute_tool(tname, targs, source, attachments)
                attachments["tools_used"].append({"name": tname, "args": targs, "ok": result.get("ok", True)})
                res_str = json.dumps(result, ensure_ascii=False)
                if len(res_str) > 9500:
                    res_str = res_str[:9500] + "... (truncated)"
                messages.append({"role": "tool", "name": tname, "content": res_str})
        else:
            final_reply = "Finished running those PC actions for you!"
    except Exception as exc:
        final_reply = f"⚠️ AI Engine Error ({provider}): {exc}"

    msg_id = save_message("assistant", final_reply, meta=attachments, source=source)
    return {
        "ok": True,
        "id": msg_id,
        "reply": final_reply,
        "provider": provider,
        "attachments": attachments,
    }
