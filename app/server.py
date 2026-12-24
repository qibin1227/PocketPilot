from __future__ import annotations

import io
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import psutil
import qrcode
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .ai_agent import (
    clear_chat_history,
    ensure_ollama_ready,
    get_chat_history,
    init_db,
    list_ollama_models,
    run_agent_turn,
)
from .auth import (
    check_rate_limit,
    clear_failed_attempts,
    create_session_token,
    is_local_request,
    record_failed_attempt,
    require_auth,
    verify_session_token,
)
from .config import BASE_DIR, DB_PATH, DROP_DIR, get_lan_ip, get_public_config, get_tailscale_ip, load_config, save_config
from .files_docs import (
    compress_pdf,
    get_quick_folders,
    images_to_pdf,
    is_safe_path,
    list_directory,
    merge_pdfs,
    read_document_text,
    recent_drop_images,
    search_files,
)
from .pc_controls import (
    capture_screenshot_bytes,
    extract_otp_code,
    get_clipboard,
    get_clipboard_smart,
    get_system_vitals,
    get_top_processes,
    is_image_bytes,
    keyboard_press_key,
    keyboard_type_text,
    media_action,
    mouse_click,
    mouse_move_relative,
    mouse_scroll,
    notify_desktop,
    open_app_or_url,
    power_action,
    preview_temp_clean,
    run_scene,
    set_brightness,
    set_clipboard,
    set_clipboard_image,
    set_volume,
    smart_sync_clipboard,
    start_clipboard_watcher,
)
from .email_otp import deliver_otp_to_pc, email_otp_watcher, test_imap_login
from .modules import (
    get_enabled_modules,
    install_module_packages,
    is_module_active,
    list_modules_status,
    set_module_enabled,
)
from .safety import approval_gate
from .telegram_bot import telegram_bridge
from .voice import transcribe_audio_file
from .watcher import watcher_manager

STATIC_DIR = BASE_DIR / "static"


