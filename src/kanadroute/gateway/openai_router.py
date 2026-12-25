"""OpenAI-compatible gateway router (`/v1/models`, `/v1/chat/completions`, `/v1/responses`, `/v1/a/*`, billing)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from kanadroute_sdk import CanonicalChatRequest, StreamEventKind, UsageData
from sqlalchemy import select

from ..db.models import ModelRoute
from ..kernel.sticky import extract_session_key
from .dispatcher import AuthContext, error_response
from .responses_bridge import ResponsesStreamConverter, responses_to_canonical

router = APIRouter(prefix="/v1", tags=["openai"])


def _usage_to_openai(usage: UsageData | None) -> dict[str, Any]:
    if usage is None:
        return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    data: dict[str, Any] = {
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens or (usage.prompt_tokens + usage.completion_tokens),
    }
    if usage.cached_tokens > 0 or usage.cache_creation_tokens > 0:
        details: dict[str, Any] = {}
        if usage.cached_tokens > 0:
            details["cached_tokens"] = usage.cached_tokens
        if usage.cache_creation_tokens > 0:
            details["cache_creation_tokens"] = usage.cache_creation_tokens
        data["prompt_tokens_details"] = details
    if usage.reasoning_tokens > 0:
        data["completion_tokens_details"] = {"reasoning_tokens": usage.reasoning_tokens}
    if usage.credits is not None:
        data["credits"] = usage.credits
    return data


def _build_chat_chunk(
    completion_id: str,
    created: int,
    model: str,
    delta: dict[str, Any],
    finish_reason: str | None = None,
    usage: UsageData | None = None,
) -> str:
    chunk: dict[str, Any] = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }
    if usage is not None:
        chunk["usage"] = _usage_to_openai(usage)
    return f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"


def _can_use_pinned(auth: AuthContext) -> bool:
    if auth.user.role in ("admin", "root"):
        return True
    return bool(auth.token and auth.token.allow_pinned_account)


async def _handle_chat_completions(
    request: Request,
    *,
    pinned_plugin_id: str | None = None,
    pinned_account_id: str | None = None,
):
    kernel = request.app.state.kernel
    dispatcher = kernel.dispatcher
    auth = await dispatcher.authenticate_api_request(request)
    if isinstance(auth, JSONResponse):
        return auth

    if pinned_account_id and not _can_use_pinned(auth):
        return error_response(403, "Token is not permitted to use pinned account routes", error_type="permission_error")

    try:
        body = await request.json()
    except Exception:
        return error_response(400, "Invalid JSON request body", error_type="invalid_request_error")
    if not isinstance(body, dict) or not body.get("model"):
        return error_response(400, "Missing required field 'model'", error_type="invalid_request_error")

    headers = {k.lower(): v for k, v in request.headers.items()}
    session_key = extract_session_key(body, headers)
    known = {
        "model", "messages", "stream", "tools", "tool_choice", "temperature", "top_p",
        "max_tokens", "max_completion_tokens", "presence_penalty", "frequency_penalty",
        "stop", "n", "reasoning_effort", "reasoning", "stream_options", "extra_body",
    }
    extra_fields = {k: v for k, v in body.items() if k not in known}
    req = CanonicalChatRequest(
        model=str(body["model"]),
        messages=body.get("messages") or [],
        stream=bool(body.get("stream", False)),
        tools=body.get("tools"),
        tool_choice=body.get("tool_choice"),
        temperature=body.get("temperature"),
        top_p=body.get("top_p"),
        max_tokens=body.get("max_tokens"),
        max_completion_tokens=body.get("max_completion_tokens"),
        presence_penalty=body.get("presence_penalty"),
        frequency_penalty=body.get("frequency_penalty"),
        stop=body.get("stop"),
        n=body.get("n"),
        reasoning_effort=body.get("reasoning_effort"),
        reasoning=body.get("reasoning"),
        stream_options=body.get("stream_options"),
        extra_body=body.get("extra_body"),
        extra_fields=extra_fields,
        client_headers=headers,
        session_key=session_key,
    )

    opened = await dispatcher.open_stream(
        request=request,
        auth=auth,
        req=req,
        protocol="openai_chat",
        pinned_plugin_id=pinned_plugin_id,
        pinned_account_id=pinned_account_id,
    )
    if isinstance(opened, JSONResponse):
        return opened

    completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    created = int(time.time())
    include_usage = bool(
        isinstance(req.stream_options, dict) and req.stream_options.get("include_usage")
    )

    if req.stream:

        async def _sse_gen():
            sent_role = False
            sent_finish = False
            has_tool_call = False
            last_usage: UsageData | None = None
            try:
                async for ev in opened.iter_events():
                    if ev.kind == StreamEventKind.ERROR and ev.error is not None:
                        err_payload = {
                            "error": {
                                "message": ev.error.message,
                                "type": ev.error.error_type,
                                "code": ev.error.http_status,
                                "upstream_code": ev.error.upstream_code,
                            }
                        }
                        yield f"data: {json.dumps(err_payload, ensure_ascii=False)}\n\n"
                        yield "data: [DONE]\n\n"
                        return
                    if ev.usage is not None:
                        last_usage = ev.usage
                    if ev.custom_tool_calls:
                        has_tool_call = True
                        yield _build_chat_chunk(
                            completion_id,
                            created,
                            req.model,
                            {"role": "assistant", "tool_calls": ev.custom_tool_calls}
                            if not sent_role
                            else {"tool_calls": ev.custom_tool_calls},
                        )
                        sent_role = True
                    elif ev.content or ev.reasoning_content or ev.tool_calls:
                        delta: dict[str, Any] = {}
                        if not sent_role:
                            delta["role"] = "assistant"
                            sent_role = True
                        if ev.reasoning_content:
                            delta["reasoning_content"] = ev.reasoning_content
                        if ev.content:
                            delta["content"] = ev.content
                        if ev.tool_calls:
                            has_tool_call = True
                            delta["tool_calls"] = ev.tool_calls
                        yield _build_chat_chunk(completion_id, created, req.model, delta)
                    if ev.finish_reason:
                        fr = ev.finish_reason
                        if has_tool_call and fr == "stop":
                            fr = "tool_calls"
                        yield _build_chat_chunk(
                            completion_id, created, req.model, {}, finish_reason=fr
                        )
                        sent_finish = True
                    if ev.kind == StreamEventKind.DONE:
                        break
                if not sent_finish:
                    fr = "tool_calls" if has_tool_call else "stop"
                    yield _build_chat_chunk(completion_id, created, req.model, {}, finish_reason=fr)
                # Strict OpenAI chunk order: finish_reason FIRST, then usage-only chunk, then [DONE]
                if include_usage and last_usage is not None:
                    usage_chunk = {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": req.model,
                        "choices": [],
                        "usage": _usage_to_openai(last_usage),
                    }
                    yield f"data: {json.dumps(usage_chunk, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
            finally:
                await opened.close()

        return StreamingResponse(
            _sse_gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # Non-streaming accumulation
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    tool_map: dict[int, dict[str, Any]] = {}
    custom_tools: list[dict[str, Any]] = []
    usage: UsageData | None = None
    finish_reason = "stop"
    try:
        async for ev in opened.iter_events():
            if ev.kind == StreamEventKind.ERROR and ev.error is not None:
                return error_response(
                    ev.error.http_status,
                    ev.error.message,
                    error_type=ev.error.error_type,
                    code=ev.error.upstream_code,
                )
            if ev.usage is not None:
                usage = ev.usage
            if ev.content:
                content_parts.append(ev.content)
            if ev.reasoning_content:
                reasoning_parts.append(ev.reasoning_content)
            if ev.custom_tool_calls:
                custom_tools.extend(ev.custom_tool_calls)
            if ev.tool_calls:
                for tc in ev.tool_calls:
                    idx = int(tc.get("index", 0))
                    slot = tool_map.setdefault(
                        idx,
                        {
                            "id": tc.get("id") or f"call_{uuid.uuid4().hex[:12]}",
                            "type": tc.get("type", "function"),
                            "function": {"name": "", "arguments": ""},
                        },
                    )
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["function"]["name"] += fn["name"]
                    if fn.get("arguments"):
                        slot["function"]["arguments"] += fn["arguments"]
            if ev.finish_reason:
                finish_reason = ev.finish_reason
    finally:
        await opened.close()

    msg: dict[str, Any] = {
        "role": "assistant",
        "content": "".join(content_parts) if content_parts else None,
    }
    if reasoning_parts:
        msg["reasoning_content"] = "".join(reasoning_parts)
    merged_tcs = [tool_map[i] for i in sorted(tool_map.keys())] + custom_tools
    if merged_tcs:
        msg["tool_calls"] = merged_tcs
        if finish_reason == "stop":
            finish_reason = "tool_calls"
    return JSONResponse(
        {
            "id": completion_id,
            "object": "chat.completion",
            "created": created,
            "model": req.model,
            "choices": [{"index": 0, "message": msg, "finish_reason": finish_reason}],
            "usage": _usage_to_openai(usage),
        }
    )


async def _handle_responses(
    request: Request,
    *,
    pinned_plugin_id: str | None = None,
    pinned_account_id: str | None = None,
):
    kernel = request.app.state.kernel
    dispatcher = kernel.dispatcher
    auth = await dispatcher.authenticate_api_request(request)
    if isinstance(auth, JSONResponse):
        return auth

    if pinned_account_id and not _can_use_pinned(auth):
        return error_response(403, "Token is not permitted to use pinned account routes", error_type="permission_error")

    try:
        body = await request.json()
    except Exception:
        return error_response(400, "Invalid JSON request body", error_type="invalid_request_error")
    if not isinstance(body, dict) or not body.get("model"):
        return error_response(400, "Missing required field 'model'", error_type="invalid_request_error")

    headers = {k.lower(): v for k, v in request.headers.items()}
    session_key = extract_session_key(body, headers)
    req = responses_to_canonical(body, client_headers=headers, session_key=session_key)

    opened = await dispatcher.open_stream(
        request=request,
        auth=auth,
        req=req,
        protocol="openai_responses",
        pinned_plugin_id=pinned_plugin_id,
        pinned_account_id=pinned_account_id,
    )
    if isinstance(opened, JSONResponse):
        return opened

    conv = ResponsesStreamConverter(req.model)
    if req.stream:

        async def _gen():
            try:
                async for ev in opened.iter_events():
                    if ev.kind == StreamEventKind.ERROR and ev.error is not None:
                        yield (
                            f"event: response.failed\ndata: {json.dumps({'type': 'response.failed', 'error': {'message': ev.error.message, 'code': ev.error.upstream_code or ev.error.http_status}}, ensure_ascii=False)}\n\n"
                        )
                        yield "data: [DONE]\n\n"
                        return
                    for chunk in conv.feed(ev):
                        yield chunk
                for chunk in conv.finish_events():
                    yield chunk
            finally:
                await opened.close()

        return StreamingResponse(
            _gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    try:
        async for ev in opened.iter_events():
            if ev.kind == StreamEventKind.ERROR and ev.error is not None:
                return error_response(
                    ev.error.http_status,
                    ev.error.message,
                    error_type=ev.error.error_type,
                    code=ev.error.upstream_code,
                )
            conv.feed(ev)
    finally:
        await opened.close()
    return JSONResponse(conv.build_non_stream_response())


@router.get("/models")
async def list_models(request: Request, refresh: bool = False):
    kernel = request.app.state.kernel
    auth = await kernel.dispatcher.authenticate_api_request(request, allow_x_api_key=True)
    if isinstance(auth, JSONResponse):
        return auth

    data = await kernel.list_models_for_auth(auth, refresh=refresh)
    return {"object": "list", "data": data}


@router.post("/chat/completions")
async def chat_completions(request: Request):
    return await _handle_chat_completions(request)


@router.post("/responses")
async def responses_endpoint(request: Request):
    return await _handle_responses(request)


@router.post("/a/{plugin_id}/{account_id}/chat/completions")
async def pinned_plugin_chat(request: Request, plugin_id: str, account_id: str):
    return await _handle_chat_completions(
        request, pinned_plugin_id=plugin_id, pinned_account_id=account_id
    )


@router.post("/a/{plugin_id}/{account_id}/responses")
async def pinned_plugin_responses(request: Request, plugin_id: str, account_id: str):
    return await _handle_responses(
        request, pinned_plugin_id=plugin_id, pinned_account_id=account_id
    )


@router.post("/a/{account_id}/chat/completions")
async def pinned_legacy_chat(request: Request, account_id: str):
    return await _handle_chat_completions(request, pinned_account_id=account_id)


@router.post("/a/{account_id}/responses")
async def pinned_legacy_responses(request: Request, account_id: str):
    return await _handle_responses(request, pinned_account_id=account_id)


@router.get("/dashboard/billing/subscription")
async def billing_subscription(request: Request):
    kernel = request.app.state.kernel
    auth = await kernel.dispatcher.authenticate_api_request(request)
    if isinstance(auth, JSONResponse):
        return auth
    limit_usd = auth.user.quota_micro / 1_000_000.0
    if auth.token and auth.token.quota_limit_micro is not None:
        limit_usd = min(limit_usd, max(0.0, (auth.token.quota_limit_micro - auth.token.used_quota_micro) / 1_000_000.0))
    return {
        "object": "billing_subscription",
        "has_payment_method": True,
        "soft_limit_usd": round(limit_usd, 6),
        "hard_limit_usd": round(limit_usd, 6),
        "system_hard_limit_usd": round(limit_usd, 6),
        "access_until": 2524608000,
    }


@router.get("/dashboard/billing/usage")
async def billing_usage(request: Request):
    kernel = request.app.state.kernel
    auth = await kernel.dispatcher.authenticate_api_request(request)
    if isinstance(auth, JSONResponse):
        return auth
    used = auth.token.used_quota_micro if auth.token else auth.user.used_quota_micro
    # Legacy OpenAI billing/usage expects cents
    return {
        "object": "list",
        "total_usage": round((used / 1_000_000.0) * 100.0, 4),
        "daily_costs": [],
    }


@router.get("/dashboard/billing/credits")
async def billing_credits(request: Request):
    kernel = request.app.state.kernel
    auth = await kernel.dispatcher.authenticate_api_request(request)
    if isinstance(auth, JSONResponse):
        return auth
    if auth.user.role not in ("admin", "root"):
        return error_response(403, "Admin privilege required for upstream credits", error_type="permission_error")

    items: list[dict[str, Any]] = []
    total_remaining = 0.0
    for rt in kernel.registry.active():
        accounts = await kernel.pool.list_account_contexts(rt.manifest.id, enabled_only=True)
        for acc in accounts:
            try:
                snap = await rt.instance.fetch_quota(acc)
            except Exception:
                snap = None
            if snap is not None:
                if snap.total_remaining is not None:
                    total_remaining += snap.total_remaining
                items.append(
                    {
                        "plugin_id": rt.manifest.id,
                        "account_id": acc.id,
                        "alias": acc.alias or acc.external_uid,
                        "region": acc.region,
                        "quota": snap.model_dump(mode="json"),
                    }
                )
    return {
        "object": "billing_credits",
        "total_remaining": round(total_remaining, 2),
        "accounts": items,
    }
