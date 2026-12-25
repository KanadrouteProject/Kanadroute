"""Authentication, root bootstrap, registration, and profile endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..db.engine import DEFAULT_SYSTEM_SETTINGS
from ..db.models import User, UserGroup
from ..security.password import hash_password, verify_password
from ..security.rbac import require_user
from ..security.session import (
    clear_session_cookie,
    create_session_token,
    set_session_cookie,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SetupRootBody(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    email: str | None = None


class LoginBody(BaseModel):
    username: str
    password: str


class PasswordChangeBody(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6, max_length=128)


def _user_dto(user: User, group_name: str = "default") -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "role": user.role,
        "status": user.status,
        "group_id": user.group_id,
        "group_name": group_name,
        "quota_micro": user.quota_micro,
        "used_quota_micro": user.used_quota_micro,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.get("/bootstrap")
async def bootstrap(request: Request):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        user_count = (await session.execute(select(func.count(User.id)))).scalar() or 0
    default_wp = DEFAULT_SYSTEM_SETTINGS["auth_wallpapers"]
    raw_wp = await kernel.get_system_setting("auth_wallpapers", default_wp)
    items = raw_wp.get("items") if isinstance(raw_wp, dict) else None
    if not isinstance(items, list) or not items:
        raw_wp = default_wp
    return {
        "initialized": user_count > 0,
        "allow_registration": bool(await kernel.get_system_setting("allow_registration", False)),
        "site_name": await kernel.get_system_setting("site_name", "Kanadroute"),
        "site_subtitle": await kernel.get_system_setting(
            "site_subtitle", "统一微内核 2OAPI 网关"
        ),
        "auth_wallpapers": raw_wp,
    }


@router.post("/setup-root")
async def setup_root(body: SetupRootBody, request: Request, response: Response):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        user_count = (await session.execute(select(func.count(User.id)))).scalar() or 0
        if user_count > 0:
            raise HTTPException(status_code=409, detail="Root account already initialized")
        default_group = (
            await session.execute(select(UserGroup).where(UserGroup.is_default.is_(True)))
        ).scalar_one_or_none()
        user = User(
            username=body.username.strip(),
            email=body.email,
            password_hash=hash_password(body.password),
            role="root",
            status="active",
            group_id=default_group.id if default_group else None,
            quota_micro=1_000_000_000,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        gname = default_group.name if default_group else "default"

    tok = create_session_token(
        kernel.session_secret, user_id=user.id, username=user.username, role=user.role
    )
    set_session_cookie(response, tok, secure=request.url.scheme == "https")
    return {"token": tok, "user": _user_dto(user, gname)}


@router.post("/register")
async def register(body: SetupRootBody, request: Request, response: Response):
    kernel = request.app.state.kernel
    allow = bool(await kernel.get_system_setting("allow_registration", False))
    if not allow:
        raise HTTPException(status_code=403, detail="Public registration is disabled")
    initial_quota = int(await kernel.get_system_setting("initial_user_quota_micro", 1_000_000))
    async with kernel.db.session() as session:
        exists = (
            await session.execute(select(User).where(User.username == body.username.strip()))
        ).scalar_one_or_none()
        if exists is not None:
            raise HTTPException(status_code=409, detail="Username already exists")
        default_group = (
            await session.execute(select(UserGroup).where(UserGroup.is_default.is_(True)))
        ).scalar_one_or_none()
        user = User(
            username=body.username.strip(),
            email=body.email,
            password_hash=hash_password(body.password),
            role="user",
            status="active",
            group_id=default_group.id if default_group else None,
            quota_micro=initial_quota,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        gname = default_group.name if default_group else "default"

    tok = create_session_token(
        kernel.session_secret, user_id=user.id, username=user.username, role=user.role
    )
    set_session_cookie(response, tok, secure=request.url.scheme == "https")
    return {"token": tok, "user": _user_dto(user, gname)}


@router.post("/login")
async def login(body: LoginBody, request: Request, response: Response):
    kernel = request.app.state.kernel
    ip = request.client.host if request.client else "unknown"
    if kernel.login_guard.is_locked(ip):
        raise HTTPException(status_code=429, detail="Too many failed login attempts; try later")

    async with kernel.db.session() as session:
        user = (
            await session.execute(select(User).where(User.username == body.username.strip()))
        ).scalar_one_or_none()
        if user is None or not verify_password(body.password, user.password_hash):
            kernel.login_guard.record_failure(ip)
            raise HTTPException(status_code=401, detail="Invalid username or password")
        if user.status != "active":
            raise HTTPException(status_code=403, detail="Account disabled")
        group = await session.get(UserGroup, user.group_id) if user.group_id else None
        gname = group.name if group else "default"

    kernel.login_guard.reset(ip)
    tok = create_session_token(
        kernel.session_secret, user_id=user.id, username=user.username, role=user.role
    )
    set_session_cookie(response, tok, secure=request.url.scheme == "https")
    return {"token": tok, "user": _user_dto(user, gname)}


@router.post("/logout")
async def logout(response: Response):
    clear_session_cookie(response)
    return {"ok": True}


@router.get("/me")
async def me(request: Request, user: User = Depends(require_user)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        group = await session.get(UserGroup, user.group_id) if user.group_id else None
        gname = group.name if group else "default"
    return {"user": _user_dto(user, gname)}


@router.post("/password")
async def change_password(
    body: PasswordChangeBody, request: Request, user: User = Depends(require_user)
):
    kernel = request.app.state.kernel
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    async with kernel.db.session() as session:
        db_user = await session.get(User, user.id)
        if db_user:
            db_user.password_hash = hash_password(body.new_password)
            await session.commit()
    return {"ok": True}