def _require_module(mod_id: str, cfg: dict | None = None) -> None:
    if not is_module_active(mod_id, cfg):
        raise HTTPException(
            status_code=403,
            detail=f"Module '{mod_id}' is disabled. Enable it in PocketPilot PC Hub → Modules.",
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    cfg = load_config()
    if is_module_active("clipboard", cfg):
        start_clipboard_watcher()
    if is_module_active("otp", cfg):
        email_otp_watcher.start_if_enabled()
    if is_module_active("remote", cfg) or is_module_active("ai", cfg):
        await watcher_manager.start()
    if is_module_active("ai", cfg):
        await telegram_bridge.start_if_enabled()
    yield
    email_otp_watcher.stop()
    await telegram_bridge.stop()
    await watcher_manager.stop()


app = FastAPI(title="PocketPilot", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ---------- Pydantic Request Models ----------

class LoginBody(BaseModel):
    pin: str = ""
    pair_token: str = ""


class ChatBody(BaseModel):
    message: str


class VolumeBody(BaseModel):
    level: int | None = None
    mute: bool | None = None


class BrightnessBody(BaseModel):
    level: int


class MediaBody(BaseModel):
    action: str


class MouseMoveBody(BaseModel):
    dx: float
    dy: float


class MouseClickBody(BaseModel):
    button: str = "left"
    double: bool = False


class MouseScrollBody(BaseModel):
    delta: int


class KeyboardTypeBody(BaseModel):
    text: str
    press_enter: bool = False


class KeyboardKeyBody(BaseModel):
    key: str


class OpenBody(BaseModel):
    target: str
    args: str = ""


class SceneBody(BaseModel):
    scene: str


class PowerBody(BaseModel):
    action: str
    delay_minutes: int = 0


class KillBody(BaseModel):
    app_name: str


class ClipboardBody(BaseModel):
    text: str


class WatchBody(BaseModel):
    label: str = "Laptop Task"
    auto_sleep: bool = False


class ReminderBody(BaseModel):
    message: str
    minutes: float = 15


class PdfMergeBody(BaseModel):
    paths: list[str]
    output_name: str = ""


class PdfCompressBody(BaseModel):
    path: str
    output_name: str = ""


class PhotosPdfBody(BaseModel):
    paths: list[str] = []
    output_name: str = ""


class SettingsBody(BaseModel):
    pin: str | None = None
    ai_provider: str | None = None
    ollama_model: str | None = None
    ollama_keep_alive: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    groq_api_key: str | None = None
    groq_model: str | None = None
    telegram_enabled: bool | None = None
    telegram_bot_token: str | None = None
    telegram_allowed_user_id: str | None = None
    drop_dir: str | None = None
    send_auto_open_folder: bool | None = None


class TelegramDetectBody(BaseModel):
    bot_token: str


class ModuleToggleBody(BaseModel):
    module_id: str
    enabled: bool


class ModuleInstallBody(BaseModel):
    module_id: str


class EmailOtpSetupBody(BaseModel):
    email: str = ""
    app_password: str = ""
    host: str = ""
    enabled: bool = True


# ---------- Pages ----------

@app.get("/", response_class=HTMLResponse)
async def mobile_home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/desktop", response_class=HTMLResponse)
async def desktop_dashboard(request: Request):
    if not is_local_request(request):
        return FileResponse(STATIC_DIR / "index.html")
    return FileResponse(STATIC_DIR / "desktop.html")


@app.get("/manifest.json")
async def pwa_manifest():
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


# ---------- Auth & QR Pairing ----------

@app.get("/api/auth/check")
async def auth_check(request: Request):
    cfg = load_config()
    tok = request.cookies.get("pp_token")
    auth_hdr = request.headers.get("authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        tok = auth_hdr[7:].strip()
    authed = bool(tok and verify_session_token(tok, cfg)) or is_local_request(request)
    return {"authenticated": authed, "is_local": is_local_request(request)}


@app.post("/api/auth/login")
async def auth_login(body: LoginBody, request: Request, response: Response):
    cfg = load_config()
    ip = request.client.host if request.client else "unknown"
    check_rate_limit(ip)

    ok_pair = bool(body.pair_token) and secrets.compare_digest(body.pair_token.strip(), str(cfg.get("pair_token", "")))
    ok_pin = bool(body.pin) and secrets.compare_digest(body.pin.strip(), str(cfg.get("pin", "2026")))

    if not (ok_pair or ok_pin):
        record_failed_attempt(ip)
        raise HTTPException(status_code=401, detail="Wrong PIN. Please try again.")

    clear_failed_attempts(ip)
    token = create_session_token(cfg)
    response.set_cookie("pp_token", token, httponly=True, samesite="lax", max_age=30 * 24 * 3600)
    return {"ok": True, "token": token}


@app.get("/api/qr")
async def get_qr_png(request: Request, cfg: dict = Depends(require_auth)):
    lan_ip = get_lan_ip()
    port = cfg.get("port", 8765)
    pair_url = f"http://{lan_ip}:{port}/?pair={cfg['pair_token']}"
    qr = qrcode.QRCode(box_size=8, border=2)
    qr.add_data(pair_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


@app.get("/api/desktop/info")
async def desktop_info(request: Request, cfg: dict = Depends(require_auth)):
    lan_ip = get_lan_ip()
    port = cfg.get("port", 8765)
    ai_on = is_module_active("ai", cfg)
    ollama_models = await list_ollama_models(cfg) if ai_on else []
    proc = psutil.Process(os.getpid())
    return {
        "ok": True,
        "lan_ip": lan_ip,
        "port": port,
        "mobile_url": f"http://{lan_ip}:{port}/",
        "pair_url": f"http://{lan_ip}:{port}/?pair={cfg['pair_token']}",
        "pin": cfg.get("pin", "2026") if is_local_request(request) else "••••",
        "pocketpilot_ram_mb": round(proc.memory_info().rss / (1024 * 1024), 1),
        "ollama_online": len(ollama_models) > 0,
        "ollama_models": ollama_models,
        "telegram": telegram_bridge.status() if ai_on else {"enabled": False, "running": False},
        "email_otp": email_otp_watcher.status() if is_module_active("otp", cfg) else {"enabled": False, "running": False},
        "modules": list_modules_status(cfg),
        "enabled_modules": get_enabled_modules(cfg),
        "config": get_public_config(cfg),
    }


# ---------- Modular Plugin Manager ----------

@app.get("/api/modules")
async def api_list_modules(cfg: dict = Depends(require_auth)):
    return {"ok": True, "modules": list_modules_status(cfg), "enabled": get_enabled_modules(cfg)}


@app.post("/api/modules/toggle")
async def api_toggle_module(body: ModuleToggleBody, cfg: dict = Depends(require_auth)):
    res = set_module_enabled(body.module_id, body.enabled)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Invalid module"))
    # Dynamically start/stop background services without requiring a restart!
    if body.module_id == "clipboard" and body.enabled:
        start_clipboard_watcher()
    if body.module_id == "otp":
        if body.enabled:
            email_otp_watcher.start_if_enabled()
        else:
            email_otp_watcher.stop()
    if body.module_id == "ai":
        if body.enabled:
            await telegram_bridge.start_if_enabled()
        else:
            await telegram_bridge.stop()
    if body.module_id in ("remote", "ai"):
        cur = load_config()
        if is_module_active("remote", cur) or is_module_active("ai", cur):
            await watcher_manager.start()
        else:
            await watcher_manager.stop()
    return res


@app.post("/api/modules/install")
async def api_install_module(body: ModuleInstallBody, request: Request, cfg: dict = Depends(require_auth)):
    if not is_local_request(request):
        raise HTTPException(status_code=403, detail="Installing Python packages is only allowed from the PC Hub.")
    import asyncio

    res = await asyncio.to_thread(install_module_packages, body.module_id)
    if res.get("ok") and body.module_id == "ai":
        await telegram_bridge.start_if_enabled()
    return res


@app.post("/api/email-otp/setup")
async def api_email_otp_setup(body: EmailOtpSetupBody, cfg: dict = Depends(require_auth)):
    """Test and enable/disable direct PC-side Gmail/IMAP IDLE Email OTP watcher."""
    _require_module("otp", cfg)
    import asyncio

    if not body.enabled:
        cfg["email_otp_enabled"] = False
        save_config(cfg)
        email_otp_watcher.stop()
        return {"ok": True, "email_otp": email_otp_watcher.status()}

    addr = (body.email or cfg.get("email_otp_address") or "").strip()
    pwd = (body.app_password or cfg.get("email_otp_password") or "").replace(" ", "").strip()
    host = (body.host or "").strip()

    check = await asyncio.to_thread(test_imap_login, addr, pwd, host)
    if not check.get("ok"):
        return check

    cfg["email_otp_enabled"] = True
    cfg["email_otp_address"] = addr
    cfg["email_otp_password"] = pwd
    cfg["email_otp_host"] = host
    save_config(cfg)
    email_otp_watcher.start_if_enabled()
    return {"ok": True, "host": check["host"], "email_otp": email_otp_watcher.status()}


@app.post("/api/email-otp/stop")
async def api_email_otp_stop(cfg: dict = Depends(require_auth)):
    cfg["email_otp_enabled"] = False
    save_config(cfg)
    email_otp_watcher.stop()
    return {"ok": True, "email_otp": email_otp_watcher.status()}


# ---------- AI Agent Chat ----------

@app.get("/api/chat/history")
async def api_chat_history(cfg: dict = Depends(require_auth)):
    _require_module("ai", cfg)
    return {"ok": True, "messages": get_chat_history(limit=40), "provider": cfg.get("ai_provider", "ollama")}


@app.post("/api/chat/send")
async def api_chat_send(body: ChatBody, cfg: dict = Depends(require_auth)):
    _require_module("ai", cfg)
    txt = body.message.strip()
    if not txt:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")
    return await run_agent_turn(txt, source="web")


@app.post("/api/chat/clear")
async def api_chat_clear(cfg: dict = Depends(require_auth)):
    _require_module("ai", cfg)
    clear_chat_history()
    return {"ok": True}


@app.post("/api/voice/command")
async def api_voice_command(audio: UploadFile = File(...), cfg: dict = Depends(require_auth)):
    """Offline Whisper voice-to-action endpoint for Live Voice fallback on any phone browser."""
    _require_module("ai", cfg)
    import asyncio

    tmp_dir = DB_PATH.parent / "voice_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(audio.filename or "clip.webm").suffix or ".webm"
    tmp_p = tmp_dir / f"v_{int(time.time() * 1000)}{ext}"
    try:
        tmp_p.write_bytes(await audio.read())
        heard = await asyncio.to_thread(transcribe_audio_file, tmp_p)
        if not heard:
            return {"ok": False, "error": "没听清语音，请靠近一点再说。"}
        res = await run_agent_turn(heard, source="web")
        res["heard"] = heard
        return res
    finally:
        try:
            tmp_p.unlink(missing_ok=True)
        except Exception:
            pass


@app.get("/api/shots/{shot_id}")
async def api_get_shot(shot_id: str, cfg: dict = Depends(require_auth)):
    safe_name = Path(shot_id).name
    p = DB_PATH.parent / "shots" / safe_name
    if not p.exists():
        raise HTTPException(status_code=404, detail="Screenshot expired.")
    return FileResponse(p, media_type="image/jpeg")


# ---------- System Vitals, Remote Controls & Trackpad ----------

@app.get("/api/system/vitals")
async def api_vitals(cfg: dict = Depends(require_auth)):
    return {
        "ok": True,
        "vitals": get_system_vitals(),
        "top_processes": get_top_processes(limit=12),
        "pending_approvals": approval_gate.list_pending(),
        "watcher_state": watcher_manager.list_state(),
        "telegram": telegram_bridge.status(),
    }


@app.get("/api/screen/live")
async def api_live_screen(w: int = Query(default=1080, ge=320, le=1920), q: int = Query(default=68, ge=30, le=90), cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    raw = capture_screenshot_bytes(max_width=w, quality=q)
    return Response(content=raw, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/control/volume")
async def api_volume(body: VolumeBody, cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    return set_volume(body.level, body.mute)


@app.post("/api/control/brightness")
async def api_brightness(body: BrightnessBody, cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    return set_brightness(body.level)


@app.post("/api/control/media")
async def api_media(body: MediaBody, cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    return media_action(body.action)


@app.post("/api/control/mouse/move")
async def api_mouse_move(body: MouseMoveBody, cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    return mouse_move_relative(body.dx, body.dy)


@app.post("/api/control/mouse/click")
async def api_mouse_click(body: MouseClickBody, cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    return mouse_click(body.button, body.double)


@app.post("/api/control/mouse/scroll")
async def api_mouse_scroll(body: MouseScrollBody, cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    return mouse_scroll(body.delta)


@app.post("/api/control/keyboard/type")
async def api_kb_type(body: KeyboardTypeBody, cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    return keyboard_type_text(body.text, body.press_enter)


@app.post("/api/control/keyboard/key")
async def api_kb_key(body: KeyboardKeyBody, cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    return keyboard_press_key(body.key)


@app.post("/api/control/open")
async def api_open(body: OpenBody, cfg: dict = Depends(require_auth)):
    if not (is_module_active("remote", cfg) or is_module_active("airdrop", cfg)):
        _require_module("remote", cfg)
    return open_app_or_url(body.target, body.args)


@app.post("/api/control/scene")
async def api_scene(body: SceneBody, cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    return run_scene(body.scene)


@app.post("/api/control/power")
async def api_power(body: PowerBody, cfg: dict = Depends(require_auth)):
    _require_module("remote", cfg)
    act = body.action.strip().lower()
    if act in ("lock", "display_off", "cancel_shutdown"):
        return power_action(act, body.delay_minutes)
    # Route sleep/shutdown through Safety Approval Gate!
    desc = f"Put laptop to {act}" + (f" in {body.delay_minutes} minute(s)" if body.delay_minutes > 0 else " now")
    req = approval_gate.request_approval(
        "power_action",
        f"Confirm {act.title()}?",
        desc,
        {"action": act, "delay_minutes": body.delay_minutes},
        source="web",
    )
    return {"ok": True, "requires_approval": True, "approval": req.to_dict()}


@app.post("/api/control/kill")
async def api_kill(body: KillBody, cfg: dict = Depends(require_auth)):
    req = approval_gate.request_approval(
        "kill_app",
        f"Close '{body.app_name}'?",
        f"Terminate '{body.app_name}' on your laptop.",
        {"app_name": body.app_name},
        source="web",
    )
    return {"ok": True, "requires_approval": True, "approval": req.to_dict()}


@app.get("/api/clipboard")
async def api_clip_get(cfg: dict = Depends(require_auth)):
    _require_module("clipboard", cfg)
    return get_clipboard()


@app.post("/api/clipboard")
async def api_clip_set(body: ClipboardBody, cfg: dict = Depends(require_auth)):
    _require_module("clipboard", cfg)
    return set_clipboard(body.text)


@app.get("/api/cleaner/preview")
async def api_clean_preview(cfg: dict = Depends(require_auth)):
    return preview_temp_clean()


@app.post("/api/cleaner/request")
async def api_clean_request(cfg: dict = Depends(require_auth)):
    prev = preview_temp_clean()
    req = approval_gate.request_approval(
        "clean_temp_files",
        f"Clean ~{prev['total_mb']} MB Temp Files?",
        f"Delete {prev['total_files']} temporary & crash-dump files safely.",
        {},
        source="web",
    )
    return {"ok": True, "requires_approval": True, "approval": req.to_dict()}


# ---------- Safety Approval Gate Endpoints ----------

@app.get("/api/approvals")
async def api_list_approvals(cfg: dict = Depends(require_auth)):
    return {"ok": True, "pending": approval_gate.list_pending()}


@app.post("/api/approvals/{action_id}/approve")
async def api_approve(action_id: str, cfg: dict = Depends(require_auth)):
    return approval_gate.approve(action_id)


@app.post("/api/approvals/{action_id}/deny")
async def api_deny(action_id: str, cfg: dict = Depends(require_auth)):
    return approval_gate.deny(action_id)


# ---------- Files, Phone Drop & Offline PDF Superpowers ----------

@app.get("/api/files/quick")
async def api_quick_folders(cfg: dict = Depends(require_auth)):
    _require_module("files", cfg)
    return {"ok": True, "folders": get_quick_folders()}


@app.get("/api/files/list")
async def api_list_files(path: str = Query(default=""), cfg: dict = Depends(require_auth)):
    _require_module("files", cfg)
    try:
        return list_directory(path or None)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@app.get("/api/files/search")
async def api_search_files(q: str = Query(default=""), ext: str = Query(default=""), cfg: dict = Depends(require_auth)):
    _require_module("files", cfg)
    return {"ok": True, "results": search_files(q, ext, max_results=20)}


@app.get("/api/files/download")
async def api_download_file(path: str = Query(...), cfg: dict = Depends(require_auth)):
    _require_module("files", cfg)
    try:
        p = is_safe_path(path)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(p, filename=p.name)


@app.post("/api/files/upload")
async def api_upload_files(
    files: list[UploadFile] = File(...),
    target_dir: str = Form(default=""),
    make_pdf: bool = Form(default=False),
    pdf_name: str = Form(default=""),
    cfg: dict = Depends(require_auth),
):
    if not (is_module_active("files", cfg) or is_module_active("airdrop", cfg)):
        _require_module("files", cfg)
    dest = Path(cfg.get("drop_dir", str(DROP_DIR)))
    if target_dir.strip():
        try:
            cand = is_safe_path(target_dir.strip())
            if cand.exists() and cand.is_dir():
                dest = cand
        except PermissionError:
            pass
    dest.mkdir(parents=True, exist_ok=True)
    saved_paths: list[str] = []
    saved_names: list[str] = []
    for uf in files:
        safe_fname = Path(uf.filename or f"upload_{int(time.time())}").name
        out_p = dest / safe_fname
        if out_p.exists():
            out_p = dest / f"{out_p.stem}_{int(time.time())}{out_p.suffix}"
        content = await uf.read()
        out_p.write_bytes(content)
        saved_paths.append(str(out_p))
        saved_names.append(out_p.name)

    pdf_res = None
    if make_pdf:
        img_paths = [p for p in saved_paths if Path(p).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]
        if img_paths:
            pdf_res = images_to_pdf(img_paths, pdf_name)

    return {
        "ok": True,
        "dest": str(dest),
        "saved": saved_names,
        "paths": saved_paths,
        "pdf": pdf_res,
    }


@app.post("/api/pdf/merge")
async def api_pdf_merge(body: PdfMergeBody, cfg: dict = Depends(require_auth)):
    _require_module("files", cfg)
    return merge_pdfs(body.paths, body.output_name)


@app.post("/api/pdf/compress")
async def api_pdf_compress(body: PdfCompressBody, cfg: dict = Depends(require_auth)):
    _require_module("files", cfg)
    return compress_pdf(body.path, body.output_name)


@app.post("/api/pdf/from-photos")
async def api_pdf_from_photos(body: PhotosPdfBody, cfg: dict = Depends(require_auth)):
    _require_module("files", cfg)
    paths = body.paths if body.paths else recent_drop_images(minutes=180)
    if not paths:
        return {"ok": False, "error": "No photos selected or recently uploaded to PocketPilot Drop."}
    return images_to_pdf(paths, body.output_name)


@app.get("/api/files/read")
async def api_read_doc(path: str = Query(...), cfg: dict = Depends(require_auth)):
    _require_module("files", cfg)
    return read_document_text(path, max_chars=8000)


# ---------- Watchers & Reminders ----------

@app.get("/api/watcher/state")
async def api_watcher_state(cfg: dict = Depends(require_auth)):
    return {"ok": True, **watcher_manager.list_state()}


@app.post("/api/watcher/start")
async def api_watcher_start(body: WatchBody, cfg: dict = Depends(require_auth)):
    rec = watcher_manager.start_idle_watcher(label=body.label, auto_sleep=body.auto_sleep)
    return {"ok": True, "watcher": rec}


@app.delete("/api/watcher/{wid}")
async def api_watcher_cancel(wid: str, cfg: dict = Depends(require_auth)):
    return {"ok": watcher_manager.cancel_watcher(wid)}


@app.post("/api/reminders")
async def api_reminder_add(body: ReminderBody, cfg: dict = Depends(require_auth)):
    rec = watcher_manager.add_reminder(body.message, body.minutes)
    return {"ok": True, "reminder": rec}


@app.delete("/api/reminders/{rid}")
async def api_reminder_cancel(rid: str, cfg: dict = Depends(require_auth)):
    return {"ok": watcher_manager.cancel_reminder(rid)}


# ---------- Settings, Ollama & Telegram ----------

@app.get("/api/settings")
async def api_get_settings(cfg: dict = Depends(require_auth)):
    ai_on = is_module_active("ai", cfg)
    models = await list_ollama_models(cfg) if ai_on else []
    return {
        "ok": True,
        "config": get_public_config(cfg),
        "modules": list_modules_status(cfg),
        "enabled_modules": get_enabled_modules(cfg),
        "ollama_models": models,
        "telegram": telegram_bridge.status() if ai_on else {"enabled": False, "running": False},
    }


@app.post("/api/settings")
async def api_save_settings(body: SettingsBody, cfg: dict = Depends(require_auth)):
    tg_changed = False
    if body.pin is not None and body.pin.strip():
        cfg["pin"] = body.pin.strip()
    if body.ai_provider in ("ollama", "gemini", "groq"):
        cfg["ai_provider"] = body.ai_provider
    if body.ollama_model is not None and body.ollama_model.strip():
        cfg["ollama_model"] = body.ollama_model.strip()
    if body.ollama_keep_alive is not None and body.ollama_keep_alive.strip():
        cfg["ollama_keep_alive"] = body.ollama_keep_alive.strip()
    if body.gemini_api_key is not None and body.gemini_api_key.strip():
        cfg["gemini_api_key"] = body.gemini_api_key.strip()
    if body.gemini_model is not None and body.gemini_model.strip():
        cfg["gemini_model"] = body.gemini_model.strip()
    if body.groq_api_key is not None and body.groq_api_key.strip():
        cfg["groq_api_key"] = body.groq_api_key.strip()
    if body.groq_model is not None and body.groq_model.strip():
        cfg["groq_model"] = body.groq_model.strip()
    if body.telegram_enabled is not None:
        cfg["telegram_enabled"] = body.telegram_enabled
        tg_changed = True
    if body.telegram_bot_token is not None and body.telegram_bot_token.strip():
        cfg["telegram_bot_token"] = body.telegram_bot_token.strip()
        tg_changed = True
    if body.telegram_allowed_user_id is not None:
        cfg["telegram_allowed_user_id"] = body.telegram_allowed_user_id.strip()
        tg_changed = True
    if body.drop_dir is not None and body.drop_dir.strip():
        cand = Path(body.drop_dir.strip()).expanduser()
        try:
            cand.mkdir(parents=True, exist_ok=True)
            cfg["drop_dir"] = str(cand.resolve())
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"Cannot use folder '{cand}': {exc}")
    if body.send_auto_open_folder is not None:
        cfg["send_auto_open_folder"] = bool(body.send_auto_open_folder)

    save_config(cfg)
    if tg_changed:
        await telegram_bridge.start_if_enabled()
    return {"ok": True, "config": get_public_config(cfg), "telegram": telegram_bridge.status()}


@app.post("/api/desktop/pick-folder")
async def api_desktop_pick_folder(request: Request, cfg: dict = Depends(require_auth)):
    """Open a native Windows folder picker dialog (PC local only) to customize the AirDrop drop_dir."""
    if not is_local_request(request):
        raise HTTPException(status_code=403, detail="Folder picker is only available from the PC browser.")
    import asyncio
    import subprocess

    cur_dir = str(cfg.get("drop_dir", str(DROP_DIR)))
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$d.Description = '选择 PocketPilot (Send to PC) 默认文件接收目录'; "
        f"if (Test-Path '{cur_dir.replace(chr(39), chr(39)*2)}') {{ $d.SelectedPath = '{cur_dir.replace(chr(39), chr(39)*2)}' }}; "
        "$owner = New-Object System.Windows.Forms.Form; $owner.TopMost = $true; "
        "if ($d.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $d.SelectedPath }"
    )

    def _run_picker() -> str:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=120,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return (proc.stdout or "").strip()

    chosen = await asyncio.to_thread(_run_picker)
    if not chosen:
        return {"ok": False, "cancelled": True, "drop_dir": cur_dir}
    p = Path(chosen).expanduser()
    try:
        p.mkdir(parents=True, exist_ok=True)
        cfg["drop_dir"] = str(p.resolve())
        save_config(cfg)
    except OSError as exc:
        return {"ok": False, "error": str(exc), "drop_dir": cur_dir}
    return {"ok": True, "drop_dir": cfg["drop_dir"]}


@app.post("/api/desktop/open-drop-folder")
async def api_desktop_open_drop_folder(request: Request, cfg: dict = Depends(require_auth)):
    """Open the configured AirDrop drop_dir in Windows File Explorer."""
    if not is_local_request(request):
        raise HTTPException(status_code=403, detail="Only available from the PC browser.")
    dest = Path(cfg.get("drop_dir", str(DROP_DIR))).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    os.startfile(str(dest))
    return {"ok": True, "drop_dir": str(dest)}


@app.post("/api/ollama/wake")
async def api_ollama_wake(cfg: dict = Depends(require_auth)):
    _require_module("ai", cfg)
    ok, msg = await ensure_ollama_ready(cfg)
    models = await list_ollama_models(cfg) if ok else []
    return {"ok": ok, "status": msg, "models": models}


@app.post("/api/telegram/detect")
async def api_tg_detect(body: TelegramDetectBody, cfg: dict = Depends(require_auth)):
    _require_module("ai", cfg)
    return await telegram_bridge.detect_my_user_id(body.bot_token)


# ---------- Phone Quick-Settings / iOS Control Center / Siri 1-Tap Triggers ----------

def _verify_quick_key(k: str) -> dict:
    cfg = load_config()
    if not k or not secrets.compare_digest(k.strip(), str(cfg.get("pair_token", ""))):
        raise HTTPException(status_code=401, detail="Invalid quick trigger key")
    return cfg


@app.get("/q/clip/sync")
@app.post("/q/clip/sync")
async def quick_clip_smart_sync(request: Request, k: str = Query(...), text: str | None = Query(default=None)):
    """Smart 1-gesture bidirectional clipboard sync accepting JSON, Form, File/raw text, or query param."""
    cfg = _verify_quick_key(k)
    _require_module("clipboard", cfg)
    phone_txt = text
    ctype = (request.headers.get("content-type") or "").lower()
    if phone_txt is None:
        if "application/x-www-form-urlencoded" in ctype or "multipart/form-data" in ctype:
            try:
                form = await request.form()
                if "text" in form:
                    phone_txt = str(form["text"])
                else:
                    # Grab the first non-empty string field regardless of key name
                    for _k, v in form.items():
                        if isinstance(v, str) and v.strip():
                            phone_txt = v
                            break
            except Exception:
                phone_txt = ""
        else:
            raw = (await request.body()).decode("utf-8", errors="ignore").strip()
            if raw.startswith("{"):
                try:
                    import json as _json
                    obj = _json.loads(raw)
                    if isinstance(obj, dict):
                        if "text" in obj:
                            phone_txt = str(obj["text"])
                        else:
                            vals = [str(v) for v in obj.values() if v is not None and str(v).strip()]
                            phone_txt = vals[0] if vals else ""
                    else:
                        phone_txt = raw
                except Exception:
                    phone_txt = raw
            else:
                phone_txt = raw

    res = smart_sync_clipboard(phone_txt or "")
    # Write 1 compact debug line inside PocketPilot\data\clip_sync.log so troubleshooting is instant
    try:
        log_p = DB_PATH.parent / "clip_sync.log"
        with open(log_p, "a", encoding="utf-8") as lf:
            lf.write(
                f"[{time.strftime('%H:%M:%S')}] {request.method} ctype={ctype!r} "
                f"in_len={len(phone_txt or '')} dir={res.get('direction')} out_len={len(res.get('text',''))}\n"
            )
    except Exception:
        pass
    return Response(
        content=res.get("text", ""),
        media_type="text/plain; charset=utf-8",
        headers={"X-Sync-Direction": res.get("direction", "")},
    )


@app.get("/q/clip")
async def quick_clip_get(k: str = Query(...)):
    """Return laptop clipboard: PNG image if screenshot/image copied (Win+Shift+S), else UTF-8 text!"""
    cfg = _verify_quick_key(k)
    _require_module("clipboard", cfg)
    res = get_clipboard_smart()
    try:
        with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
            size = len(res.get("bytes", b"")) if res.get("kind") == "image" else len(res.get("text", ""))
            lf.write(f"[{time.strftime('%H:%M:%S')}] GET /q/clip kind={res.get('kind')} size={size}\n")
    except Exception:
        pass
    if res.get("ok") and res.get("kind") == "image":
        return Response(
            content=res["bytes"],
            media_type="image/png",
            headers={"Cache-Control": "no-store", "Content-Disposition": 'inline; filename="pc_clipboard.png"'},
        )
    txt = res.get("text", "") if res.get("ok") else ""
    return Response(content=txt, media_type="text/plain; charset=utf-8")


_clip_smart_state: dict[str, str] | None = None


def _load_clip_smart_state() -> dict[str, str]:
    global _clip_smart_state
    if _clip_smart_state is not None:
        return _clip_smart_state
    st = {"shot_hash": "", "clip_hash": "", "last_choice": "clip"}
    try:
        p = DB_PATH.parent / "clip_state.json"
        if p.exists():
            import json as _json
            data = _json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                st.update({k: str(v) for k, v in data.items() if k in st})
    except Exception:
        pass
    _clip_smart_state = st
    return st


def _save_clip_smart_state(st: dict[str, str]) -> None:
    global _clip_smart_state
    _clip_smart_state = st
    try:
        import json as _json
        p = DB_PATH.parent / "clip_state.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_json.dumps(st), encoding="utf-8")
    except Exception:
        pass


def _parse_shot_freshness(shot_time_str: str) -> tuple[bool, float | None]:
    """Return (is_fresh, age_seconds) for an iOS Shortcuts Date Taken string (ISO 8601 or localized Short/Medium)."""
    if not shot_time_str:
        return False, None
    from datetime import datetime

    cleaned = shot_time_str.replace("\u202f", " ").replace("\xa0", " ").strip()
    if not cleaned:
        return False, None

    # 1. Exact ISO 8601 (with seconds & optional timezone)
    try:
        iso = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
        dt = datetime.fromisoformat(iso)
        now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
        age = (now - dt).total_seconds()
        return (-15.0 <= age <= 45.0), round(age, 1)
    except Exception:
        pass

    # 2. Localized iOS Short/Medium formats (often minute-precision, so allow <= 95s)
    fmts = (
        "%d/%m/%Y, %I:%M %p",
        "%m/%d/%Y, %I:%M %p",
        "%d/%m/%Y, %H:%M",
        "%m/%d/%Y, %H:%M",
        "%d/%m/%Y %I:%M %p",
        "%d/%m/%Y %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M",
        "%Y/%m/%d, %H:%M",
        "%b %d, %Y at %I:%M %p",
        "%d %b %Y at %I:%M %p",
        "%b %d, %Y at %H:%M",
        "%d %b %Y at %H:%M",
        "%d %B %Y at %I:%M %p",
        "%B %d, %Y at %I:%M %p",
        "%Y年%m月%d日 %H:%M",
    )
    for fmt in fmts:
        try:
            dt = datetime.strptime(cleaned, fmt)
            age = (datetime.now() - dt).total_seconds()
            limit = 45.0 if "%S" in fmt else 95.0
            return (-65.0 <= age <= limit), round(age, 1)
        except Exception:
            continue
    return False, None


@app.post("/q/clip")
async def quick_clip_set(request: Request, k: str = Query(...), text: str | None = Query(default=None)):
    """Copy text OR screenshot/photo from iPhone straight into laptop Ctrl+V clipboard.
    Supports both single-field (Form/JSON/File/query) AND Smart 2-in-1 Form (clip + shot + optional shot_time)."""
    cfg = _verify_quick_key(k)
    _require_module("clipboard", cfg)
    import hashlib

    raw_bytes: bytes = b""
    part_ctype: str = ""
    val_text: str | None = text
    ctype = (request.headers.get("content-type") or "").lower()
    smart_note = ""

    if val_text is None:
        if "multipart/form-data" in ctype or "application/x-www-form-urlencoded" in ctype:
            try:
                form = await request.form()
                file_fields: dict[str, tuple[bytes, str]] = {}
                text_fields: dict[str, str] = {}
                for fk, fv in form.items():
                    key_l = str(fk).strip().lower()
                    if hasattr(fv, "read"):
                        data = await fv.read()
                        if data:
                            file_fields[key_l] = (data, (getattr(fv, "content_type", "") or "").lower())
                    elif isinstance(fv, str) and fv.strip():
                        text_fields[key_l] = fv.strip()

                # Smart 2-in-1 mode: iPhone sends BOTH `clip` (Clipboard) and `shot` (Latest Screenshots) + optional `shot_time`
                if "shot" in file_fields or ("clip" in file_fields and "shot_time" in text_fields):
                    shot_bytes, shot_ctype = file_fields.get("shot", (b"", ""))
                    clip_bytes, clip_ctype = file_fields.get("clip", (b"", ""))
                    clip_str = text_fields.get("clip", "")
                    shot_time_str = text_fields.get("shot_time", "")

                    shot_hash = hashlib.sha256(shot_bytes).hexdigest() if shot_bytes else ""
                    clip_raw_for_hash = clip_bytes if clip_bytes else clip_str.encode("utf-8")
                    clip_hash = hashlib.sha256(clip_raw_for_hash).hexdigest() if clip_raw_for_hash else ""

                    st = _load_clip_smart_state()
                    prev_shot = st.get("shot_hash", "")
                    prev_clip = st.get("clip_hash", "")
                    prev_choice = st.get("last_choice", "clip")
                    had_prev = bool(prev_shot or prev_clip)

                    shot_is_new = bool(shot_hash) and (shot_hash != prev_shot)
                    clip_is_new = bool(clip_hash) and (clip_hash != prev_clip)
                    shot_is_fresh, shot_age = _parse_shot_freshness(shot_time_str)

                    if not clip_hash and shot_bytes:
                        choice = "shot"
                    elif shot_is_new and not clip_is_new:
                        choice = "shot" if (had_prev or shot_is_fresh) else "clip"
                    elif clip_is_new and not shot_is_new:
                        choice = "clip"
                    elif shot_is_new and clip_is_new:
                        choice = "shot" if shot_is_fresh else "clip"
                    else:
                        choice = "shot" if (shot_is_fresh and prev_choice == "shot") else (prev_choice or "clip")

                    _save_clip_smart_state(
                        {
                            "shot_hash": shot_hash or prev_shot,
                            "clip_hash": clip_hash or prev_clip,
                            "last_choice": choice,
                        }
                    )
                    smart_note = (
                        f"SMART choice={choice} shot_new={shot_is_new} clip_new={clip_is_new} "
                        f"fresh={shot_is_fresh} age={shot_age} stime={shot_time_str!r}"
                    )
                    if choice == "shot" and shot_bytes:
                        raw_bytes, part_ctype = shot_bytes, shot_ctype
                    else:
                        if clip_bytes:
                            raw_bytes, part_ctype = clip_bytes, clip_ctype
                        elif clip_str:
                            val_text = clip_str
                else:
                    # Single-field backward-compatible mode
                    for _fk, (data, pc) in file_fields.items():
                        raw_bytes, part_ctype = data, pc
                        break
                    if not raw_bytes:
                        for _fk, tv in text_fields.items():
                            val_text = tv
                            break
            except Exception:
                pass
        else:
            raw_bytes = await request.body()

    # Check if iPhone sent an image/screenshot (PNG/JPEG/WEBP/TIFF/BMP/HEIC)
    if raw_bytes and (is_image_bytes(raw_bytes) or ctype.startswith("image/") or part_ctype.startswith("image/")):
        res = set_clipboard_image(raw_bytes)
        try:
            with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
                lf.write(
                    f"[{time.strftime('%H:%M:%S')}] POST /q/clip IMAGE {smart_note} ctype={ctype!r} part={part_ctype!r} "
                    f"bytes={len(raw_bytes)} ok={res.get('ok')} err={res.get('error','')}\n"
                )
        except Exception:
            pass
        if res.get("ok"):
            return Response(
                content=f"Copied screenshot ({res['width']}x{res['height']}) to laptop Ctrl+V!",
                media_type="text/plain; charset=utf-8",
            )
        return Response(content=f"Image error: {res.get('error')}", media_type="text/plain; charset=utf-8", status_code=400)

    # Otherwise treat as text (handle JSON wrapper if sent via JSON Request Body)
    if val_text is None and raw_bytes:
        decoded = raw_bytes.decode("utf-8", errors="ignore").strip()
        if decoded.startswith("{"):
            try:
                import json as _json
                obj = _json.loads(decoded)
                if isinstance(obj, dict):
                    if "text" in obj:
                        val_text = str(obj["text"])
                    else:
                        vals = [str(v) for v in obj.values() if v is not None and str(v).strip()]
                        val_text = vals[0] if vals else ""
                else:
                    val_text = decoded
            except Exception:
                val_text = decoded
        else:
            val_text = decoded

    if not val_text:
        try:
            with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
                lf.write(f"[{time.strftime('%H:%M:%S')}] POST /q/clip EMPTY {smart_note} ctype={ctype!r} bytes={len(raw_bytes)}\n")
        except Exception:
            pass
        return Response(content="Empty clipboard received", media_type="text/plain; charset=utf-8", status_code=400)

    set_clipboard(val_text)
    try:
        with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
            lf.write(f"[{time.strftime('%H:%M:%S')}] POST /q/clip TEXT {smart_note} ctype={ctype!r} chars={len(val_text)}\n")
    except Exception:
        pass
    return Response(content=f"Copied {len(val_text)} chars to laptop Ctrl+V!", media_type="text/plain; charset=utf-8")


@app.post("/q/otp")
@app.get("/q/otp")
async def quick_otp_receive(
    request: Request,
    k: str = Query(...),
    text: str | None = Query(default=None),
    subject: str | None = Query(default=None),
    sender: str | None = Query(default=None),
):
    """Receive an SMS or Email OTP from iPhone background Automation, extract 4-8 digit code, copy to PC Ctrl+V & show Windows toast."""
    cfg = _verify_quick_key(k)
    _require_module("otp", cfg)
    msg_text = (text or "").strip()
    subj_text = (subject or "").strip()
    sender_hint = (sender or "").strip()
    ctype = (request.headers.get("content-type") or "").lower()

    if (not msg_text and not subj_text) and request.method == "POST":
        if "multipart/form-data" in ctype or "application/x-www-form-urlencoded" in ctype:
            try:
                form = await request.form()
                for fk, fv in form.items():
                    key_l = str(fk).strip().lower()
                    val = (await fv.read()).decode("utf-8", errors="ignore").strip() if hasattr(fv, "read") else str(fv).strip()
                    if not val:
                        continue
                    if key_l in ("sender", "from"):
                        sender_hint = sender_hint or val
                    elif key_l in ("subject", "title"):
                        subj_text = subj_text or val
                    elif key_l in ("text", "message", "sms", "body", "content", "code", "otp", "data") or not msg_text:
                        msg_text = val
            except Exception:
                pass
        else:
            raw = (await request.body()).decode("utf-8", errors="ignore").strip()
            if raw.startswith("{"):
                try:
                    import json as _json
                    obj = _json.loads(raw)
                    if isinstance(obj, dict):
                        sender_hint = sender_hint or str(obj.get("sender") or obj.get("from") or "").strip()
                        subj_text = subj_text or str(obj.get("subject") or obj.get("title") or "").strip()
                        for key in ("text", "message", "sms", "body", "content", "code", "otp", "data"):
                            if obj.get(key):
                                msg_text = str(obj[key]).strip()
                                break
                        if not msg_text and not subj_text:
                            vals = [str(v).strip() for v in obj.values() if v is not None and str(v).strip()]
                            msg_text = vals[0] if vals else ""
                    else:
                        msg_text = raw
                except Exception:
                    msg_text = raw
            else:
                msg_text = raw

    res = deliver_otp_to_pc(msg_text, sender_hint=sender_hint, subject=subj_text, source="sms")
    return Response(content=res.get("message", "OK"), media_type="text/plain; charset=utf-8")


_last_drop_open_ts: float = 0.0


def _guess_extension(filename: str, ctype: str, head: bytes) -> str:
    ext = Path(filename).suffix.lower() if filename else ""
    if ext and len(ext) <= 8 and ext != ".bin":
        return ext
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"GIF87a") or head.startswith(b"GIF89a"):
        return ".gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head.startswith(b"%PDF-"):
        return ".pdf"
    if head.startswith(b"PK\x03\x04"):
        if "wordprocessingml" in ctype:
            return ".docx"
        if "presentationml" in ctype:
            return ".pptx"
        if "spreadsheetml" in ctype:
            return ".xlsx"
        return ".zip"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"):
            return ".heic"
        if brand == b"qt  ":
            return ".mov"
        return ".mp4"
    mime_map = {
        "image/heic": ".heic",
        "image/heif": ".heif",
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "video/quicktime": ".mov",
        "video/mp4": ".mp4",
        "application/pdf": ".pdf",
        "audio/mpeg": ".mp3",
        "audio/mp4": ".m4a",
        "text/plain": ".txt",
    }
    for m, e in mime_map.items():
        if m in ctype:
            return e
    return ext or ".bin"


def _extract_shared_url(text: str) -> str | None:
    import re as _re

    s = (text or "").strip()
    if not s or len(s) > 4096:
        return None
    m = _re.search(r"https?://[^\s<>\"'\)\]]+", s, _re.IGNORECASE)
    if not m:
        return None
    url = m.group(0).rstrip(".,;:!?，。；：！？")
    # Treat as URL Handoff when message is a URL, a .webloc plist, or a short share caption (e.g. YouTube/Xiaohongshu)
    if len(s) <= 500 or "<plist" in s.lower() or "[internetshortcut]" in s.lower():
        return url
    return None


def _unique_drop_path(dest: Path, raw_name: str, ctype: str, head: bytes) -> Path:
    import re as _re

    base_name = Path(raw_name).name if raw_name else ""
    base_name = _re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base_name).strip(" .")
    ext = _guess_extension(base_name, ctype, head)
    stem = Path(base_name).stem if base_name else f"AirDrop_{time.strftime('%Y%m%d_%H%M%S')}"
    if stem.lower() in ("file", "data", "upload", "blob", "item", "image", "photo", "video"):
        stem = f"AirDrop_{time.strftime('%Y%m%d_%H%M%S')}"
    cand = dest / f"{stem}{ext}"
    idx = 2
    while cand.exists():
        cand = dest / f"{stem} ({idx}){ext}"
        idx += 1
    return cand


def _fix_iphone_spatial_audio_video(video_path: Path) -> bool:
    """Fix iPhone 16/17 Spatial Audio (.mov with proprietary 4-ch `apac` track) so Windows players
    (MPC-HC, Media Player, etc.) play immediately with sound and zero codec warnings.
    Video stream is ALWAYS 100% lossless packet-copied (zero re-encoding)."""
    if video_path.suffix.lower() not in (".mov", ".mp4", ".m4v"):
        return False
    try:
        import av
    except Exception:
        return False

    tmp_out = video_path.with_name(f".{video_path.stem}_winfix{video_path.suffix}")
    try:
        with av.open(str(video_path)) as inp:
            v_streams = list(inp.streams.video)
            a_streams = list(inp.streams.audio)
            if not v_streams or not a_streams:
                return False

            incompat = [
                s for s in a_streams
                if (s.codec_context.name or "").lower() in ("apac", "unknown", "none")
                or (getattr(s.codec_context, "channels", 0) or 0) > 2
            ]
            if not incompat:
                return False  # Already standard stereo/mono audio; leave untouched!

            aac_streams = [
                s for s in a_streams
                if (s.codec_context.name or "").lower() == "aac"
                and (getattr(s.codec_context, "channels", 0) or 0) <= 2
            ]
            v_in = v_streams[0]

            with av.open(str(tmp_out), "w", options={"movflags": "+faststart"}) as out:
                if inp.metadata:
                    for mk, mv in inp.metadata.items():
                        try:
                            out.metadata[mk] = mv
                        except Exception:
                            pass

                v_out = out.add_stream_from_template(v_in)
                if v_in.metadata:
                    for mk, mv in v_in.metadata.items():
                        try:
                            v_out.metadata[mk] = mv
                        except Exception:
                            pass

                if aac_streams:
                    # Fast path (~0.1s): lossless stream copy of video + standard stereo AAC track
                    a_in = aac_streams[0]
                    a_out = out.add_stream_from_template(a_in)
                    smap = {v_in: v_out, a_in: a_out}
                    for pkt in inp.demux(v_in, a_in):
                        if pkt.dts is None:
                            continue
                        pkt.stream = smap[pkt.stream]
                        out.mux(pkt)
                else:
                    # Fallback: lossless video copy + transcode apac/4ch audio -> standard stereo AAC
                    a_in = incompat[0]
                    a_out = out.add_stream("aac", rate=48000)
                    a_out.layout = "stereo"
                    a_out.bit_rate = 192000
                    resampler = av.AudioResampler(format="fltp", layout="stereo", rate=48000)
                    for pkt in inp.demux(v_in, a_in):
                        if pkt.dts is None:
                            continue
                        if pkt.stream == v_in:
                            pkt.stream = v_out
                            out.mux(pkt)
                        else:
                            for frame in pkt.decode():
                                for rf in resampler.resample(frame):
                                    for apkt in a_out.encode(rf):
                                        out.mux(apkt)
                    for rf in resampler.resample(None):
                        for apkt in a_out.encode(rf):
                            out.mux(apkt)
                    for apkt in a_out.encode():
                        out.mux(apkt)

        # Sanity-verify remuxed output before atomically replacing original (must close handle first on Windows!)
        if tmp_out.exists() and tmp_out.stat().st_size > 1024:
            ok_out = False
            with av.open(str(tmp_out)) as chk:
                ok_out = bool(chk.streams.video and chk.streams.audio)
            if ok_out:
                tmp_out.replace(video_path)
                return True
        tmp_out.unlink(missing_ok=True)
        return False
    except Exception:
        try:
            tmp_out.unlink(missing_ok=True)
        except Exception:
            pass
        return False


def _open_drop_folder_with_cooldown(dest: Path, saved_paths: list[Path]) -> None:
    global _last_drop_open_ts
    import subprocess

    now = time.time()
    if now - _last_drop_open_ts < 6.0:
        return
    _last_drop_open_ts = now
    try:
        if len(saved_paths) == 1 and saved_paths[0].exists():
            subprocess.Popen(["explorer", "/select,", str(saved_paths[0])])
        else:
            os.startfile(str(dest))
    except Exception:
        pass


@app.post("/q/send")
@app.get("/q/send")
async def quick_send_to_pc(
    request: Request,
    k: str = Query(...),
    u: str | None = Query(default=None),
    text: str | None = Query(default=None),
):
    """Universal iOS Share Sheet 'Send to PC' (AirDrop + Handoff + Text):
    - Webpage/video URLs -> open immediately in laptop browser (Handoff!)
    - 1 or more photos/videos/PDFs/files -> save 100% lossless to customizable drop_dir + desktop toast + auto-open folder!
    - Plain text -> copy straight to laptop Ctrl+V + desktop toast!"""
    cfg = _verify_quick_key(k)
    _require_module("airdrop", cfg)
    dest = Path(cfg.get("drop_dir", str(DROP_DIR))).expanduser()
    auto_open = bool(cfg.get("send_auto_open_folder", True))
    ctype = (request.headers.get("content-type") or "").lower()

    shared_texts: list[str] = []
    saved_paths: list[Path] = []
    total_bytes = 0

    if u and u.strip():
        shared_texts.append(u.strip())
    if text and text.strip():
        shared_texts.append(text.strip())

    async def _handle_upload_file(uf: Any) -> None:
        nonlocal total_bytes
        fname = getattr(uf, "filename", "") or ""
        part_ct = (getattr(uf, "content_type", "") or "").lower()
        first_chunk = await uf.read(65536)
        if not first_chunk:
            return
        # Detect small text/URL/.webloc/.url uploads (e.g. Safari/YouTube/Notes share) vs real binary/document files
        ext_low = Path(fname).suffix.lower() if fname else ""
        is_url_or_text_part = (
            (part_ct.startswith("text/") or ext_low in (".webloc", ".url", ".txt", ""))
            and not is_image_bytes(first_chunk)
            and not first_chunk.startswith((b"%PDF-", b"PK\x03\x04"))
            and not (len(first_chunk) >= 12 and first_chunk[4:8] == b"ftyp")
            and len(first_chunk) <= 4096
        )
        if is_url_or_text_part:
            rest = await uf.read(65536)
            if not rest:
                decoded = first_chunk.decode("utf-8", errors="ignore").strip()
                if decoded and (ext_low in (".webloc", ".url", "") or _extract_shared_url(decoded)):
                    shared_texts.append(decoded)
                    return
                # Explicit named .txt file without a URL -> save as a real file so user gets their .txt file!
                if decoded and ext_low == ".txt" and fname.lower() not in ("text.txt", "clipboard.txt", "shortcut input.txt"):
                    dest.mkdir(parents=True, exist_ok=True)
                    out_p = _unique_drop_path(dest, fname, part_ct, first_chunk)
                    out_p.write_bytes(first_chunk)
                    saved_paths.append(out_p)
                    total_bytes += len(first_chunk)
                    return
                if decoded:
                    shared_texts.append(decoded)
                    return
            # Larger than 4 KB -> save as real file
            dest.mkdir(parents=True, exist_ok=True)
            out_p = _unique_drop_path(dest, fname, part_ct, first_chunk)
            with open(out_p, "wb") as f:
                f.write(first_chunk)
                f.write(rest)
                written = len(first_chunk) + len(rest)
                while True:
                    chunk = await uf.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    written += len(chunk)
            saved_paths.append(out_p)
            total_bytes += written
            return

        # Real lossless file (photo, HEIC, 4K video, PDF, DOCX, ZIP, etc.) -> stream in 1 MB chunks
        dest.mkdir(parents=True, exist_ok=True)
        out_p = _unique_drop_path(dest, fname, part_ct, first_chunk)
        written = 0
        with open(out_p, "wb") as f:
            f.write(first_chunk)
            written += len(first_chunk)
            while True:
                chunk = await uf.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                written += len(chunk)
        saved_paths.append(out_p)
        total_bytes += written

    if request.method == "POST":
        if "multipart/form-data" in ctype or "application/x-www-form-urlencoded" in ctype:
            try:
                form = await request.form()
                for _fk, fv in form.multi_items():
                    if hasattr(fv, "read"):
                        await _handle_upload_file(fv)
                    elif isinstance(fv, str) and fv.strip():
                        shared_texts.append(fv.strip())
            except Exception as exc:
                return Response(content=f"Upload error: {exc}", media_type="text/plain; charset=utf-8", status_code=400)
        else:
            raw = await request.body()
            if raw:
                if is_image_bytes(raw) or raw.startswith((b"%PDF-", b"PK\x03\x04")) or (len(raw) >= 12 and raw[4:8] == b"ftyp") or ctype.startswith(("image/", "video/", "audio/", "application/pdf", "application/octet-stream")):
                    dest.mkdir(parents=True, exist_ok=True)
                    out_p = _unique_drop_path(dest, "", ctype, raw[:64])
                    out_p.write_bytes(raw)
                    saved_paths.append(out_p)
                    total_bytes += len(raw)
                else:
                    decoded = raw.decode("utf-8", errors="ignore").strip()
                    if decoded.startswith("{"):
                        try:
                            import json as _json
                            obj = _json.loads(decoded)
                            if isinstance(obj, dict):
                                for key in ("url", "text", "data", "content"):
                                    if obj.get(key):
                                        shared_texts.append(str(obj[key]).strip())
                                        break
                                else:
                                    vals = [str(v).strip() for v in obj.values() if v is not None and str(v).strip()]
                                    if vals:
                                        shared_texts.append(vals[0])
                            else:
                                shared_texts.append(decoded)
                        except Exception:
                            shared_texts.append(decoded)
                    elif decoded:
                        shared_texts.append(decoded)

    # 1. If real files were saved -> lossless AirDrop flow!
    if saved_paths:
        import asyncio

        fixed_audio = 0
        for sp in saved_paths:
            if sp.suffix.lower() in (".mov", ".mp4", ".m4v"):
                if await asyncio.to_thread(_fix_iphone_spatial_audio_video, sp):
                    fixed_audio += 1
        total_bytes = sum(sp.stat().st_size for sp in saved_paths if sp.exists())
        mb = total_bytes / (1024 * 1024)
        size_str = f"{mb:.1f} MB" if mb >= 1.0 else f"{max(1, total_bytes // 1024)} KB"
        fix_note = " · 已自动兼容音轨" if fixed_audio else ""
        if len(saved_paths) == 1:
            notify_desktop(
                f"🪂 AirDrop 已收到：{saved_paths[0].name}",
                f"{size_str}{fix_note} · 已保存至 {dest.name}",
            )
            msg = f"Saved {saved_paths[0].name} ({size_str}) to {dest}"
        else:
            notify_desktop(
                f"🪂 AirDrop 已收到 {len(saved_paths)} 个文件 ({size_str})",
                f"已无损保存至 {dest}{fix_note}",
            )
            msg = f"Saved {len(saved_paths)} files ({size_str}) to {dest}"
        if auto_open:
            _open_drop_folder_with_cooldown(dest, saved_paths)
        try:
            with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
                lf.write(
                    f"[{time.strftime('%H:%M:%S')}] POST /q/send FILES count={len(saved_paths)} "
                    f"bytes={total_bytes} fixed_audio={fixed_audio} dest={str(dest)!r}\n"
                )
        except Exception:
            pass
        return Response(content=msg, media_type="text/plain; charset=utf-8")

    # 2. If text/URL was shared -> Handoff URL to PC browser, else copy text to PC Ctrl+V!
    if shared_texts:
        combined = "\n".join(shared_texts).strip()
        url = _extract_shared_url(combined)
        if url:
            res = open_app_or_url(url)
            notify_desktop("🌐 已在电脑大屏打开网页", url[:120])
            try:
                with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
                    lf.write(f"[{time.strftime('%H:%M:%S')}] POST /q/send URL ok={res.get('ok')} url={url[:80]!r}\n")
            except Exception:
                pass
            return Response(content=f"Opened on laptop: {url}", media_type="text/plain; charset=utf-8")

        set_clipboard(combined)
        notify_desktop(f"📋 已收到手机分享文字（{len(combined)} 字）", "已复制到电脑剪贴板，直接按 Ctrl + V！")
        try:
            with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
                lf.write(f"[{time.strftime('%H:%M:%S')}] POST /q/send TEXT chars={len(combined)}\n")
        except Exception:
            pass
        return Response(content=f"Copied {len(combined)} chars to laptop Ctrl+V!", media_type="text/plain; charset=utf-8")

    return Response(content="Nothing received", media_type="text/plain; charset=utf-8", status_code=400)


@app.get("/q/open")
@app.post("/q/open")
async def quick_open_url(request: Request, k: str = Query(...), u: str | None = Query(default=None)):
    """Open any URL sent from iPhone Share Sheet / Clipboard directly on the laptop."""
    _verify_quick_key(k)
    target = (u or "").strip()
    if not target:
        raw = (await request.body()).decode("utf-8", errors="ignore").strip()
        if raw.startswith("{"):
            try:
                import json as _json
                target = str(_json.loads(raw).get("url", raw)).strip()
            except Exception:
                target = raw
        else:
            target = raw
    if not target:
        return Response(content="No URL provided", media_type="text/plain; charset=utf-8", status_code=400)
    if not target.lower().startswith(("http://", "https://")) and "." in target and " " not in target:
        target = "https://" + target
    res = open_app_or_url(target)
    msg = f"Opened on laptop: {target}" if res.get("ok") else f"Error: {res.get('error')}"
    return Response(content=msg, media_type="text/plain; charset=utf-8")


@app.get("/q/screen")
async def quick_screen(k: str = Query(...), w: int = Query(default=1280, ge=320, le=1920)):
    """Return live laptop screenshot as raw JPEG for iPhone Shortcut 'Quick Look'."""
    cfg = _verify_quick_key(k)
    _require_module("remote", cfg)
    raw = capture_screenshot_bytes(max_width=w, quality=72)
    return Response(content=raw, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/q/goodnight")
@app.post("/q/goodnight")
async def quick_goodnight(k: str = Query(...), mins: int = Query(default=30, ge=1, le=240)):
    """Toggle Goodnight Auto-Sleep: ON (20% bright, 10% vol, sleep in 30m) <-> OFF (cancel timer)."""
    cfg = _verify_quick_key(k)
    _require_module("remote", cfg)
    # Check if an active goodnight sleep timer already exists -> toggle OFF
    existing = [rid for rid, r in watcher_manager.reminders.items() if r.get("action") == "sleep"]
    if existing:
        for rid in existing:
            watcher_manager.cancel_reminder(rid)
        return Response(content="Goodnight Sleep Timer CANCELLED!", media_type="text/plain; charset=utf-8")
    set_brightness(20)
    set_volume(10, mute=False)
    rec = watcher_manager.add_reminder(f"Goodnight auto-sleep ({mins}m)", mins, action="sleep")
    return Response(
        content=f"Goodnight Mode ON: 20% bright, 10% vol, laptop will sleep at {rec['due_str']} ({mins}m). Tap again to cancel!",
        media_type="text/plain; charset=utf-8",
    )


@app.get("/q/{action}")
@app.post("/q/{action}")
async def quick_trigger(action: str, k: str = Query(...), v: int | None = Query(default=None)):
    """Ultra-fast 1-tap endpoint for iOS Control Center Shortcuts, Siri, and Android Quick Settings Tiles."""
    cfg = _verify_quick_key(k)
    _require_module("remote", cfg)
    a = action.strip().lower()
    if a in ("bed", "movie", "bed_movie"):
        return run_scene("bed_movie")
    if a in ("valo", "valorant", "valo_mode"):
        return run_scene("valo_mode")
    if a in ("gaming", "game", "gaming_boost"):
        return run_scene("gaming_boost")
    if a in ("study", "focus", "study_mode"):
        return run_scene("study_mode")
    if a in ("lock", "away"):
        return run_scene("away_lock")
    if a in ("display_off", "screen_off"):
        return power_action("display_off")
    if a in ("play", "pause", "play_pause"):
        return media_action("play_pause")
    if a == "next":
        return media_action("next")
    if a == "prev":
        return media_action("prev")
    if a == "mute":
        return media_action("mute")
    if a == "vol" and v is not None:
        return set_volume(v, mute=False)
    if a == "bright" and v is not None:
        return set_brightness(v)
    raise HTTPException(status_code=400, detail=f"Unknown quick action: {action}")


@app.get("/api/quick-links")
async def api_quick_links(request: Request, cfg: dict = Depends(require_auth)):
    ts_ip = get_tailscale_ip()
    host = ts_ip if ts_ip else get_lan_ip()
    mode = "Tailscale (全球 4G/5G/任意Wi-Fi 通用)" if ts_ip else "家庭局域网 Wi-Fi"
    base = f"http://{host}:{cfg.get('port', 8765)}"
    k = cfg["pair_token"]
    en = get_enabled_modules(cfg)
    items: list[dict[str, str]] = []
    if en.get("clipboard"):
        items.extend([
            {"module": "clipboard", "name": "📋 Copy From PC — 电脑文字/截图 → 贴手机 (GET)", "url": f"{base}/q/clip?k={k}"},
            {"module": "clipboard", "name": "📋 Paste To PC — 手机文字/截图 → 电脑Ctrl+V (POST Form)", "url": f"{base}/q/clip?k={k}"},
        ])
    if en.get("otp"):
        items.append(
            {"module": "otp", "name": "📩 Auto SMS OTP — 短信验证码自动进电脑 Ctrl+V (POST JSON)", "url": f"{base}/q/otp?k={k}"}
        )
    if en.get("airdrop"):
        items.append(
            {"module": "airdrop", "name": "🪂 Send to PC — 无损 AirDrop 原图/视频/PDF + 网页大屏打开 (POST Form)", "url": f"{base}/q/send?k={k}"}
        )
    if en.get("remote"):
        items.extend([
            {"module": "remote", "name": "👀 1秒偷看电脑实时屏幕 (GET + Quick Look)", "url": f"{base}/q/screen?k={k}"},
            {"module": "remote", "name": "😴 晚安30分钟定时休眠开关 (再点取消)", "url": f"{base}/q/goodnight?k={k}"},
            {"module": "remote", "name": "🎯 游戏模式开关 (满亮+30音 / 恢复)", "url": f"{base}/q/valo?k={k}"},
            {"module": "remote", "name": "🎬 电脑追剧模式 (亮度30% + 音量10%)", "url": f"{base}/q/bed?k={k}"},
            {"module": "remote", "name": "📚 学习专注模式 (亮度70% + 音量15%)", "url": f"{base}/q/study?k={k}"},
            {"module": "remote", "name": "⏯ 播放 / 暂停", "url": f"{base}/q/play?k={k}"},
            {"module": "remote", "name": "🔇 电脑静音开关", "url": f"{base}/q/mute?k={k}"},
            {"module": "remote", "name": "🌑 立刻熄屏", "url": f"{base}/q/display_off?k={k}"},
            {"module": "remote", "name": "🔒 静音 + 一键锁屏", "url": f"{base}/q/lock?k={k}"},
        ])
    return {"ok": True, "mode": mode, "tailscale_ip": ts_ip, "lan_ip": get_lan_ip(), "enabled_modules": en, "items": items}
