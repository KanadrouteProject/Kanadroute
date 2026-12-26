"""Instance federation API keys: generate, hash, extract, and path scoping."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from urllib.parse import urlparse, urlunparse

from fastapi import Request
from sqlalchemy import select

from ..db.models import InstanceApiKey, User, utcnow
from .session import constant_time_eq, hash_api_key

INSTANCE_KEY_PREFIX = "kr-inst-"
INSTANCE_HEADER = "x-kanadroute-instance"
INSTANCE_COOKIE = "kr_active_instance"
LOCAL_INSTANCE_ID = "local"

# Remote machine keys may manage account pools, user groups, and supporting plugin reads.
INSTANCE_KEY_ALLOWED_PREFIXES = (
    "/api/instance/info",
    "/api/accounts",
    "/api/admin/groups",
    "/api/admin/models",
    "/api/admin/routes",
    "/api/plugins",
    "/api/tasks",
)

# Local UI may proxy these paths to a selected remote instance.
PROXY_ALLOWED_PREFIXES = INSTANCE_KEY_ALLOWED_PREFIXES


def generate_instance_api_key() -> tuple[str, str, str]:
    """Return `(full_key, key_prefix, sha256_hex)` for a new `kr-inst-...` key."""
    raw = f"{INSTANCE_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    prefix = f"{raw[:16]}...{raw[-4:]}"
    return raw, prefix, hash_api_key(raw)


def extract_instance_api_key(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        candidate = auth[7:].strip()
        if candidate.startswith(INSTANCE_KEY_PREFIX):
            return candidate
    header_key = request.headers.get("x-api-key", "").strip()
    if header_key.startswith(INSTANCE_KEY_PREFIX):
        return header_key
    return None


def _path_matches_prefix(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def path_allowed_for_instance_key(path: str) -> bool:
    return any(_path_matches_prefix(path, prefix) for prefix in INSTANCE_KEY_ALLOWED_PREFIXES)


def path_allowed_for_proxy(path: str) -> bool:
    return any(_path_matches_prefix(path, prefix) for prefix in PROXY_ALLOWED_PREFIXES)


def selected_remote_instance_id(request: Request) -> str | None:
    header_val = (request.headers.get(INSTANCE_HEADER) or "").strip()
    cookie_val = (request.cookies.get(INSTANCE_COOKIE) or "").strip()
    chosen = header_val or cookie_val
    if not chosen or chosen == LOCAL_INSTANCE_ID:
        return None
    return chosen


def normalize_remote_base_url(raw: str) -> str:
    text = (raw or "").strip()
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("远程实例地址仅支持 http 或 https")
    if parsed.username or parsed.password:
        raise ValueError("远程实例地址不能包含账号或密码")
    if not parsed.hostname:
        raise ValueError("远程实例地址无效")
    if parsed.query or parsed.fragment:
        raise ValueError("远程实例地址不能包含查询参数或片段")
    path = parsed.path.rstrip("/")
    netloc = parsed.netloc
    return urlunparse((parsed.scheme, netloc, path, "", "", ""))


def instance_key_is_expired(key: InstanceApiKey, now: datetime | None = None) -> bool:
    if key.expires_at is None:
        return False
    current = now or datetime.now(timezone.utc)
    expires = key.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= current


async def authenticate_instance_api_key(request: Request) -> User | None:
    raw = extract_instance_api_key(request)
    if not raw:
        return None
    digest = hash_api_key(raw)
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        row = (
            await session.execute(select(InstanceApiKey).where(InstanceApiKey.key_hash == digest))
        ).scalar_one_or_none()
        if row is None or not constant_time_eq(row.key_hash, digest):
            return None
        if row.status != "active" or instance_key_is_expired(row):
            return None
        row.last_used_at = utcnow()
        await session.commit()
        principal = User(
            id=f"instkey:{row.id}",
            username=f"instance-key:{row.name}",
            password_hash="",
            role="admin",
            status="active",
        )
        request.state.instance_api_key_id = row.id
        request.state.instance_api_key_name = row.name
        return principal
