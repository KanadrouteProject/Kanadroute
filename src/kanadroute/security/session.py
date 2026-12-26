"""JWT session cookies, CSRF origin validation, and API token helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import jwt
from fastapi import Request, Response

SESSION_COOKIE_NAME = "kr_session"
SESSION_TTL_HOURS = 24 * 7


def load_or_create_session_secret(data_dir: Path, configured: str | None = None) -> str:
    if configured and configured.strip():
        return configured.strip()
    path = data_dir / "session.key"
    data_dir.mkdir(parents=True, exist_ok=True)
    if path.exists():
        val = path.read_text(encoding="utf-8").strip()
        if len(val) >= 32:
            return val
    val = secrets.token_urlsafe(48)
    path.write_text(val, encoding="utf-8")
    return val


def create_session_token(
    secret: str,
    *,
    user_id: str,
    username: str,
    role: str,
    ttl_hours: int = SESSION_TTL_HOURS,
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "username": username,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=ttl_hours)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_session_token(secret: str, token: str) -> dict[str, Any] | None:
    try:
        data = jwt.decode(token, secret, algorithms=["HS256"])
        if not isinstance(data, dict) or not data.get("sub"):
            return None
        return data
    except Exception:
        return None


def set_session_cookie(response: Response, token: str, *, secure: bool = False) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="strict",
        secure=secure,
        max_age=SESSION_TTL_HOURS * 3600,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


def extract_session_token(request: Request) -> str | None:
    cookie_tok = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_tok:
        return cookie_tok
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        candidate = auth[7:].strip()
        if candidate and not candidate.startswith("sk-kr-") and not candidate.startswith("kr-inst-"):
            return candidate
    return None


def verify_same_origin(request: Request) -> bool:
    """Protect cookie-authenticated mutating calls against CSRF."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return True
    # Bearer-authenticated API calls are exempt
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return True
    origin = request.headers.get("origin")
    if not origin:
        return True
    parsed = urlparse(origin)
    host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    if not parsed.netloc or not host:
        return False
    return parsed.netloc.lower() == host.lower()


def generate_api_key() -> tuple[str, str, str]:
    """Return `(full_key, key_prefix, sha256_hex)` for a new `sk-kr-...` token."""
    raw = f"sk-kr-{secrets.token_urlsafe(32)}"
    prefix = f"{raw[:12]}...{raw[-4:]}"
    digest = hash_api_key(raw)
    return raw, prefix, digest


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def constant_time_eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))
