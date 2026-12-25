"""Admin endpoints for Users, UserGroups, and Redemption Codes."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..db.models import ApiToken, AuditLog, BillingLedger, RedemptionCode, User, UserGroup
from ..security.password import hash_password
from ..security.rbac import require_admin

router = APIRouter(prefix="/api/admin", tags=["admin-users"])


class UserCreateBody(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    email: str | None = None
    role: str = "user"
    status: str = "active"
    group_id: str | None = None
    quota_micro: int = 1_000_000


class UserPatchBody(BaseModel):
    email: str | None = None
    role: str | None = None
    status: str | None = None
    group_id: str | None = None
    password: str | None = None
    quota_delta_micro: int | None = None
    quota_micro: int | None = None
    quota_remark: str = "管理员额度调整"


class GroupBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str = ""
    multiplier: float = Field(default=1.0, ge=0.0, le=100.0)
    allowed_plugins: list[str] | None = None
    allowed_models: list[str] | None = None
    is_default: bool = False


class GroupPatchBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = None
    multiplier: float | None = Field(default=None, ge=0.0, le=100.0)
    allowed_plugins: list[str] | None = None
    allowed_models: list[str] | None = None
    is_default: bool | None = None


class RedemptionCreateBody(BaseModel):
    name: str = Field(default="Batch Credits", max_length=120)
    quota_micro: int = Field(gt=0)
    count: int = Field(default=1, ge=1, le=200)


def _normalize_str_list(values: list[str] | None) -> list[str] | None:
    if values is None:
        return None
    seen: set[str] = set()
    out: list[str] = []
    for raw in values:
        item = str(raw).strip()
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


async def _resolve_default_group(session) -> UserGroup | None:
    grp = (
        await session.execute(select(UserGroup).where(UserGroup.is_default.is_(True)))
    ).scalar_one_or_none()
    if grp is None:
        grp = (
            await session.execute(select(UserGroup).order_by(UserGroup.created_at.asc()))
        ).scalars().first()
    return grp


async def _active_root_count(session) -> int:
    return int(
        (
            await session.execute(
                select(func.count(User.id)).where(
                    User.role == "root", User.status == "active"
                )
            )
        ).scalar()
        or 0
    )


def _group_dto(g: UserGroup, member_count: int = 0) -> dict[str, Any]:
    return {
        "id": g.id,
        "name": g.name,
        "description": g.description,
        "multiplier": g.multiplier,
        "allowed_plugins": g.allowed_plugins,
        "allowed_models": g.allowed_models,
        "is_default": g.is_default,
        "member_count": member_count,
        "created_at": g.created_at.isoformat() if g.created_at else None,
    }


@router.get("/users")
async def list_users(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        groups = {
            g.id: g for g in (await session.execute(select(UserGroup))).scalars().all()
        }
        users = (
            await session.execute(select(User).order_by(User.created_at.desc()))
        ).scalars().all()
        tok_rows = (
            await session.execute(
                select(ApiToken.user_id, ApiToken.status, func.count(ApiToken.id)).group_by(
                    ApiToken.user_id, ApiToken.status
                )
            )
        ).all()
    tok_total: dict[str, int] = {}
    tok_active: dict[str, int] = {}
    for uid, st, cnt in tok_rows:
        tok_total[uid] = tok_total.get(uid, 0) + int(cnt)
        if st == "active":
            tok_active[uid] = tok_active.get(uid, 0) + int(cnt)
    return {
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "role": u.role,
                "status": u.status,
                "group_id": u.group_id,
                "group_name": groups[u.group_id].name if u.group_id in groups else "default",
                "group_multiplier": groups[u.group_id].multiplier if u.group_id in groups else 1.0,
                "token_count": tok_total.get(u.id, 0),
                "active_token_count": tok_active.get(u.id, 0),
                "quota_micro": u.quota_micro,
                "used_quota_micro": u.used_quota_micro,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in users
        ]
    }


@router.post("/users")
async def create_user(
    body: UserCreateBody, request: Request, actor: User = Depends(require_admin)
):
    if body.role in ("root", "admin") and actor.role != "root":
        raise HTTPException(status_code=403, detail="Only root can create admin or root users")
    if body.status not in ("active", "disabled"):
        raise HTTPException(status_code=400, detail="Invalid user status")
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        uname = body.username.strip()
        exists = (
            await session.execute(select(User).where(User.username == uname))
        ).scalar_one_or_none()
        if exists:
            raise HTTPException(status_code=409, detail="Username already exists")

        resolved_group_id: str | None = None
        if body.group_id:
            grp = await session.get(UserGroup, body.group_id)
            if grp is None:
                raise HTTPException(status_code=404, detail="Group not found")
            resolved_group_id = grp.id
        else:
            default_grp = await _resolve_default_group(session)
            resolved_group_id = default_grp.id if default_grp else None

        user = User(
            username=uname,
            email=(body.email or "").strip() or None,
            password_hash=hash_password(body.password),
            role=body.role if body.role in ("user", "admin", "root") else "user",
            status=body.status,
            group_id=resolved_group_id,
            quota_micro=body.quota_micro,
        )
        session.add(user)
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="user.create",
                target_type="user",
                target_id=uname,
                detail_json={
                    "role": user.role,
                    "status": user.status,
                    "group_id": resolved_group_id,
                    "quota_micro": user.quota_micro,
                },
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
        return {"id": user.id, "username": user.username, "role": user.role}


@router.patch("/users/{user_id}")
async def patch_user(
    user_id: str,
    body: UserPatchBody,
    request: Request,
    actor: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        user = await session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")
        if user.role == "root" and actor.role != "root":
            raise HTTPException(status_code=403, detail="Only root can modify root users")

        changed: dict[str, Any] = {}
        if body.role is not None and body.role != user.role:
            if actor.role != "root":
                raise HTTPException(status_code=403, detail="Only root can change user roles")
            if user_id == actor.id:
                raise HTTPException(status_code=400, detail="不能修改自己的角色")
            if body.role not in ("user", "admin", "root"):
                raise HTTPException(status_code=400, detail="Invalid role")
            if user.role == "root" and user.status == "active" and await _active_root_count(session) <= 1:
                raise HTTPException(status_code=400, detail="必须保留至少一个活跃的 Root 管理员")
            user.role = body.role
            changed["role"] = body.role

        if body.email is not None:
            new_email = body.email.strip() or None
            if new_email != user.email:
                user.email = new_email
                changed["email"] = new_email

        if body.status is not None and body.status != user.status:
            if body.status not in ("active", "disabled"):
                raise HTTPException(status_code=400, detail="Invalid status")
            if user_id == actor.id and body.status == "disabled":
                raise HTTPException(status_code=400, detail="不能停用当前登录的账号")
            if user.role == "root" and body.status == "disabled" and await _active_root_count(session) <= 1:
                raise HTTPException(status_code=400, detail="必须保留至少一个活跃的 Root 管理员")
            user.status = body.status
            changed["status"] = body.status

        if body.group_id is not None:
            if body.group_id == "":
                default_grp = await _resolve_default_group(session)
                user.group_id = default_grp.id if default_grp else None
            else:
                grp = await session.get(UserGroup, body.group_id)
                if grp is None:
                    raise HTTPException(status_code=404, detail="Group not found")
                user.group_id = grp.id
            changed["group_id"] = user.group_id

        if body.password is not None and body.password != "":
            if len(body.password) < 6:
                raise HTTPException(status_code=400, detail="新密码长度至少 6 位")
            user.password_hash = hash_password(body.password)
            changed["password_reset"] = True

        if body.quota_delta_micro is not None:
            if body.quota_delta_micro != 0:
                user.quota_micro += body.quota_delta_micro
                session.add(
                    BillingLedger(
                        user_id=user.id,
                        kind="admin_adjust",
                        delta_micro=body.quota_delta_micro,
                        balance_after_micro=user.quota_micro,
                        remark=body.quota_remark or "管理员额度增减",
                    )
                )
                changed["quota_delta_micro"] = body.quota_delta_micro
        elif body.quota_micro is not None:
            delta = body.quota_micro - user.quota_micro
            if delta != 0:
                user.quota_micro = body.quota_micro
                session.add(
                    BillingLedger(
                        user_id=user.id,
                        kind="admin_set",
                        delta_micro=delta,
                        balance_after_micro=user.quota_micro,
                        remark=body.quota_remark or "管理员直接设定余额",
                    )
                )
                changed["quota_micro"] = body.quota_micro

        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="user.update",
                target_type="user",
                target_id=user_id,
                detail_json=changed,
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
        return {"ok": True, "quota_micro": user.quota_micro}


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: str, request: Request, actor: User = Depends(require_admin)
):
    if user_id == actor.id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        user = await session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")
        if user.role == "root" and actor.role != "root":
            raise HTTPException(status_code=403, detail="Cannot delete root user")
        if user.role == "root" and user.status == "active" and await _active_root_count(session) <= 1:
            raise HTTPException(status_code=400, detail="必须保留至少一个活跃的 Root 管理员")
        uname = user.username
        await session.delete(user)
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="user.delete",
                target_type="user",
                target_id=user_id,
                detail_json={"username": uname},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return {"ok": True}


@router.get("/groups")
async def list_groups(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        groups = (
            await session.execute(select(UserGroup).order_by(UserGroup.created_at.asc()))
        ).scalars().all()
        counts_rows = (
            await session.execute(
                select(User.group_id, func.count(User.id)).group_by(User.group_id)
            )
        ).all()
        counts = {gid: int(cnt) for gid, cnt in counts_rows if gid}
    return {
        "groups": [_group_dto(g, counts.get(g.id, 0)) for g in groups]
    }


@router.get("/groups/{group_id}")
async def get_group(group_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        grp = await session.get(UserGroup, group_id)
        if grp is None:
            raise HTTPException(status_code=404, detail="Group not found")
        members = (
            await session.execute(
                select(User)
                .where(User.group_id == group_id)
                .order_by(User.created_at.desc())
                .limit(100)
            )
        ).scalars().all()
        total_members = int(
            (
                await session.execute(
                    select(func.count(User.id)).where(User.group_id == group_id)
                )
            ).scalar()
            or 0
        )
    return {
        "group": _group_dto(grp, total_members),
        "members": [
            {
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "role": u.role,
                "status": u.status,
                "quota_micro": u.quota_micro,
            }
            for u in members
        ],
    }


@router.post("/groups")
async def create_group(
    body: GroupBody, request: Request, actor: User = Depends(require_admin)
):
    kernel = request.app.state.kernel
    name = body.name.strip()
    async with kernel.db.session() as session:
        exists = (
            await session.execute(select(UserGroup).where(UserGroup.name == name))
        ).scalar_one_or_none()
        if exists:
            raise HTTPException(status_code=409, detail="分组名称已存在")
        if body.is_default:
            for g in (await session.execute(select(UserGroup))).scalars().all():
                g.is_default = False
        grp = UserGroup(
            name=name,
            description=body.description.strip(),
            multiplier=body.multiplier,
            allowed_plugins=_normalize_str_list(body.allowed_plugins),
            allowed_models=_normalize_str_list(body.allowed_models),
            is_default=body.is_default,
        )
        session.add(grp)
        await session.flush()
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="group.create",
                target_type="group",
                target_id=grp.id,
                detail_json={
                    "name": grp.name,
                    "multiplier": grp.multiplier,
                    "is_default": grp.is_default,
                    "allowed_plugins": grp.allowed_plugins,
                    "allowed_models_count": (
                        len(grp.allowed_models) if grp.allowed_models is not None else None
                    ),
                },
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
        return _group_dto(grp, 0)


@router.patch("/groups/{group_id}")
async def update_group(
    group_id: str,
    body: GroupPatchBody,
    request: Request,
    actor: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    fields = body.model_fields_set
    async with kernel.db.session() as session:
        grp = await session.get(UserGroup, group_id)
        if grp is None:
            raise HTTPException(status_code=404, detail="Group not found")

        if "name" in fields and body.name is not None:
            new_name = body.name.strip()
            if new_name != grp.name:
                dup = (
                    await session.execute(
                        select(UserGroup).where(UserGroup.name == new_name)
                    )
                ).scalar_one_or_none()
                if dup is not None and dup.id != grp.id:
                    raise HTTPException(status_code=409, detail="分组名称已存在")
                grp.name = new_name

        if "description" in fields and body.description is not None:
            grp.description = body.description.strip()
        if "multiplier" in fields and body.multiplier is not None:
            grp.multiplier = body.multiplier
        if "allowed_plugins" in fields:
            grp.allowed_plugins = _normalize_str_list(body.allowed_plugins)
        if "allowed_models" in fields:
            grp.allowed_models = _normalize_str_list(body.allowed_models)

        if "is_default" in fields and body.is_default is not None:
            if body.is_default:
                for g in (await session.execute(select(UserGroup))).scalars().all():
                    g.is_default = g.id == grp.id
            elif grp.is_default:
                other_default = (
                    await session.execute(
                        select(UserGroup).where(
                            UserGroup.id != grp.id, UserGroup.is_default.is_(True)
                        )
                    )
                ).scalar_one_or_none()
                if other_default is None:
                    raise HTTPException(status_code=400, detail="必须保留至少一个默认分组")
                grp.is_default = False

        member_count = int(
            (
                await session.execute(
                    select(func.count(User.id)).where(User.group_id == group_id)
                )
            ).scalar()
            or 0
        )
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="group.update",
                target_type="group",
                target_id=grp.id,
                detail_json={
                    "name": grp.name,
                    "multiplier": grp.multiplier,
                    "is_default": grp.is_default,
                    "allowed_plugins": grp.allowed_plugins,
                    "allowed_models_count": (
                        len(grp.allowed_models) if grp.allowed_models is not None else None
                    ),
                },
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
        return {"ok": True, "group": _group_dto(grp, member_count)}


@router.delete("/groups/{group_id}")
async def delete_group(
    group_id: str, request: Request, actor: User = Depends(require_admin)
):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        grp = await session.get(UserGroup, group_id)
        if grp is None:
            raise HTTPException(status_code=404, detail="Group not found")
        if grp.is_default:
            raise HTTPException(status_code=400, detail="无法删除默认分组，请先将其他分组设为默认")

        default_grp = (
            await session.execute(
                select(UserGroup).where(
                    UserGroup.id != group_id, UserGroup.is_default.is_(True)
                )
            )
        ).scalar_one_or_none()
        if default_grp is None:
            default_grp = (
                await session.execute(
                    select(UserGroup).where(UserGroup.id != group_id)
                )
            ).scalars().first()

        members = (
            await session.execute(select(User).where(User.group_id == group_id))
        ).scalars().all()
        reassigned = len(members)
        for u in members:
            u.group_id = default_grp.id if default_grp else None

        gname = grp.name
        await session.delete(grp)
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="group.delete",
                target_type="group",
                target_id=group_id,
                detail_json={"name": gname, "reassigned_users": reassigned},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return {"ok": True, "reassigned_users": reassigned}


@router.get("/redemptions")
async def list_redemptions(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        rows = (
            await session.execute(select(RedemptionCode).order_by(RedemptionCode.created_at.desc()).limit(200))
        ).scalars().all()
    return {
        "codes": [
            {
                "id": r.id,
                "code": r.code,
                "name": r.name,
                "quota_micro": r.quota_micro,
                "status": r.status,
                "used_by_user_id": r.used_by_user_id,
                "used_at": r.used_at.isoformat() if r.used_at else None,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.post("/redemptions")
async def create_redemptions(
    body: RedemptionCreateBody, request: Request, actor: User = Depends(require_admin)
):
    kernel = request.app.state.kernel
    created: list[dict[str, Any]] = []
    async with kernel.db.session() as session:
        for _ in range(body.count):
            code = f"KR-{secrets.token_hex(4).upper()}-{secrets.token_hex(4).upper()}"
            row = RedemptionCode(
                code=code,
                name=body.name,
                quota_micro=body.quota_micro,
                created_by_user_id=actor.id,
            )
            session.add(row)
            created.append({"code": code, "name": body.name, "quota_micro": body.quota_micro})
        await session.commit()
    return {"codes": created}
