"""System settings, alert webhooks, task stream, and audit logs endpoints."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, select

from ..db.engine import DEFAULT_SYSTEM_SETTINGS
from ..db.models import AlertWebhook, AuditLog, SystemSetting, User
from ..security.rbac import require_admin, require_root

router = APIRouter(prefix="/api", tags=["system"])


class AlertWebhookBody(BaseModel):
    name: str
    channel: str  # feishu | wecom | telegram | generic
    url: str | None = None
    secret: str | None = None
    telegram_chat_id: str | None = None
    events: list[str] = [
        "reauth_required",
        "checkin_failed",
        "checkin_ambiguous",
        "pool_low_health",
        "plugin_error",
    ]
    enabled: bool = True
    min_interval_seconds: int = 300


@router.get("/tasks")
async def list_tasks(request: Request, _: User = Depends(require_admin)):
    return {"tasks": request.app.state.kernel.tasks.list_recent()}


@router.get("/tasks/{task_id}")
async def get_task(task_id: str, request: Request, _: User = Depends(require_admin)):
    rec = request.app.state.kernel.tasks.get(task_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return rec.to_dict()


@router.get("/tasks/{task_id}/events")
async def task_events(task_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel

    async def _gen():
        async for ev in kernel.tasks.subscribe(task_id):
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(_gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@router.get("/system/settings")
async def get_system_settings(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    data = dict(DEFAULT_SYSTEM_SETTINGS)
    async with kernel.db.session() as session:
        rows = (await session.execute(select(SystemSetting))).scalars().all()
        for r in rows:
            data[r.key] = r.value_json
    return {
        "settings": data,
        "runtime": {
            "data_dir": str(kernel.data_dir),
            "database_url": _mask_db_url(kernel.db.database_url),
            "sticky_sessions": kernel.sticky.count(),
            "concurrency": kernel.concurrency.snapshot(),
            "plugins": kernel.registry.summary(),
            "jobs": kernel.scheduler.list_jobs(),
        },
    }


@router.put("/system/settings")
async def put_system_settings(
    request: Request,
    actor: User = Depends(require_root),
):
    kernel = request.app.state.kernel
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Settings payload must be an object")
    updated_model_sync = False
    for k, v in body.items():
        if k in DEFAULT_SYSTEM_SETTINGS:
            if k == "model_sync_interval_minutes":
                try:
                    v = max(1, min(1440, int(v)))
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail="model_sync_interval_minutes must be an integer between 1 and 1440")
            await kernel.set_system_setting(k, v)
            if k == "pool_low_health_threshold" and isinstance(v, (int, float)):
                kernel.pool.low_health_threshold = float(v)
            if k.startswith("model_sync_"):
                updated_model_sync = True
    if updated_model_sync:
        await kernel.configure_model_sync_schedule()
    async with kernel.db.session() as session:
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="system.settings_update",
                target_type="system",
                target_id="settings",
                detail_json={"keys": sorted(body.keys())},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return {"ok": True}


@router.get("/system/audit-logs")
async def audit_logs(request: Request, limit: int = 100, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        rows = (
            await session.execute(
                select(AuditLog).order_by(desc(AuditLog.id)).limit(max(1, min(limit, 500)))
            )
        ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "actor_user_id": r.actor_user_id,
                "action": r.action,
                "target_type": r.target_type,
                "target_id": r.target_id,
                "detail": r.detail_json,
                "client_ip": r.client_ip,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


# --- Alert Webhooks ---


@router.get("/alerts")
async def list_alerts(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        rows = (await session.execute(select(AlertWebhook))).scalars().all()
    return {
        "webhooks": [
            {
                "id": r.id,
                "name": r.name,
                "channel": r.channel,
                "has_secret": bool(r.secret_encrypted),
                "telegram_chat_id": r.telegram_chat_id,
                "events": r.events,
                "enabled": r.enabled,
                "min_interval_seconds": r.min_interval_seconds,
                "last_triggered_at": r.last_triggered_at.isoformat() if r.last_triggered_at else None,
            }
            for r in rows
        ]
    }


@router.post("/alerts")
async def create_alert(body: AlertWebhookBody, request: Request, _: User = Depends(require_admin)):
    if not body.url or not body.url.startswith(("https://", "http://")):
        raise HTTPException(status_code=400, detail="Valid webhook URL is required")
    kernel = request.app.state.kernel
    row = AlertWebhook(
        name=body.name.strip(),
        channel=body.channel,
        url_encrypted=kernel.keystore.encrypt_text(body.url.strip()),
        secret_encrypted=(
            kernel.keystore.encrypt_text(body.secret.strip()) if body.secret else None
        ),
        telegram_chat_id=body.telegram_chat_id,
        events=body.events,
        enabled=body.enabled,
        min_interval_seconds=max(0, body.min_interval_seconds),
    )
    async with kernel.db.session() as session:
        session.add(row)
        await session.commit()
        await session.refresh(row)
    return {"id": row.id}


@router.patch("/alerts/{hook_id}")
async def update_alert(
    hook_id: str, body: AlertWebhookBody, request: Request, _: User = Depends(require_admin)
):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        row = await session.get(AlertWebhook, hook_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Webhook not found")
        row.name = body.name.strip()
        row.channel = body.channel
        if body.url:
            row.url_encrypted = kernel.keystore.encrypt_text(body.url.strip())
        if body.secret:
            row.secret_encrypted = kernel.keystore.encrypt_text(body.secret.strip())
        row.telegram_chat_id = body.telegram_chat_id
        row.events = body.events
        row.enabled = body.enabled
        row.min_interval_seconds = max(0, body.min_interval_seconds)
        await session.commit()
    return {"ok": True}


@router.delete("/alerts/{hook_id}")
async def delete_alert(hook_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        row = await session.get(AlertWebhook, hook_id)
        if row:
            await session.delete(row)
            await session.commit()
    return {"ok": True}


@router.post("/alerts/{hook_id}/test")
async def test_alert(hook_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        row = await session.get(AlertWebhook, hook_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Webhook not found")
    ok, detail = await kernel.alerts.send_one(
        row,
        event_type="test",
        title="告警通道测试",
        message="如果您收到此消息，说明 Kanadroute Webhook 告警通道已正常连通。",
        severity="info",
    )
    return {"ok": ok, "detail": detail}


# --- Auth Wallpaper Management ---

_WP_FILE_RE = re.compile(r"^[a-f0-9]{16,40}\.(jpg|jpeg|png|webp|gif|avif)$")
_WP_MAX_BYTES = 15 * 1024 * 1024
_WP_EXT_MAP = {
    ".jpg": ".jpg",
    ".jpeg": ".jpg",
    ".png": ".png",
    ".webp": ".webp",
    ".gif": ".gif",
    ".avif": ".avif",
}


class WallpaperItem(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    url: str = Field(min_length=1, max_length=1024)
    label: str = Field(default="", max_length=120)
    builtin: bool = False


class AuthWallpapersBody(BaseModel):
    items: list[WallpaperItem] = Field(default_factory=list, max_length=20)
    rotation_enabled: bool = True
    interval_seconds: int = Field(default=8, ge=3, le=300)
    order: Literal["sequential", "random"] = "sequential"
    blur_strength: int = Field(default=24, ge=0, le=48)


def _default_wallpapers() -> dict[str, Any]:
    raw = DEFAULT_SYSTEM_SETTINGS["auth_wallpapers"]
    return json.loads(json.dumps(raw))


def _is_safe_wp_url(url: str) -> bool:
    u = url.strip()
    return u.startswith(("/", "http://", "https://"))


def _normalize_wallpapers(raw: Any) -> dict[str, Any]:
    defaults = _default_wallpapers()
    if not isinstance(raw, dict):
        return defaults
    raw_items = raw.get("items")
    cleaned: list[dict[str, Any]] = []
    if isinstance(raw_items, list):
        for entry in raw_items[:20]:
            if not isinstance(entry, dict):
                continue
            url = str(entry.get("url") or "").strip()
            if not url or not _is_safe_wp_url(url):
                continue
            item_id = str(entry.get("id") or uuid4().hex[:12]).strip()[:64]
            label = str(entry.get("label") or "壁纸").strip()[:120]
            builtin = bool(entry.get("builtin", False))
            cleaned.append(
                {
                    "id": item_id,
                    "url": url,
                    "label": label,
                    "builtin": builtin,
                }
            )
    if not cleaned:
        cleaned = list(defaults["items"])
    order = raw.get("order")
    if order not in ("sequential", "random"):
        order = "sequential"
    try:
        interval = int(raw.get("interval_seconds", defaults["interval_seconds"]))
    except (TypeError, ValueError):
        interval = defaults["interval_seconds"]
    interval = max(3, min(300, interval))
    try:
        blur = int(raw.get("blur_strength", defaults["blur_strength"]))
    except (TypeError, ValueError):
        blur = defaults["blur_strength"]
    blur = max(0, min(48, blur))
    return {
        "items": cleaned,
        "rotation_enabled": bool(raw.get("rotation_enabled", True)),
        "interval_seconds": interval,
        "order": order,
        "blur_strength": blur,
    }


def _detect_image_ext(data: bytes, filename: str) -> str | None:
    if len(data) < 12:
        return None
    ext = _WP_EXT_MAP.get(Path(filename or "").suffix.lower())
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg" if ext in (".jpg", None) else ext
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis", b"mif1"):
        return ".avif"
    return None


@router.get("/wallpapers/files/{filename}")
async def serve_wallpaper_file(filename: str, request: Request):
    if not _WP_FILE_RE.match(filename):
        raise HTTPException(status_code=400, detail="Invalid wallpaper filename")
    kernel = request.app.state.kernel
    wp_dir = (kernel.data_dir / "wallpapers").resolve()
    target = (wp_dir / filename).resolve()
    if not str(target).startswith(str(wp_dir)) or not target.is_file():
        raise HTTPException(status_code=404, detail="Wallpaper not found")
    return FileResponse(target, headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.get("/system/wallpapers")
async def get_auth_wallpapers(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    raw = await kernel.get_system_setting("auth_wallpapers", _default_wallpapers())
    return _normalize_wallpapers(raw)


@router.put("/system/wallpapers")
async def put_auth_wallpapers(
    body: AuthWallpapersBody,
    request: Request,
    actor: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    prev = _normalize_wallpapers(
        await kernel.get_system_setting("auth_wallpapers", _default_wallpapers())
    )
    normalized = _normalize_wallpapers(body.model_dump())
    await kernel.set_system_setting("auth_wallpapers", normalized)

    # Clean up orphaned local uploads removed from the list
    kept_urls = {item["url"] for item in normalized["items"]}
    wp_dir = (kernel.data_dir / "wallpapers").resolve()
    prefix = "/api/wallpapers/files/"
    for item in prev["items"]:
        url = item["url"]
        if url.startswith(prefix) and url not in kept_urls:
            fname = url[len(prefix) :]
            if _WP_FILE_RE.match(fname):
                candidate = (wp_dir / fname).resolve()
                if str(candidate).startswith(str(wp_dir)) and candidate.is_file():
                    candidate.unlink(missing_ok=True)

    async with kernel.db.session() as session:
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="system.wallpapers_update",
                target_type="system",
                target_id="auth_wallpapers",
                detail_json={"count": len(normalized["items"])},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return normalized


@router.post("/system/wallpapers/upload")
async def upload_auth_wallpaper(
    request: Request,
    file: UploadFile = File(...),
    actor: User = Depends(require_admin),
):
    data = await file.read(_WP_MAX_BYTES + 1)
    if len(data) > _WP_MAX_BYTES:
        raise HTTPException(status_code=413, detail="壁纸文件超过 15 MiB 限制")
    ext = _detect_image_ext(data, file.filename or "")
    if ext is None:
        raise HTTPException(status_code=400, detail="仅支持 JPG、PNG、WEBP、GIF 或 AVIF 图片")

    kernel = request.app.state.kernel
    wp_dir = (kernel.data_dir / "wallpapers").resolve()
    wp_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{uuid4().hex}{ext}"
    (wp_dir / fname).write_bytes(data)

    current = _normalize_wallpapers(
        await kernel.get_system_setting("auth_wallpapers", _default_wallpapers())
    )
    if len(current["items"]) >= 20:
        (wp_dir / fname).unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="最多支持配置 20 张轮换壁纸")

    stem = Path(file.filename or "自定义壁纸").stem.strip()[:48] or "自定义壁纸"
    new_item = {
        "id": uuid4().hex[:12],
        "url": f"/api/wallpapers/files/{fname}",
        "label": stem,
        "builtin": False,
    }
    current["items"].append(new_item)
    await kernel.set_system_setting("auth_wallpapers", current)

    async with kernel.db.session() as session:
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="system.wallpapers_upload",
                target_type="system",
                target_id=new_item["id"],
                detail_json={"filename": fname, "label": stem},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return {"item": new_item, "config": current}


@router.post("/system/wallpapers/reset")
async def reset_auth_wallpapers(
    request: Request,
    actor: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    defaults = _default_wallpapers()
    await kernel.set_system_setting("auth_wallpapers", defaults)
    async with kernel.db.session() as session:
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="system.wallpapers_reset",
                target_type="system",
                target_id="auth_wallpapers",
                detail_json={},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return defaults


def _mask_db_url(url: str) -> str:
    if "@" not in url:
        return url
    prefix, rest = url.split("://", 1)
    _, host = rest.split("@", 1)
    return f"{prefix}://***@{host}"
