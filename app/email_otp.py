from __future__ import annotations

import ctypes
import email
from email import policy as email_policy
import imaplib
import re
import select
import ssl
import threading
import time
from ctypes import wintypes
from email.header import decode_header
from email.utils import parseaddr
from typing import Any

from . import pc_controls
from .config import DB_PATH, load_config


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def _get_pc_idle_seconds() -> float:
    """Return seconds since last Windows mouse/keyboard input (0.0 on error).
    Used to run Turbo 0.8s Gmail NOOP while user is actively at PC, and polite 60s IDLE when away."""
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            tick = ctypes.windll.kernel32.GetTickCount64() & 0xFFFFFFFF
            elapsed_ms = (tick - lii.dwTime) & 0xFFFFFFFF
            return elapsed_ms / 1000.0
    except Exception:
        pass
    return 0.0

# Known IMAP servers (auto-detected from email domain so users never have to type server addresses)
IMAP_HOST_MAP: dict[str, tuple[str, int]] = {
    "gmail.com": ("imap.gmail.com", 993),
    "googlemail.com": ("imap.gmail.com", 993),
    "icloud.com": ("imap.mail.me.com", 993),
    "me.com": ("imap.mail.me.com", 993),
    "mac.com": ("imap.mail.me.com", 993),
    "qq.com": ("imap.qq.com", 993),
    "foxmail.com": ("imap.qq.com", 993),
    "163.com": ("imap.163.com", 993),
    "126.com": ("imap.126.com", 993),
    "yahoo.com": ("imap.mail.yahoo.com", 993),
    "outlook.com": ("outlook.office365.com", 993),
    "hotmail.com": ("outlook.office365.com", 993),
    "live.com": ("outlook.office365.com", 993),
}


def resolve_imap_server(email_addr: str, custom_host: str = "") -> tuple[str, int]:
    ch = (custom_host or "").strip()
    if ch:
        if ":" in ch:
            h, p = ch.rsplit(":", 1)
            try:
                return h.strip(), int(p.strip())
            except ValueError:
                return h.strip(), 993
        return ch, 993
    domain = email_addr.split("@", 1)[-1].strip().lower() if "@" in email_addr else ""
    if domain in IMAP_HOST_MAP:
        return IMAP_HOST_MAP[domain]
    if domain.endswith(".edu.my") or domain.endswith(".edu"):
        return ("outlook.office365.com", 993)
    return (f"imap.{domain}" if domain else "imap.gmail.com", 993)


