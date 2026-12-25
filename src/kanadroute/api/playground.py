"""Console Playground streaming endpoint supporting OpenAI Chat / Responses / Anthropic modes."""

from __future__ import annotations

import json
import time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse
from kanadroute_sdk import CanonicalChatRequest, StreamEventKind, UsageData

from ..db.models import User, UserGroup
from ..gateway.dispatcher import AuthContext
from ..security.rbac import require_user

router = APIRouter(prefix="/api/playground", tags=["playground"])


@router.post("/stream")
async def playground_stream(request: Request, user: User = Depends(require_user)):
    kernel = request.app.state.kernel
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Invalid JSON body"})

    model = str(body.get("model") or "").strip()
    if not model:
        return JSONResponse(status_code=400, content={"error": "Model is required"})

    protocol = str(body.get("protocol") or "openai_chat")
    pinned_plugin_id = body.get("plugin_id") or None
    pinned_account_id = body.get("account_id") or None
    if (pinned_plugin_id or pinned_account_id) and user.role not in ("admin", "root"):
        return JSONResponse(status_code=403, content={"error": "Admin required for account pinning"})

    async with kernel.db.session() as session:
        group = await session.get(UserGroup, user.group_id) if user.group_id else None

    auth = AuthContext(
        user=user,
        token=None,
        group=group,
        client_ip=request.client.host if request.client else "",
    )
    req = CanonicalChatRequest(
        model=model,
        messages=body.get("messages") or [],
        stream=True,
        temperature=body.get("temperature"),
        max_tokens=body.get("max_tokens"),
        reasoning_effort=body.get("reasoning_effort") or None,
        session_key=request.headers.get("x-conversation-id"),
        client_headers={k.lower(): v for k, v in request.headers.items()},
    )

    started = time.monotonic()
    opened = await kernel.dispatcher.open_stream(
        request=request,
        auth=auth,
        req=req,
        protocol=protocol,
        pinned_plugin_id=pinned_plugin_id,
        pinned_account_id=pinned_account_id,
        skip_billing_check=user.role in ("admin", "root"),
    )
    if isinstance(opened, JSONResponse):
        return opened

    async def _gen():
        first_token_at: float | None = None
        last_usage: UsageData | None = None
        try:
            yield f"data: {json.dumps({'meta': {'plugin_id': opened.runtime.manifest.id, 'account_id': opened.account.id, 'upstream_model': opened.upstream_model, 'protocol': protocol}}, ensure_ascii=False)}\n\n"
            async for ev in opened.iter_events():
                if ev.kind == StreamEventKind.ERROR and ev.error is not None:
                    yield f"data: {json.dumps({'error': ev.error.message, 'code': ev.error.upstream_code or ev.error.http_status}, ensure_ascii=False)}\n\n"
                    return
                if ev.usage is not None:
                    last_usage = ev.usage
                if ev.content or ev.reasoning_content or ev.tool_calls:
                    if first_token_at is None:
                        first_token_at = time.monotonic()
                    frame: dict = {}
                    if ev.content:
                        frame["content"] = ev.content
                    if ev.reasoning_content:
                        frame["reasoning"] = ev.reasoning_content
                    if ev.tool_calls:
                        frame["tool_calls"] = ev.tool_calls
                    yield f"data: {json.dumps(frame, ensure_ascii=False)}\n\n"
            elapsed_ms = int((time.monotonic() - started) * 1000)
            ttft_ms = int((first_token_at - started) * 1000) if first_token_at else None
            done_frame = {
                "done": True,
                "elapsed_ms": elapsed_ms,
                "ttft_ms": ttft_ms,
                "usage": last_usage.model_dump() if last_usage else None,
            }
            yield f"data: {json.dumps(done_frame, ensure_ascii=False)}\n\n"
        finally:
            await opened.close()

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
