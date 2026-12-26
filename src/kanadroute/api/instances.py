"""Instance API keys, remote instance registry, and local instance identity."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from .. import __version__
from ..db.models import AuditLog, InstanceApiKey, RemoteInstance, User, utcnow
from ..kernel.instance_proxy import probe_remote_instance
from ..security.instance_keys import generate_instance_api_key, normalize_remote_base_url
from ..security.rbac import require_admin

router = APIRouter(prefix="/api/instance", tags=["instance"])


class InstanceKeyCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    expires_at: datetime | None = None


class RemoteInstanceCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    base_url: str = Field(min_length=1, max_length=512)
    api_key: str = Field(min_length=8, max_length=256)


class RemoteInstancePatchBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    api_key: str | None = Field(default=None, min_length=8, max_length=256)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _key_dto(row: InstanceApiKey) -> dict[str, Any]:
    status = row.status
    if status == "active" and row.expires_at is not None:
        expires = _as_utc(row.expires_at)
        if expires is not None and expires <= datetime.now(timezone.utc):
            status = "expired"
    return {
        "id": row.id,
        "name": row.name,
        "key_prefix": row.key_prefix,
        "status": status,
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
        "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _remote_dto(row: RemoteInstance) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "base_url": row.base_url,
        "api_key_prefix": row.api_key_prefix,
        "status": row.status,
        "last_checked_at": row.last_checked_at.isoformat() if row.last_checked_at else None,
        "last_error": row.last_error,
        "remote_name": row.remote_name,
        "remote_version": row.remote_version,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


async def _audit(request: Request, actor: User, action: str, target_type: str, target_id: str, detail: dict) -> None:
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                detail_json=detail,
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()


@router.get("/info")
async def instance_info(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    return {
        "service": "kanadroute",
        "name": await kernel.get_system_setting("site_name", "Kanadroute"),
        "version": __version__,
        "instance_id": await kernel.get_system_setting("instance_id", ""),
    }


@router.get("/keys")
async def list_instance_keys(request: Request, _: User = Depends(require_admin)):
    if getattr(request.state, "instance_api_key_id", None):
        raise HTTPException(status_code=403, detail="实例 API 密钥不能管理本机密钥")
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        rows = (
            await session.execute(select(InstanceApiKey).order_by(InstanceApiKey.created_at.desc()))
        ).scalars().all()
    return {"keys": [_key_dto(r) for r in rows]}


@router.post("/keys")
async def create_instance_key(
    body: InstanceKeyCreateBody, request: Request, actor: User = Depends(require_admin)
):
    if getattr(request.state, "instance_api_key_id", None):
        raise HTTPException(status_code=403, detail="实例 API 密钥不能签发新密钥")
    kernel = request.app.state.kernel
    raw, prefix, digest = generate_instance_api_key()
    kernel.redactor.register([raw])
    row = InstanceApiKey(
        name=body.name.strip(),
        key_prefix=prefix,
        key_hash=digest,
        expires_at=_as_utc(body.expires_at),
        created_by_user_id=actor.id,
    )
    async with kernel.db.session() as session:
        session.add(row)
        await session.commit()
        await session.refresh(row)
    await _audit(
        request,
        actor,
        "instance_key.create",
        "instance_api_key",
        row.id,
        {"name": row.name, "prefix": row.key_prefix},
    )
    return {"key": _key_dto(row), "secret": raw}


@router.post("/keys/{key_id}/revoke")
async def revoke_instance_key(key_id: str, request: Request, actor: User = Depends(require_admin)):
    if getattr(request.state, "instance_api_key_id", None):
        raise HTTPException(status_code=403, detail="实例 API 密钥不能吊销本机密钥")
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        row = await session.get(InstanceApiKey, key_id)
        if row is None:
            raise HTTPException(status_code=404, detail="实例密钥不存在")
        row.status = "revoked"
        row.revoked_at = utcnow()
        await session.commit()
        await session.refresh(row)
    await _audit(request, actor, "instance_key.revoke", "instance_api_key", key_id, {"name": row.name})
    return {"key": _key_dto(row)}


@router.get("/remotes")
async def list_remote_instances(request: Request, _: User = Depends(require_admin)):
    if getattr(request.state, "instance_api_key_id", None):
        raise HTTPException(status_code=403, detail="实例 API 密钥不能查看远程实例登记")
    kernel = request.app.state.kernel
    site_name = await kernel.get_system_setting("site_name", "Kanadroute")
    async with kernel.db.session() as session:
        rows = (
            await session.execute(select(RemoteInstance).order_by(RemoteInstance.created_at.asc()))
        ).scalars().all()
    return {
        "local": {
            "id": "local",
            "name": site_name,
            "status": "online",
        },
        "remotes": [_remote_dto(r) for r in rows],
    }


@router.post("/remotes")
async def create_remote_instance(
    body: RemoteInstanceCreateBody, request: Request, actor: User = Depends(require_admin)
):
    if getattr(request.state, "instance_api_key_id", None):
        raise HTTPException(status_code=403, detail="实例 API 密钥不能登记远程实例")
    try:
        base_url = normalize_remote_base_url(body.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    api_key = body.api_key.strip()
    if not api_key.startswith("kr-inst-"):
        raise HTTPException(status_code=400, detail="请填写远程实例签发的 kr-inst- API 密钥")

    kernel = request.app.state.kernel
    kernel.redactor.register([api_key])
    probe_error: str | None = None
    probe: dict[str, Any] | None = None
    status = "unknown"
    try:
        probe = await probe_remote_instance(base_url, api_key)
        status = "online"
    except HTTPException as exc:
        probe_error = str(exc.detail)
        status = "auth_failed" if exc.status_code == 401 else "offline"

    prefix = f"{api_key[:16]}...{api_key[-4:]}" if len(api_key) > 20 else "kr-inst-****"
    row = RemoteInstance(
        name=body.name.strip(),
        base_url=base_url,
        api_key_encrypted=kernel.keystore.encrypt_text(api_key),
        api_key_prefix=prefix,
        status=status,
        last_checked_at=utcnow(),
        last_error=probe_error,
        remote_name=str(probe.get("name")) if probe else None,
        remote_version=str(probe.get("version")) if probe else None,
    )
    async with kernel.db.session() as session:
        session.add(row)
        await session.commit()
        await session.refresh(row)
    await _audit(
        request,
        actor,
        "remote_instance.create",
        "remote_instance",
        row.id,
        {"name": row.name, "base_url": row.base_url, "status": row.status},
    )
    return {"remote": _remote_dto(row)}


@router.patch("/remotes/{remote_id}")
async def patch_remote_instance(
    remote_id: str,
    body: RemoteInstancePatchBody,
    request: Request,
    actor: User = Depends(require_admin),
):
    if getattr(request.state, "instance_api_key_id", None):
        raise HTTPException(status_code=403, detail="实例 API 密钥不能修改远程实例登记")
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        row = await session.get(RemoteInstance, remote_id)
        if row is None:
            raise HTTPException(status_code=404, detail="远程实例不存在")
        if body.name is not None:
            row.name = body.name.strip()
        if body.base_url is not None:
            try:
                row.base_url = normalize_remote_base_url(body.base_url)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if body.api_key is not None:
            api_key = body.api_key.strip()
            if not api_key.startswith("kr-inst-"):
                raise HTTPException(status_code=400, detail="请填写远程实例签发的 kr-inst- API 密钥")
            kernel.redactor.register([api_key])
            row.api_key_encrypted = kernel.keystore.encrypt_text(api_key)
            row.api_key_prefix = f"{api_key[:16]}...{api_key[-4:]}" if len(api_key) > 20 else "kr-inst-****"
        await session.commit()
        await session.refresh(row)
        snapshot = _remote_dto(row)
        probe_url = row.base_url
        probe_key = kernel.keystore.decrypt_text(row.api_key_encrypted)

    try:
        probe = await probe_remote_instance(probe_url, probe_key)
        async with kernel.db.session() as session:
            stored = await session.get(RemoteInstance, remote_id)
            if stored is not None:
                stored.status = "online"
                stored.last_error = None
                stored.last_checked_at = utcnow()
                stored.remote_name = str(probe.get("name") or "")
                stored.remote_version = str(probe.get("version") or "")
                await session.commit()
                await session.refresh(stored)
                snapshot = _remote_dto(stored)
    except HTTPException as exc:
        async with kernel.db.session() as session:
            stored = await session.get(RemoteInstance, remote_id)
            if stored is not None:
                stored.status = "auth_failed" if exc.status_code == 401 else "offline"
                stored.last_error = str(exc.detail)
                stored.last_checked_at = utcnow()
                await session.commit()
                await session.refresh(stored)
                snapshot = _remote_dto(stored)

    await _audit(request, actor, "remote_instance.update", "remote_instance", remote_id, {"name": snapshot["name"]})
    return {"remote": snapshot}


@router.post("/remotes/{remote_id}/check")
async def check_remote_instance(remote_id: str, request: Request, _: User = Depends(require_admin)):
    if getattr(request.state, "instance_api_key_id", None):
        raise HTTPException(status_code=403, detail="实例 API 密钥不能探测远程实例")
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        row = await session.get(RemoteInstance, remote_id)
        if row is None:
            raise HTTPException(status_code=404, detail="远程实例不存在")
        base_url = row.base_url
        api_key = kernel.keystore.decrypt_text(row.api_key_encrypted)

    try:
        probe = await probe_remote_instance(base_url, api_key)
        status = "online"
        error = None
    except HTTPException as exc:
        probe = None
        status = "auth_failed" if exc.status_code == 401 else "offline"
        error = str(exc.detail)

    async with kernel.db.session() as session:
        stored = await session.get(RemoteInstance, remote_id)
        if stored is None:
            raise HTTPException(status_code=404, detail="远程实例不存在")
        stored.status = status
        stored.last_error = error
        stored.last_checked_at = utcnow()
        if probe:
            stored.remote_name = str(probe.get("name") or "")
            stored.remote_version = str(probe.get("version") or "")
        await session.commit()
        await session.refresh(stored)
        dto = _remote_dto(stored)
    if error:
        raise HTTPException(status_code=502 if status == "offline" else 401, detail=error)
    return {"remote": dto}


@router.delete("/remotes/{remote_id}")
async def delete_remote_instance(remote_id: str, request: Request, actor: User = Depends(require_admin)):
    if getattr(request.state, "instance_api_key_id", None):
        raise HTTPException(status_code=403, detail="实例 API 密钥不能删除远程实例登记")
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        row = await session.get(RemoteInstance, remote_id)
        if row is None:
            raise HTTPException(status_code=404, detail="远程实例不存在")
        name = row.name
        await session.delete(row)
        await session.commit()
    await _audit(request, actor, "remote_instance.delete", "remote_instance", remote_id, {"name": name})
    return {"ok": True}
