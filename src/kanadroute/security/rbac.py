"""FastAPI RBAC dependencies for User, Admin, and Root console endpoints."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request

from ..db.models import User
from .instance_keys import (
    authenticate_instance_api_key,
    extract_instance_api_key,
    path_allowed_for_instance_key,
)
from .session import decode_session_token, extract_session_token, verify_same_origin

_ROLE_RANK = {"user": 1, "admin": 2, "root": 3}


async def get_current_user(request: Request) -> User:
    if not verify_same_origin(request):
        raise HTTPException(status_code=403, detail="CSRF origin mismatch")

    token = extract_session_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    kernel = request.app.state.kernel
    payload = decode_session_token(kernel.session_secret, token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired session")

    user_id = str(payload["sub"])
    async with kernel.db.session() as session:
        user = await session.get(User, user_id)
    if user is None or user.status != "active":
        raise HTTPException(status_code=401, detail="Account disabled or not found")
    return user


async def require_user(user: User = Depends(get_current_user)) -> User:
    return user


async def require_admin(request: Request) -> User:
    if extract_instance_api_key(request):
        instance_user = await authenticate_instance_api_key(request)
        if instance_user is None:
            raise HTTPException(status_code=401, detail="实例 API 密钥无效、已吊销或已过期")
        if not path_allowed_for_instance_key(request.url.path):
            raise HTTPException(status_code=403, detail="实例 API 密钥无权访问该接口")
        return instance_user

    user = await get_current_user(request)
    if _ROLE_RANK.get(user.role, 0) < _ROLE_RANK["admin"]:
        raise HTTPException(status_code=403, detail="Admin privilege required")
    return user


async def require_root(user: User = Depends(get_current_user)) -> User:
    if _ROLE_RANK.get(user.role, 0) < _ROLE_RANK["root"]:
        raise HTTPException(status_code=403, detail="Root privilege required")
    return user