def _decode_mime_header(raw_val: str | None) -> str:
    if not raw_val:
        return ""
    parts: list[str] = []
    for chunk, enc in decode_header(raw_val):
        if isinstance(chunk, bytes):
            try:
                parts.append(chunk.decode(enc or "utf-8", errors="ignore"))
            except Exception:
                parts.append(chunk.decode("utf-8", errors="ignore"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def parse_raw_email_for_otp(raw_bytes: bytes) -> tuple[str, str, str]:
    """Extract (subject, sender_name, best_body_text) from a raw RFC822 email."""
    try:
        msg = email.message_from_bytes(raw_bytes, policy=email_policy.default)
    except Exception:
        msg = email.message_from_bytes(raw_bytes)

    raw_subj = msg.get("Subject")
    subject = str(raw_subj).strip() if raw_subj else ""
    if "=?" in subject:
        subject = _decode_mime_header(subject)

    from_hdr = msg.get("From")
    from_name = ""
    from_addr = ""
    if hasattr(from_hdr, "addresses") and from_hdr.addresses:
        addr_obj = from_hdr.addresses[0]
        from_name = (addr_obj.display_name or "").strip()
        from_addr = (addr_obj.addr_spec or "").strip()
    else:
        raw_from = _decode_mime_header(str(from_hdr or ""))
        from_name, from_addr = parseaddr(raw_from)

    if "=?" in from_name:
        from_name = _decode_mime_header(from_name)

    sender_label = from_name
    if not sender_label and "@" in from_addr:
        local_part, domain_part = from_addr.split("@", 1)
        generic_locals = {
            "noreply", "no-reply", "donotreply", "do-not-reply", "mail", "mailer",
            "info", "support", "security", "verify", "verification", "account",
            "accounts", "notifications", "notification", "alert", "alerts", "auth",
        }
        if local_part.lower() in generic_locals:
            dom_bits = [b for b in domain_part.lower().split(".") if b and b not in ("mail", "email", "mg", "em", "send", "com", "net", "org", "cn", "my", "co", "io")]
            sender_label = dom_bits[0] if dom_bits else domain_part
        else:
            sender_label = local_part

    plain_parts: list[str] = []
    html_parts: list[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            ctype = (part.get_content_type() or "").lower()
            disp = (part.get("Content-Disposition") or "").lower()
            if "attachment" in disp:
                continue
            if ctype in ("text/plain", "text/html"):
                payload = part.get_payload(decode=True)
                if not payload:
                    continue
                charset = part.get_content_charset() or "utf-8"
                try:
                    txt = payload.decode(charset, errors="ignore")
                except Exception:
                    txt = payload.decode("utf-8", errors="ignore")
                if ctype == "text/plain":
                    plain_parts.append(txt)
                else:
                    html_parts.append(txt)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            try:
                txt = payload.decode(charset, errors="ignore")
            except Exception:
                txt = payload.decode("utf-8", errors="ignore")
            if (msg.get_content_type() or "").lower() == "text/html":
                html_parts.append(txt)
            else:
                plain_parts.append(txt)

    plain_body = "\n".join(plain_parts).strip()
    html_body = "\n".join(html_parts).strip()
    if plain_body and html_body:
        # Prefer text/plain if it contains an OTP; fall back to text/html when plain is just a stub
        code_plain, _ = pc_controls.extract_otp_code(plain_body[:16000], sender_hint=sender_label, subject=subject)
        body = plain_body if code_plain else html_body
    else:
        body = plain_body or html_body
    return subject, sender_label, body[:16000]


# Shared 60-second OTP deduplication cache (shared between SMS /q/otp & PC Email IMAP IDLE!)
_otp_dedup_lock = threading.Lock()
_recent_otps: dict[str, float] = {}


def deliver_otp_to_pc(
    text: str,
    sender_hint: str = "",
    subject: str = "",
    source: str = "sms",
) -> dict[str, Any]:
    """Unified OTP pipeline for both SMS/iPhone (/q/otp) and PC Email IMAP IDLE:
    extracts code -> 60s cross-channel deduplication -> copies to Windows Ctrl+V -> desktop toast."""
    code, detected_sender = pc_controls.extract_otp_code(text, sender_hint=sender_hint, subject=subject)
    if not code:
        try:
            with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
                lf.write(f"[{time.strftime('%H:%M:%S')}] OTP({source}) IGNORED subj_len={len(subject)} msg_len={len(text)}\n")
        except Exception:
            pass
        return {"ok": False, "status": "ignored", "message": "Ignored (no OTP code detected)"}

    now_ts = time.time()
    with _otp_dedup_lock:
        # Prune expired entries > 60s
        expired = [k for k, ts in _recent_otps.items() if (now_ts - ts) >= 60.0]
        for k in expired:
            _recent_otps.pop(k, None)
        if code in _recent_otps:
            try:
                with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
                    lf.write(f"[{time.strftime('%H:%M:%S')}] OTP({source}) DEDUP len={len(code)} sender={detected_sender!r}\n")
            except Exception:
                pass
            return {
                "ok": True,
                "status": "duplicate",
                "code_len": len(code),
                "sender": detected_sender,
                "message": "Duplicate OTP ignored (already on laptop Ctrl+V)",
            }
        _recent_otps[code] = now_ts

    pc_controls.set_clipboard(code)
    label = f"（{detected_sender}）" if detected_sender else ""
    icon = "📧" if source == "email" else "📩"
    pc_controls.notify_desktop(
        f"{icon} 收到验证码：{code}{label}",
        "已自动复制到电脑剪贴板，直接按 Ctrl + V 粘贴！",
    )
    try:
        with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
            lf.write(
                f"[{time.strftime('%H:%M:%S')}] OTP({source}) COPIED len={len(code)} sender={detected_sender!r}\n"
            )
    except Exception:
        pass
    return {
        "ok": True,
        "status": "copied",
        "code_len": len(code),
        "sender": detected_sender,
        "message": f"OTP copied to laptop Ctrl+V ({len(code)} digits{(' - ' + detected_sender) if detected_sender else ''})!",
    }


def test_imap_login(email_addr: str, app_password: str, custom_host: str = "") -> dict[str, Any]:
    """Synchronously verify IMAP SSL credentials (auto-strips spaces from Google 16-char App Passwords)."""
    addr = (email_addr or "").strip()
    pwd = (app_password or "").replace(" ", "").strip()
    if not addr or "@" not in addr:
        return {"ok": False, "error": "请输入有效的邮箱地址（例如 xxx@gmail.com）。"}
    if not pwd:
        return {"ok": False, "error": "请输入 16 位应用专用密码（App Password）。"}

    host, port = resolve_imap_server(addr, custom_host)
    conn = None
    try:
        ctx = ssl.create_default_context()
        conn = imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=12)
        conn.login(addr, pwd)
        typ, _ = conn.select("INBOX", readonly=True)
        if typ != "OK":
            return {"ok": False, "error": f"已登录 {host}，但无法读取 INBOX 收件箱。"}
        return {"ok": True, "host": host, "port": port, "email": addr}
    except imaplib.IMAP4.error as exc:
        err_s = str(exc)
        hl = host.lower()
        if "gmail" in hl:
            return {
                "ok": False,
                "error": f"Gmail 登录被拒：请确认已开启两步验证，并填入「16 位应用专用密码」（不是 Google 账号密码）。({err_s})",
            }
        if "office365" in hl or "outlook" in hl:
            return {
                "ok": False,
                "error": f"Outlook 个人邮箱已关闭普通 IMAP 密码登录，建议使用 Gmail / iCloud / QQ 邮箱（或把验证码邮件自动转发到 Gmail）。({err_s})",
            }
        if "qq.com" in hl or "163.com" in hl or "126.com" in hl:
            return {
                "ok": False,
                "error": f"登录失败：请在网页版邮箱设置里开启 IMAP 服务，并填入「客户端授权码」而非登录密码。({err_s})",
            }
        if "mail.me.com" in hl:
            return {
                "ok": False,
                "error": f"iCloud 登录失败：请在 account.apple.com 生成「App 专用密码」后再填入。({err_s})",
            }
        return {"ok": False, "error": f"邮箱登录失败（{host}）：{err_s}"}
    except Exception as exc:
        return {"ok": False, "error": f"无法连接邮箱服务器 {host}:{port} — {exc}"}
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


class EmailOtpWatcher:
    """Zero-dependency background IMAP IDLE listener for <1s Email OTP delivery straight to Windows Ctrl+V."""

    def __init__(self) -> None:
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.running = False
        self.connected = False
        self.email_addr = ""
        self.host = ""
        self.last_error = ""
        self.last_code_at = ""

    def status(self) -> dict[str, Any]:
        cfg = load_config()
        return {
            "enabled": bool(cfg.get("email_otp_enabled")),
            "running": self.running,
            "connected": self.connected,
            "email": str(cfg.get("email_otp_address", "")),
            "host": self.host or (resolve_imap_server(str(cfg.get("email_otp_address", "")), str(cfg.get("email_otp_host", "")))[0] if cfg.get("email_otp_address") else ""),
            "last_error": self.last_error,
            "last_code_at": self.last_code_at,
        }

    def start_if_enabled(self) -> None:
        self.stop()
        cfg = load_config()
        if not cfg.get("email_otp_enabled"):
            return
        addr = str(cfg.get("email_otp_address") or "").strip()
        pwd = str(cfg.get("email_otp_password") or "").replace(" ", "").strip()
        host_override = str(cfg.get("email_otp_host") or "").strip()
        if not addr or not pwd:
            self.last_error = "未填写邮箱地址或应用密码"
            return
        self.email_addr = addr
        self.host, port = resolve_imap_server(addr, host_override)
        self.last_error = ""
        self._stop_evt.clear()
        self.running = True
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(addr, pwd, self.host, port),
            daemon=True,
            name="PocketPilot-EmailOTP",
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        self.running = False
        self.connected = False
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.5)
        self._thread = None

    def _get_latest_uid(self, conn: imaplib.IMAP4_SSL) -> int:
        # Fast O(1) lookup of the highest UID (avoids downloading 100k+ UIDs on huge Gmail inboxes)
        try:
            typ, data = conn.fetch("*", "(UID)")
            if typ == "OK" and data:
                for item in data:
                    raw = item[0] if isinstance(item, tuple) else item
                    if isinstance(raw, (bytes, bytearray)):
                        m = re.search(rb"UID\s+(\d+)", raw, re.IGNORECASE)
                        if m:
                            return int(m.group(1))
        except Exception:
            pass
        typ, data = conn.uid("SEARCH", None, "ALL")
        if typ == "OK" and data and data[0]:
            uids = data[0].split()
            if uids:
                try:
                    return int(uids[-1])
                except ValueError:
                    return 0
        return 0

    def _process_raw_email(self, raw_msg: bytes, wake_source: str = "", fetch_ms: int = 0) -> None:
        subj, sender, body = parse_raw_email_for_otp(raw_msg)
        res = deliver_otp_to_pc(body, sender_hint=sender, subject=subj, source="email")
        if res.get("status") == "copied":
            self.last_code_at = time.strftime("%H:%M:%S")
            try:
                with open(DB_PATH.parent / "clip_sync.log", "a", encoding="utf-8") as lf:
                    lf.write(
                        f"[{time.strftime('%H:%M:%S')}] OTP(email) TIMING wake={wake_source} fetch_ms={fetch_ms} bytes={len(raw_msg)}\n"
                    )
            except Exception:
                pass

    def _fetch_seq_fast(self, conn: imaplib.IMAP4_SSL, seq_num: int, last_uid: int, wake_source: str) -> int:
        """1-RTT fast fetch of the newly arrived message by sequence number (skips UID SEARCH)."""
        t0 = time.perf_counter()
        ftyp, fdata = conn.fetch(str(seq_num), "(UID BODY.PEEK[]<0.65536>)")
        if ftyp != "OK" or not fdata:
            return last_uid
        uid_found = last_uid
        raw_msg = None
        for item in fdata:
            if isinstance(item, tuple) and len(item) >= 2:
                hdr = item[0] if isinstance(item[0], (bytes, bytearray)) else b""
                m = re.search(rb"UID\s+(\d+)", hdr, re.IGNORECASE)
                if m:
                    uid_found = int(m.group(1))
                if isinstance(item[1], (bytes, bytearray)):
                    raw_msg = bytes(item[1])
        if raw_msg and uid_found > last_uid:
            fetch_ms = int((time.perf_counter() - t0) * 1000)
            self._process_raw_email(raw_msg, wake_source=wake_source, fetch_ms=fetch_ms)
            return uid_found
        return last_uid

    def _check_new_messages(self, conn: imaplib.IMAP4_SSL, last_uid: int, wake_source: str = "search") -> int:
        t0 = time.perf_counter()
        typ, data = conn.uid("SEARCH", None, f"UID {last_uid + 1}:*")
        if typ != "OK" or not data or not data[0]:
            return last_uid
        uids = []
        for raw_u in data[0].split():
            try:
                u = int(raw_u)
                if u > last_uid:
                    uids.append(u)
            except ValueError:
                continue
        if not uids:
            return last_uid

        # Process at most the 5 newest emails to avoid burst spikes
        for u in uids[-5:]:
            try:
                # BODY.PEEK[]<0.65536> reads first 64 KB WITHOUT marking unread emails as read!
                ftyp, fdata = conn.uid("FETCH", str(u), "(BODY.PEEK[]<0.65536>)")
                if ftyp == "OK" and fdata:
                    raw_msg = None
                    for item in fdata:
                        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
                            raw_msg = bytes(item[1])
                            break
                    if raw_msg:
                        fetch_ms = int((time.perf_counter() - t0) * 1000)
                        self._process_raw_email(raw_msg, wake_source=wake_source, fetch_ms=fetch_ms)
            except Exception:
                pass
        return max(last_uid, max(uids))

    @staticmethod
    def _parse_exists_seq(line: bytes) -> int:
        m = re.search(rb"\*\s+(\d+)\s+EXISTS\b", line, re.IGNORECASE)
        return int(m.group(1)) if m else 0

    def _idle_wait(
        self,
        conn: imaplib.IMAP4_SSL,
        timeout_sec: float = 25.0,
        wake_on_pc_active: bool = False,
    ) -> tuple[bool, int, str]:
        """RFC 2177 IMAP IDLE wait. When wake_on_pc_active=True (Gmail away mode), exits promptly
        if the user returns to their keyboard/mouse so Turbo mode resumes immediately."""
        tag = conn._new_tag()
        conn.send(tag + b" IDLE\r\n")
        exists_seq = 0
        wake_source = ""

        # Read until "+ idling" (safely absorbing any untagged * EXISTS lines that arrived just before IDLE)
        while True:
            line = conn.readline()
            if not line:
                raise ConnectionError("IMAP socket closed")
            if line.startswith(b"+"):
                break
            if line.startswith(tag):
                return False, 0, ""
            up = line.upper()
            if b"BYE" in up:
                raise ConnectionError("IMAP server sent BYE")
            seq = self._parse_exists_seq(line)
            if seq:
                exists_seq = max(exists_seq, seq)
                wake_source = "pre_idle"

        if not exists_seq:
            deadline = time.time() + timeout_sec
            sock = conn.socket()
            while not self._stop_evt.is_set() and time.time() < deadline:
                if wake_on_pc_active and _get_pc_idle_seconds() < 90.0:
                    break
                remain = min(0.25, max(0.05, deadline - time.time()))
                has_data = bool(getattr(sock, "pending", lambda: 0)())
                if not has_data:
                    rlist, _, _ = select.select([sock], [], [], remain)
                    has_data = bool(rlist)
                if has_data:
                    resp = conn.readline()
                    if not resp:
                        raise ConnectionError("IMAP socket closed")
                    up = resp.upper()
                    if b"BYE" in up:
                        raise ConnectionError("IMAP server sent BYE")
                    seq = self._parse_exists_seq(resp)
                    if seq:
                        exists_seq = max(exists_seq, seq)
                        wake_source = "idle_push"
                        break

        # Exit IDLE cleanly and catch any * EXISTS flushed right on DONE
        conn.send(b"DONE\r\n")
        while True:
            resp = conn.readline()
            if not resp:
                raise ConnectionError("IMAP socket closed during DONE")
            if resp.startswith(tag):
                break
            seq = self._parse_exists_seq(resp)
            if seq:
                exists_seq = max(exists_seq, seq)
                if not wake_source:
                    wake_source = "done_flush"
        return True, exists_seq, wake_source

    def _run_loop(self, addr: str, pwd: str, host: str, port: int) -> None:
        backoff = 2.0
        last_uid = 0
        is_gmail = "gmail" in host.lower()
        while not self._stop_evt.is_set():
            conn: imaplib.IMAP4_SSL | None = None
            try:
                ctx = ssl.create_default_context()
                conn = imaplib.IMAP4_SSL(host, port, ssl_context=ctx, timeout=12)
                conn.login(addr, pwd)
                typ, sel_data = conn.select("INBOX", readonly=True)
                last_exists = 0
                if typ == "OK" and sel_data and sel_data[0]:
                    try:
                        last_exists = int(sel_data[0])
                    except ValueError:
                        last_exists = 0
                self.connected = True
                self.last_error = ""
                backoff = 2.0

                if last_uid == 0:
                    last_uid = self._get_latest_uid(conn)
                else:
                    last_uid = self._check_new_messages(conn, last_uid, wake_source="reconnect")

                idle_supported = True
                last_safety_sync = time.time()
                while not self._stop_evt.is_set():
                    exists_seq = 0
                    wake_source = ""
                    pc_active = _get_pc_idle_seconds() < 90.0

                    if is_gmail and pc_active:
                        # Turbo mode on Gmail while user is actively using PC:
                        # 1 single lightweight NOOP every 0.8s (skips IDLE+DONE 2-RTT overhead -> ~1-2s realtime!)
                        if self._stop_evt.wait(0.8):
                            break
                    elif idle_supported:
                        # Away mode on Gmail (polite 60s IDLE, wakes instantly when user moves mouse/keyboard)
                        # or non-Gmail providers (iCloud/QQ/163 push via IDLE)
                        idle_timeout = 60.0 if is_gmail else (2.5 if pc_active else 60.0)
                        idle_supported, exists_seq, wake_source = self._idle_wait(
                            conn,
                            timeout_sec=idle_timeout,
                            wake_on_pc_active=is_gmail,
                        )
                    else:
                        if self._stop_evt.wait(1.0 if pc_active else 10.0):
                            break

                    if self._stop_evt.is_set():
                        break

                    # Lightweight NOOP (~32 bytes) flushes any batched EXISTS immediately
                    if not exists_seq:
                        conn.untagged_responses.pop("EXISTS", None)
                        conn.noop()
                        ex_vals = conn.untagged_responses.pop("EXISTS", None) or []
                        for raw_v in ex_vals:
                            try:
                                v = int(raw_v)
                                if v > last_exists:
                                    exists_seq = max(exists_seq, v)
                                    wake_source = "turbo_noop" if (is_gmail and pc_active) else "noop_flush"
                            except (TypeError, ValueError):
                                pass

                    if exists_seq > last_exists:
                        if exists_seq == last_exists + 1:
                            # 1-RTT fast path for single new OTP email!
                            new_uid = self._fetch_seq_fast(conn, exists_seq, last_uid, wake_source)
                            if new_uid > last_uid:
                                last_uid = new_uid
                            else:
                                last_uid = self._check_new_messages(conn, last_uid, wake_source=wake_source)
                        else:
                            last_uid = self._check_new_messages(conn, last_uid, wake_source=wake_source)
                        last_exists = exists_seq
                        last_safety_sync = time.time()
                    elif exists_seq and wake_source in ("idle_push", "pre_idle", "done_flush"):
                        # Handle delete+new-arrival within the same 2s window where count stayed equal
                        last_uid = self._check_new_messages(conn, last_uid, wake_source=wake_source)
                        last_exists = exists_seq
                        last_safety_sync = time.time()
                    elif exists_seq and exists_seq < last_exists:
                        # Mailbox shrunk (user deleted/archived emails)
                        last_exists = exists_seq
                    elif (time.time() - last_safety_sync) >= 15.0:
                        # Periodic safety check for servers that don't always emit EXISTS
                        last_uid = self._check_new_messages(conn, last_uid, wake_source="safety_sync")
                        last_safety_sync = time.time()
            except Exception as exc:
                self.connected = False
                self.last_error = str(exc)[:180]
                if not self._stop_evt.is_set():
                    self._stop_evt.wait(backoff)
                    backoff = min(30.0, backoff * 2.0)
            finally:
                self.connected = False
                if conn is not None:
                    try:
                        conn.logout()
                    except Exception:
                        pass
        self.running = False


email_otp_watcher = EmailOtpWatcher()
