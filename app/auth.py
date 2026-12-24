from __future__ import annotations

import hashlib
import hmac
import time
from typing import Optional

from fastapi import Header, HTTPException, Query, Request

from .config import load_config

TOKEN_TTL_SECONDS = 30 * 24 * 3600  # 30 days
_failed_attempts: dict[str, list[float]] = {}
MAX_ATTEMPTS = 8
WINDOW_SECONDS = 300


def _sign(payload: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def create_session_token(cfg: dict) -> str:
    exp = int(time.time()) + TOKEN_TTL_SECONDS
    payload = f"pp.{exp}"
    sig = _sign(payload, cfg["secret_key"])
    return f"{payload}.{sig}"


def verify_session_token(token: str, cfg: dict) -> bool:
    if not token or token.count(".") != 2:
        return False
    prefix, exp_s, sig = token.split(".", 2)
    if prefix != "pp":
        return False
    try:
        exp = int(exp_s)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    expected = _sign(f"{prefix}.{exp_s}", cfg["secret_key"])
    return hmac.compare_digest(sig, expected)


def check_rate_limit(client_ip: str) -> None:
    now = time.time()
    recent = [t for t in _failed_attempts.get(client_ip, []) if now - t < WINDOW_SECONDS]
    _failed_attempts[client_ip] = recent
    if len(recent) >= MAX_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Too many failed PIN attempts. Wait 5 minutes.")


def record_failed_attempt(client_ip: str) -> None:
    _failed_attempts.setdefault(client_ip, []).append(time.time())


def clear_failed_attempts(client_ip: str) -> None:
    _failed_attempts.pop(client_ip, None)


def is_local_request(request: Request) -> bool:
    host = request.client.host if request.client else ""
    return host in ("127.0.0.1", "::1", "localhost")


def require_auth(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
) -> dict:
    """Validate Bearer token, cookie, query token, or allow localhost PC dashboard."""
    cfg = load_config()
    raw_token = None
    if authorization and authorization.lower().startswith("bearer "):
        raw_token = authorization[7:].strip()
    elif token:
        raw_token = token.strip()
    else:
        raw_token = request.cookies.get("pp_token")

    if raw_token and verify_session_token(raw_token, cfg):
        return cfg

    # Allow PC-local access from 127.0.0.1 so the desktop QR dashboard works seamlessly
    if is_local_request(request):
        return cfg

    raise HTTPException(status_code=401, detail="PIN login required")
