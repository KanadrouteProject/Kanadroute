"""User API Token (`sk-kr-...`) management endpoints with group binding & lifecycle controls."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db.models import ApiToken, AuditLog, ModelRoute, User, UserGroup
from ..security.rbac import require_user
from ..security.session import generate_api_key

router = APIRouter(prefix="/api/tokens", tags=["tokens"])


class TokenCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    group_id: str | None = None
    user_id: str | None = None
    quota_limit_micro: int | None = Field(default=None, ge=0)
    allowed_models: list[str] | None = None
    allowed_ips: list[str] | None = None
    rpm_limit: int | None = Field(default=None, ge=1, le=100000)
    allow_pinned_account: bool = False
    expires_at: datetime | None = None


class TokenPatchBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    status: str | None = None
    group_id: str | None = None
    quota_limit_micro: int | None = Field(default=None, ge=0)
    allowed_models: list[str] | None = None
    allowed_ips: list[str] | None = None
    rpm_limit: int | None = Field(default=None, ge=1, le=100000)
    allow_pinned_account: bool | None = None
    expires_at: datetime | None = None
    reset_used_quota: bool = False


def _normalize_str_list(
    values: list[str] | None, *, empty_as_none: bool = False
) -> list[str] | None:
    if values is None:
        return None
    seen: set[str] = set()
    out: list[str] = []
    for raw in values:
        item = str(raw).strip()
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    if empty_as_none and not out:
        return None
    return out


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _group_option_dto(g: UserGroup) -> dict[str, Any]:
    return {
        "id": g.id,
        "name": g.name,
        "description": g.description,
        "multiplier": g.multiplier,
        "allowed_plugins": g.allowed_plugins,
        "allowed_models": g.allowed_models,
        "is_default": g.is_default,
    }


def _dto(
    tok: ApiToken,
    groups_map: dict[str, UserGroup],
    users_map: dict[str, User],
) -> dict[str, Any]:
    owner = users_map.get(tok.user_id)
    explicit_grp = groups_map.get(tok.group_id) if tok.group_id else None
    owner_gid = owner.group_id if owner else None
    eff_gid = tok.group_id or owner_gid
    eff_grp = groups_map.get(eff_gid) if eff_gid else None

    exp_utc = _as_utc(tok.expires_at)
    is_expired = exp_utc is not None and exp_utc < datetime.now(timezone.utc)
    is_exhausted = tok.status == "exhausted" or (
        tok.quota_limit_micro is not None and tok.used_quota_micro >= tok.quota_limit_micro
    )

    return {
        "id": tok.id,
        "user_id": tok.user_id,
        "owner_username": owner.username if owner else None,
        "owner_group_id": owner_gid,
        "group_id": tok.group_id,
        "group_name": explicit_grp.name if explicit_grp else None,
        "group_multiplier": explicit_grp.multiplier if explicit_grp else None,
        "effective_group_id": eff_grp.id if eff_grp else eff_gid,
        "effective_group_name": eff_grp.name if eff_grp else "default",
        "effective_group_multiplier": eff_grp.multiplier if eff_grp else 1.0,
        "inherits_user_group": tok.group_id is None,
        "name": tok.name,
        "key_prefix": tok.key_prefix,
        "status": tok.status,
        "is_expired": is_expired,
        "is_exhausted": is_exhausted,
        "quota_limit_micro": tok.quota_limit_micro,
        "used_quota_micro": tok.used_quota_micro,
        "allowed_models": tok.allowed_models,
        "allowed_ips": tok.allowed_ips,
        "rpm_limit": tok.rpm_limit,
        "allow_pinned_account": tok.allow_pinned_account,
        "expires_at": exp_utc.isoformat() if exp_utc else None,
        "last_used_at": tok.last_used_at.isoformat() if tok.last_used_at else None,
        "created_at": tok.created_at.isoformat() if tok.created_at else None,
    }


@router.get("/options")
async def get_token_options(request: Request, user: User = Depends(require_user)):
    """Return available groups, hot-loaded models, and (for admins) users for token configuration."""
    kernel = request.app.state.kernel
    is_admin = user.role in ("admin", "root")

    async with kernel.db.session() as session:
        all_groups = (
            await session.execute(select(UserGroup).order_by(UserGroup.created_at.asc()))
        ).scalars().all()
        groups_map = {g.id: g for g in all_groups}

        if is_admin:
            groups_out = [_group_option_dto(g) for g in all_groups]
            all_users = (
                await session.execute(select(User).order_by(User.created_at.asc()))
            ).scalars().all()
            users_out = [
                {
                    "id": u.id,
                    "username": u.username,
                    "role": u.role,
                    "group_id": u.group_id,
                    "group_name": groups_map[u.group_id].name if u.group_id in groups_map else "default",
                }
                for u in all_users
            ]
            owner_group = None
        else:
            owner_group = groups_map.get(user.group_id or "") or next(
                (g for g in all_groups if g.is_default), None
            )
            groups_out = [_group_option_dto(owner_group)] if owner_group else []
            users_out = []

        routes = (
            await session.execute(select(ModelRoute).where(ModelRoute.enabled.is_(True)))
        ).scalars().all()

    allowed_plugins = (
        set(owner_group.allowed_plugins)
        if (not is_admin and owner_group and owner_group.allowed_plugins is not None)
        else None
    )
    allowed_models = (
        set(owner_group.allowed_models)
        if (not is_admin and owner_group and owner_group.allowed_models is not None)
        else None
    )

    models_map: dict[str, dict[str, Any]] = {}
    for rt in kernel.registry.active():
        pid = rt.manifest.id
        if allowed_plugins is not None and pid not in allowed_plugins:
            continue
        for m in await kernel.fetch_plugin_models(pid, force=False):
            if allowed_models is not None and m.id not in allowed_models:
                continue
            key = f"{pid}:{m.id}"
            models_map[key] = {
                "id": m.id,
                "display_name": m.display_name or m.id,
                "plugin_id": pid,
                "region": m.region or "default",
                "is_free_model": m.is_free_model,
            }

    for r in routes:
        if allowed_plugins is not None and r.plugin_id not in allowed_plugins:
            continue
        if allowed_models is not None and r.public_model_id not in allowed_models:
            continue
        key = f"{r.plugin_id}:{r.public_model_id}"
        if key not in models_map:
            models_map[key] = {
                "id": r.public_model_id,
                "display_name": r.public_model_id,
                "plugin_id": r.plugin_id,
                "region": r.region or "default",
                "is_free_model": r.is_free_model,
            }

    models_out = sorted(models_map.values(), key=lambda x: (x["plugin_id"], x["id"]))
    return {
        "can_select_any_group": is_admin,
        "user_group_id": user.group_id,
        "groups": groups_out,
        "models": models_out,
        "users": users_out,
    }


@router.get("")
async def list_tokens(
    request: Request,
    all_users: bool = False,
    group_id: str | None = None,
    status: str | None = None,
    search: str | None = None,
    user: User = Depends(require_user),
):
    kernel = request.app.state.kernel
    is_admin = user.role in ("admin", "root")
    async with kernel.db.session() as session:
        groups_map = {
            g.id: g for g in (await session.execute(select(UserGroup))).scalars().all()
        }
        users_map = {
            u.id: u for u in (await session.execute(select(User))).scalars().all()
        }
        stmt = select(ApiToken).order_by(ApiToken.created_at.desc())
        if not (all_users and is_admin):
            stmt = stmt.where(ApiToken.user_id == user.id)
        rows = (await session.execute(stmt)).scalars().all()

    items = [_dto(r, groups_map, users_map) for r in rows]
    if group_id:
        items = [
            it
            for it in items
            if it["group_id"] == group_id or it["effective_group_id"] == group_id
        ]
    if status:
        if status == "expired":
            items = [it for it in items if it["is_expired"]]
        elif status == "exhausted":
            items = [it for it in items if it["is_exhausted"]]
        elif status == "active":
            items = [
                it
                for it in items
                if it["status"] == "active" and not it["is_expired"] and not it["is_exhausted"]
            ]
        else:
            items = [it for it in items if it["status"] == status]
    if search and search.strip():
        q = search.strip().lower()
        items = [
            it
            for it in items
            if q in (it["name"] or "").lower()
            or q in (it["key_prefix"] or "").lower()
            or q in (it["owner_username"] or "").lower()
            or q in (it["effective_group_name"] or "").lower()
        ]
    return {"tokens": items}


@router.post("")
async def create_token(
    body: TokenCreateBody, request: Request, user: User = Depends(require_user)
):
    is_admin = user.role in ("admin", "root")
    if body.allow_pinned_account and not is_admin:
        raise HTTPException(status_code=403, detail="仅管理员可开启单账号直连")

    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        owner = user
        if body.user_id and body.user_id != user.id:
            if not is_admin:
                raise HTTPException(status_code=403, detail="仅管理员可为其他用户创建令牌")
            target_owner = await session.get(User, body.user_id)
            if target_owner is None:
                raise HTTPException(status_code=404, detail="目标用户不存在")
            owner = target_owner

        explicit_group_id: str | None = None
        if body.group_id is not None and body.group_id.strip() != "":
            gid = body.group_id.strip()
            grp = await session.get(UserGroup, gid)
            if grp is None:
                raise HTTPException(status_code=404, detail="所选分组不存在")
            if not is_admin and gid != owner.group_id:
                raise HTTPException(status_code=403, detail="普通用户仅可选择自身所属分组")
            explicit_group_id = gid

        full_key, prefix, key_hash = generate_api_key()
        encrypted = kernel.keystore.encrypt_text(full_key)
        kernel.redactor.register([full_key])
        tok = ApiToken(
            user_id=owner.id,
            group_id=explicit_group_id,
            name=body.name.strip(),
            key_prefix=prefix,
            key_hash=key_hash,
            key_encrypted=encrypted,
            quota_limit_micro=body.quota_limit_micro,
            allowed_models=_normalize_str_list(body.allowed_models, empty_as_none=False),
            allowed_ips=_normalize_str_list(body.allowed_ips, empty_as_none=True),
            rpm_limit=body.rpm_limit,
            allow_pinned_account=body.allow_pinned_account if is_admin else False,
            expires_at=_as_utc(body.expires_at),
        )
        session.add(tok)
        await session.flush()
        session.add(
            AuditLog(
                actor_user_id=user.id,
                action="token.create",
                target_type="token",
                target_id=tok.id,
                detail_json={
                    "name": tok.name,
                    "owner_user_id": owner.id,
                    "group_id": explicit_group_id,
                    "quota_limit_micro": tok.quota_limit_micro,
                    "rpm_limit": tok.rpm_limit,
                },
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
        await session.refresh(tok)
        groups_map = {
            g.id: g for g in (await session.execute(select(UserGroup))).scalars().all()
        }
        users_map = {
            u.id: u for u in (await session.execute(select(User))).scalars().all()
        }
    return {"token": _dto(tok, groups_map, users_map), "key": full_key}


@router.get("/{token_id}/reveal")
async def reveal_token(token_id: str, request: Request, user: User = Depends(require_user)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        tok = await session.get(ApiToken, token_id)
        if tok is None:
            raise HTTPException(status_code=404, detail="Token not found")
        if tok.user_id != user.id and user.role not in ("admin", "root"):
            raise HTTPException(status_code=403, detail="Forbidden")
        raw = kernel.keystore.decrypt_text(tok.key_encrypted)
    return {"key": raw}


@router.patch("/{token_id}")
async def patch_token(
    token_id: str,
    body: TokenPatchBody,
    request: Request,
    user: User = Depends(require_user),
):
    is_admin = user.role in ("admin", "root")
    fields = body.model_fields_set
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        tok = await session.get(ApiToken, token_id)
        if tok is None:
            raise HTTPException(status_code=404, detail="Token not found")
        if tok.user_id != user.id and not is_admin:
            raise HTTPException(status_code=403, detail="Forbidden")
        owner = await session.get(User, tok.user_id)

        changed: dict[str, Any] = {}
        if "name" in fields and body.name is not None:
            tok.name = body.name.strip()
            changed["name"] = tok.name

        if "status" in fields and body.status in ("active", "disabled"):
            tok.status = body.status
            changed["status"] = tok.status

        if "group_id" in fields:
            raw_gid = (body.group_id or "").strip()
            if not raw_gid:
                tok.group_id = None
                changed["group_id"] = None
            else:
                grp = await session.get(UserGroup, raw_gid)
                if grp is None:
                    raise HTTPException(status_code=404, detail="所选分组不存在")
                if not is_admin and (owner is None or raw_gid != owner.group_id):
                    raise HTTPException(status_code=403, detail="普通用户仅可选择自身所属分组")
                tok.group_id = raw_gid
                changed["group_id"] = raw_gid

        if "quota_limit_micro" in fields:
            tok.quota_limit_micro = body.quota_limit_micro
            changed["quota_limit_micro"] = tok.quota_limit_micro
            if tok.status == "exhausted" and (
                tok.quota_limit_micro is None or tok.quota_limit_micro > tok.used_quota_micro
            ):
                tok.status = "active"
                changed["status"] = "active"

        if "allowed_models" in fields:
            tok.allowed_models = _normalize_str_list(body.allowed_models, empty_as_none=False)
            changed["allowed_models_count"] = (
                len(tok.allowed_models) if tok.allowed_models is not None else None
            )

        if "allowed_ips" in fields:
            tok.allowed_ips = _normalize_str_list(body.allowed_ips, empty_as_none=True)
            changed["allowed_ips_count"] = (
                len(tok.allowed_ips) if tok.allowed_ips is not None else None
            )

        if "rpm_limit" in fields:
            tok.rpm_limit = body.rpm_limit
            changed["rpm_limit"] = tok.rpm_limit

        if "allow_pinned_account" in fields and body.allow_pinned_account is not None:
            if not is_admin:
                raise HTTPException(status_code=403, detail="仅管理员可修改单账号直连权限")
            tok.allow_pinned_account = body.allow_pinned_account
            changed["allow_pinned_account"] = tok.allow_pinned_account

        if "expires_at" in fields:
            tok.expires_at = _as_utc(body.expires_at)
            changed["expires_at"] = tok.expires_at.isoformat() if tok.expires_at else None

        if body.reset_used_quota:
            if not is_admin:
                raise HTTPException(status_code=403, detail="仅管理员可清零令牌已用额度")
            tok.used_quota_micro = 0
            if tok.status == "exhausted":
                tok.status = "active"
            changed["reset_used_quota"] = True

        session.add(
            AuditLog(
                actor_user_id=user.id,
                action="token.update",
                target_type="token",
                target_id=tok.id,
                detail_json=changed,
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
        await session.refresh(tok)
        groups_map = {
            g.id: g for g in (await session.execute(select(UserGroup))).scalars().all()
        }
        users_map = {
            u.id: u for u in (await session.execute(select(User))).scalars().all()
        }
        return {"token": _dto(tok, groups_map, users_map)}


@router.post("/{token_id}/rotate")
async def rotate_token(token_id: str, request: Request, user: User = Depends(require_user)):
    """Rotate token secret key while preserving all group, quota, and policy bindings."""
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        tok = await session.get(ApiToken, token_id)
        if tok is None:
            raise HTTPException(status_code=404, detail="Token not found")
        if tok.user_id != user.id and user.role not in ("admin", "root"):
            raise HTTPException(status_code=403, detail="Forbidden")

        full_key, prefix, key_hash = generate_api_key()
        tok.key_prefix = prefix
        tok.key_hash = key_hash
        tok.key_encrypted = kernel.keystore.encrypt_text(full_key)
        kernel.redactor.register([full_key])
        session.add(
            AuditLog(
                actor_user_id=user.id,
                action="token.rotate",
                target_type="token",
                target_id=tok.id,
                detail_json={"name": tok.name, "new_prefix": prefix},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
        await session.refresh(tok)
        groups_map = {
            g.id: g for g in (await session.execute(select(UserGroup))).scalars().all()
        }
        users_map = {
            u.id: u for u in (await session.execute(select(User))).scalars().all()
        }
    return {"token": _dto(tok, groups_map, users_map), "key": full_key}


@router.delete("/{token_id}")
async def delete_token(token_id: str, request: Request, user: User = Depends(require_user)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        tok = await session.get(ApiToken, token_id)
        if tok is None:
            raise HTTPException(status_code=404, detail="Token not found")
        if tok.user_id != user.id and user.role not in ("admin", "root"):
            raise HTTPException(status_code=403, detail="Forbidden")
        tname = tok.name
        await session.delete(tok)
        session.add(
            AuditLog(
                actor_user_id=user.id,
                action="token.delete",
                target_type="token",
                target_id=token_id,
                detail_json={"name": tname},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return {"ok": True}
