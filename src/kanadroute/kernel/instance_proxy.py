"""Proxy selected remote-instance management calls through the local backend."""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urljoin

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from sqlalchemy import select
from starlette.middleware.base import BaseHTTPMiddleware

from ..db.models import RemoteInstance, utcnow
from ..security.instance_keys import extract_instance_api_key, selected_remote_instance_id
from ..security.rbac import get_current_user
from .http_factory import get_shared_ssl_context

logger = logging.getLogger(__name__)

_HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
    "cookie",
    "authorization",
    "x-api-key",
    "x-kanadroute-instance",
    "origin",
    "referer",
    "accept-encoding",
}

_TIMEOUT = httpx.Timeout(30.0, connect=8.0)


def _join_remote_url(base_url: str, path: str, query: str) -> str:
    root = base_url.rstrip("/") + "/"
    target = urljoin(root, path.lstrip("/"))
    if query:
        return f"{target}?{query}"
    return target


def _forward_request_headers(request: Request, api_key: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    for key, value in request.headers.items():
        if key.lower() in _HOP_BY_HOP:
            continue
        headers[key] = value
    headers["Authorization"] = f"Bearer {api_key}"
    headers["Accept"] = request.headers.get("accept") or "*/*"
    return headers


def _response_headers(upstream: httpx.Response) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in upstream.headers.items():
        lowered = key.lower()
        if lowered in _HOP_BY_HOP or lowered in {"content-encoding", "content-length"}:
            continue
        out[key] = value
    out["X-Kanadroute-Proxied"] = "1"
    return out


async def probe_remote_instance(base_url: str, api_key: str) -> dict[str, Any]:
    url = _join_remote_url(base_url, "/api/instance/info", "")
    try:
        async with httpx.AsyncClient(
            verify=get_shared_ssl_context(http2=False),
            timeout=_TIMEOUT,
            follow_redirects=False,
        ) as client:
            resp = await client.get(url, headers={"Authorization": f"Bearer {api_key}"})
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="远程实例连接超时") from exc
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail="无法连接远程实例") from exc

    if resp.status_code in (401, 403):
        raise HTTPException(status_code=401, detail="远程实例拒绝了 API 密钥")
    if resp.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"远程实例返回 HTTP {resp.status_code}")
    try:
        data = resp.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail="远程实例返回了无法解析的响应") from exc
    if not isinstance(data, dict) or data.get("service") != "kanadroute":
        raise HTTPException(status_code=502, detail="目标地址不是 Kanadroute 实例")
    return data


async def proxy_remote_request(request: Request) -> Response | None:
    """If a remote instance is selected for a proxyable path, forward the call."""
    from ..security.instance_keys import path_allowed_for_proxy

    if extract_instance_api_key(request):
        return None
    remote_id = selected_remote_instance_id(request)
    if not remote_id or not path_allowed_for_proxy(request.url.path):
        return None

    user = await get_current_user(request)
    if user.role not in ("admin", "root"):
        raise HTTPException(status_code=403, detail="Admin privilege required")

    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        remote = await session.get(RemoteInstance, remote_id)
        if remote is None:
            raise HTTPException(status_code=404, detail="远程实例不存在或已删除")
        try:
            api_key = kernel.keystore.decrypt_text(remote.api_key_encrypted)
        except Exception as exc:
            raise HTTPException(status_code=500, detail="无法解密远程实例密钥") from exc
        base_url = remote.base_url
        remote_name = remote.name

    body = await request.body()
    url = _join_remote_url(base_url, request.url.path, request.url.query)
    headers = _forward_request_headers(request, api_key)
    wants_stream = "text/event-stream" in (request.headers.get("accept") or "") or request.url.path.endswith(
        "/events"
    )

    try:
        if wants_stream:
            client = httpx.AsyncClient(
                verify=get_shared_ssl_context(http2=False),
                timeout=httpx.Timeout(None, connect=8.0),
                follow_redirects=False,
            )
            req = client.build_request(request.method, url, headers=headers, content=body or None)
            upstream = await client.send(req, stream=True)

            async def _iterate():
                try:
                    async for chunk in upstream.aiter_bytes():
                        yield chunk
                finally:
                    await upstream.aclose()
                    await client.aclose()

            await _mark_remote_status(kernel, remote_id, "online", None)
            return StreamingResponse(
                _iterate(),
                status_code=upstream.status_code,
                headers=_response_headers(upstream),
                media_type=upstream.headers.get("content-type"),
            )

        async with httpx.AsyncClient(
            verify=get_shared_ssl_context(http2=False),
            timeout=_TIMEOUT,
            follow_redirects=False,
        ) as client:
            upstream = await client.request(
                request.method,
                url,
                headers=headers,
                content=body or None,
            )
    except httpx.TimeoutException as exc:
        await _mark_remote_status(kernel, remote_id, "offline", "远程实例连接超时")
        raise HTTPException(status_code=504, detail=f"远程实例「{remote_name}」连接超时") from exc
    except httpx.RequestError as exc:
        await _mark_remote_status(kernel, remote_id, "offline", "无法连接远程实例")
        raise HTTPException(status_code=502, detail=f"无法连接远程实例「{remote_name}」") from exc

    if upstream.status_code in (401, 403):
        await _mark_remote_status(kernel, remote_id, "auth_failed", "远程实例拒绝了 API 密钥")
    elif upstream.status_code >= 500:
        await _mark_remote_status(kernel, remote_id, "offline", f"远程实例返回 HTTP {upstream.status_code}")
    else:
        await _mark_remote_status(kernel, remote_id, "online", None)

    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=_response_headers(upstream),
        media_type=upstream.headers.get("content-type"),
    )


async def _mark_remote_status(kernel, remote_id: str, status: str, error: str | None) -> None:
    try:
        async with kernel.db.session() as session:
            row = (
                await session.execute(select(RemoteInstance).where(RemoteInstance.id == remote_id))
            ).scalar_one_or_none()
            if row is None:
                return
            row.status = status
            row.last_checked_at = utcnow()
            row.last_error = error
            await session.commit()
    except Exception:
        logger.debug("failed to update remote instance status", exc_info=True)


class InstanceProxyMiddleware(BaseHTTPMiddleware):
    """Forward account/group management calls to the selected remote instance."""

    async def dispatch(self, request: Request, call_next):
        try:
            proxied = await proxy_remote_request(request)
        except HTTPException as exc:
            detail = exc.detail
            return JSONResponse(status_code=exc.status_code, content={"detail": detail})
        if proxied is not None:
            return proxied
        return await call_next(request)
