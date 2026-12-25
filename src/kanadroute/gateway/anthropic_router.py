"""Cross-plugin Anthropic Messages API (`/v1/messages` & `/v1/messages/count_tokens`)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from kanadroute_sdk import CanonicalChatRequest, StreamEvent, UsageData

router = APIRouter(prefix="/v1", tags=["anthropic"])


def _anthropic_error(status: int, message: str, error_type: str = "invalid_request_error") -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"type": "error", "error": {"type": error_type, "message": message}},
    )


def _anthropic_to_canonical(
    body: dict[str, Any], *, client_headers: dict[str, str], session_key: str | None
) -> CanonicalChatRequest:
    messages: list[dict[str, Any]] = []

    sys_prompt = body.get("system")
    if isinstance(sys_prompt, str) and sys_prompt:
        messages.append({"role": "system", "content": sys_prompt})
    elif isinstance(sys_prompt, list):
        texts = [
            str(b.get("text", ""))
            for b in sys_prompt
            if isinstance(b, dict) and b.get("type") == "text"
        ]
        if texts:
            messages.append({"role": "system", "content": "\n\n".join(texts)})

    for msg in body.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role", "user"))
        content = msg.get("content", "")
        if isinstance(content, str):
            messages.append({"role": role, "content": content})
            continue
        if not isinstance(content, list):
            messages.append({"role": role, "content": str(content)})
            continue

        text_parts: list[dict[str, Any]] = []
        tool_calls: list[dict[str, Any]] = []
        tool_results: list[dict[str, Any]] = []
        reasoning_buf: list[str] = []

        for block in content:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "text":
                text_parts.append({"type": "text", "text": str(block.get("text", ""))})
            elif btype == "thinking":
                reasoning_buf.append(str(block.get("thinking", "")))
            elif btype == "image":
                src = block.get("source") or {}
                if src.get("type") == "base64":
                    media = src.get("media_type", "image/png")
                    data = src.get("data", "")
                    text_parts.append(
                        {"type": "image_url", "image_url": {"url": f"data:{media};base64,{data}"}}
                    )
                elif src.get("type") == "url":
                    text_parts.append(
                        {"type": "image_url", "image_url": {"url": str(src.get("url", ""))}}
                    )
            elif btype == "tool_use":
                args = block.get("input", {})
                tool_calls.append(
                    {
                        "id": str(block.get("id") or f"toolu_{uuid.uuid4().hex[:12]}"),
                        "type": "function",
                        "function": {
                            "name": str(block.get("name", "")),
                            "arguments": json.dumps(args, ensure_ascii=False),
                        },
                    }
                )
            elif btype == "tool_result":
                res_content = block.get("content", "")
                if isinstance(res_content, list):
                    res_text = "\n".join(
                        str(x.get("text", ""))
                        for x in res_content
                        if isinstance(x, dict) and x.get("type") == "text"
                    )
                else:
                    res_text = str(res_content)
                tool_results.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(block.get("tool_use_id", "")),
                        "content": res_text,
                    }
                )

        if tool_results:
            messages.extend(tool_results)
        if text_parts or tool_calls or reasoning_buf:
            has_img = any(p.get("type") == "image_url" for p in text_parts)
            conv_content: Any = (
                text_parts if has_img else "".join(p.get("text", "") for p in text_parts)
            )
            entry: dict[str, Any] = {"role": role, "content": conv_content}
            if tool_calls:
                entry["tool_calls"] = tool_calls
            if reasoning_buf:
                entry["reasoning_content"] = "\n".join(reasoning_buf)
            messages.append(entry)

    # Convert tools
    tools: list[dict[str, Any]] | None = None
    raw_tools = body.get("tools")
    if isinstance(raw_tools, list) and raw_tools:
        tools = []
        for t in raw_tools:
            if not isinstance(t, dict):
                continue
            tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": str(t.get("name", "")),
                        "description": str(t.get("description", "")),
                        "parameters": t.get("input_schema") or {"type": "object", "properties": {}},
                    },
                }
            )

    tool_choice: Any = None
    raw_tc = body.get("tool_choice")
    if isinstance(raw_tc, dict):
        tc_type = raw_tc.get("type")
        if tc_type == "auto":
            tool_choice = "auto"
        elif tc_type == "any":
            tool_choice = "required"
        elif tc_type == "tool" and raw_tc.get("name"):
            tool_choice = {"type": "function", "function": {"name": raw_tc["name"]}}

    effort: str | None = None
    thinking = body.get("thinking")
    if isinstance(thinking, dict) and thinking.get("type") == "enabled":
        budget = int(thinking.get("budget_tokens", 8192))
        effort = "low" if budget < 2048 else "medium" if budget < 10000 else "high"
    elif isinstance(thinking, dict) and thinking.get("type") == "disabled":
        effort = "none"

    stop_seq = body.get("stop_sequences")
    return CanonicalChatRequest(
        model=str(body.get("model", "")),
        messages=messages,
        stream=bool(body.get("stream", False)),
        tools=tools,
        tool_choice=tool_choice,
        temperature=body.get("temperature"),
        top_p=body.get("top_p"),
        max_tokens=body.get("max_tokens"),
        stop=stop_seq if isinstance(stop_seq, list) else None,
        reasoning_effort=effort,
        client_headers=client_headers,
        session_key=session_key,
    )


def _map_stop_reason(reason: str | None) -> str:
    return {
        "stop": "end_turn",
        "length": "max_tokens",
        "tool_calls": "tool_use",
        "function_call": "tool_use",
        "content_filter": "end_turn",
    }.get(reason or "stop", "end_turn")


def _usage_payload(usage: UsageData | None) -> dict[str, int]:
    if usage is None:
        return {"input_tokens": 0, "output_tokens": 0}
    return {
        "input_tokens": max(0, usage.prompt_tokens - usage.cached_tokens),
        "cache_read_input_tokens": usage.cached_tokens,
        "cache_creation_input_tokens": usage.cache_creation_tokens,
        "output_tokens": usage.completion_tokens,
    }


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class _AnthropicStreamConverter:
    def __init__(self, model: str) -> None:
        self.msg_id = f"msg_{uuid.uuid4().hex}"
        self.model = model
        self._started = False
        self._block_idx = -1
        self._open_kind: str | None = None
        self._tool_blocks: dict[int, int] = {}
        self._usage: UsageData | None = None
        self._finish_reason = "stop"
        self._has_tool_call = False

    def _start(self) -> list[str]:
        if self._started:
            return []
        self._started = True
        return [
            _sse(
                "message_start",
                {
                    "type": "message_start",
                    "message": {
                        "id": self.msg_id,
                        "type": "message",
                        "role": "assistant",
                        "content": [],
                        "model": self.model,
                        "stop_reason": None,
                        "stop_sequence": None,
                        "usage": {"input_tokens": 0, "output_tokens": 0},
                    },
                },
            )
        ]

    def _close_open(self) -> list[str]:
        if self._open_kind is None:
            return []
        self._open_kind = None
        return [_sse("content_block_stop", {"type": "content_block_stop", "index": self._block_idx})]

    def feed(self, ev: StreamEvent) -> list[str]:
        out = self._start()
        if ev.usage is not None:
            self._usage = ev.usage
        if ev.finish_reason:
            self._finish_reason = ev.finish_reason

        if ev.reasoning_content:
            if self._open_kind != "thinking":
                out.extend(self._close_open())
                self._block_idx += 1
                self._open_kind = "thinking"
                out.append(
                    _sse(
                        "content_block_start",
                        {
                            "type": "content_block_start",
                            "index": self._block_idx,
                            "content_block": {"type": "thinking", "thinking": ""},
                        },
                    )
                )
            out.append(
                _sse(
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": self._block_idx,
                        "delta": {"type": "thinking_delta", "thinking": ev.reasoning_content},
                    },
                )
            )

        if ev.content:
            if self._open_kind != "text":
                out.extend(self._close_open())
                self._block_idx += 1
                self._open_kind = "text"
                out.append(
                    _sse(
                        "content_block_start",
                        {
                            "type": "content_block_start",
                            "index": self._block_idx,
                            "content_block": {"type": "text", "text": ""},
                        },
                    )
                )
            out.append(
                _sse(
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": self._block_idx,
                        "delta": {"type": "text_delta", "text": ev.content},
                    },
                )
            )

        if ev.tool_calls:
            self._has_tool_call = True
            for tc in ev.tool_calls:
                idx = int(tc.get("index", 0))
                fn = tc.get("function") or {}
                if idx not in self._tool_blocks:
                    out.extend(self._close_open())
                    self._block_idx += 1
                    self._tool_blocks[idx] = self._block_idx
                    self._open_kind = f"tool:{idx}"
                    out.append(
                        _sse(
                            "content_block_start",
                            {
                                "type": "content_block_start",
                                "index": self._block_idx,
                                "content_block": {
                                    "type": "tool_use",
                                    "id": tc.get("id") or f"toolu_{uuid.uuid4().hex[:12]}",
                                    "name": fn.get("name") or "",
                                    "input": {},
                                },
                            },
                        )
                    )
                block_index = self._tool_blocks[idx]
                if fn.get("arguments"):
                    out.append(
                        _sse(
                            "content_block_delta",
                            {
                                "type": "content_block_delta",
                                "index": block_index,
                                "delta": {"type": "input_json_delta", "partial_json": fn["arguments"]},
                            },
                        )
                    )
        return out

    def finish(self) -> list[str]:
        out = self._start()
        out.extend(self._close_open())
        reason = "tool_use" if self._has_tool_call and self._finish_reason == "stop" else _map_stop_reason(self._finish_reason)
        out.append(
            _sse(
                "message_delta",
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": reason, "stop_sequence": None},
                    "usage": _usage_payload(self._usage),
                },
            )
        )
        out.append(_sse("message_stop", {"type": "message_stop"}))
        return out


@router.post("/messages")
async def anthropic_messages(request: Request):
    kernel = request.app.state.kernel
    dispatcher = kernel.dispatcher
    auth = await dispatcher.authenticate_api_request(request, allow_x_api_key=True)
    if isinstance(auth, JSONResponse):
        return _anthropic_error(auth.status_code, "Authentication failed", "authentication_error")

    try:
        body = await request.json()
    except Exception:
        return _anthropic_error(400, "Invalid JSON request body")

    if not isinstance(body, dict) or not body.get("model"):
        return _anthropic_error(400, "Missing required field 'model'")

    headers = {k.lower(): v for k, v in request.headers.items()}
    session_key = headers.get("x-session-id") or (
        str(body.get("metadata", {}).get("user_id", ""))[:128]
        if isinstance(body.get("metadata"), dict)
        else None
    )
    req = _anthropic_to_canonical(body, client_headers=headers, session_key=session_key or None)
    opened = await dispatcher.open_stream(
        request=request,
        auth=auth,
        req=req,
        protocol="anthropic",
    )
    if isinstance(opened, JSONResponse):
        try:
            payload = json.loads(bytes(opened.body).decode("utf-8"))
            err = payload.get("error", {})
            return _anthropic_error(
                opened.status_code,
                err.get("message", "Upstream error"),
                err.get("type", "api_error"),
            )
        except Exception:
            return opened

    if req.stream:
        conv = _AnthropicStreamConverter(req.model)

        async def _gen():
            try:
                async for ev in opened.iter_events():
                    for chunk in conv.feed(ev):
                        yield chunk
                for chunk in conv.finish():
                    yield chunk
            except Exception as exc:
                yield _sse(
                    "error",
                    {"type": "error", "error": {"type": "api_error", "message": str(exc)}},
                )
            finally:
                await opened.close()

        return StreamingResponse(
            _gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # Non-streaming accumulation
    text_buf: list[str] = []
    thinking_buf: list[str] = []
    tool_map: dict[int, dict[str, Any]] = {}
    usage: UsageData | None = None
    finish_reason = "stop"
    try:
        async for ev in opened.iter_events():
            if ev.usage is not None:
                usage = ev.usage
            if ev.finish_reason:
                finish_reason = ev.finish_reason
            if ev.reasoning_content:
                thinking_buf.append(ev.reasoning_content)
            if ev.content:
                text_buf.append(ev.content)
            if ev.tool_calls:
                for tc in ev.tool_calls:
                    idx = int(tc.get("index", 0))
                    slot = tool_map.setdefault(
                        idx,
                        {"id": tc.get("id") or f"toolu_{uuid.uuid4().hex[:12]}", "name": "", "args": ""},
                    )
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["name"] += fn["name"]
                    if fn.get("arguments"):
                        slot["args"] += fn["arguments"]
    finally:
        await opened.close()

    blocks: list[dict[str, Any]] = []
    if thinking_buf:
        blocks.append({"type": "thinking", "thinking": "".join(thinking_buf)})
    if text_buf:
        blocks.append({"type": "text", "text": "".join(text_buf)})
    for idx in sorted(tool_map.keys()):
        slot = tool_map[idx]
        try:
            parsed_args = json.loads(slot["args"]) if slot["args"] else {}
        except Exception:
            parsed_args = {"raw": slot["args"]}
        blocks.append(
            {"type": "tool_use", "id": slot["id"], "name": slot["name"], "input": parsed_args}
        )
    if not blocks:
        blocks.append({"type": "text", "text": ""})
    stop_reason = "tool_use" if tool_map and finish_reason == "stop" else _map_stop_reason(finish_reason)
    return JSONResponse(
        {
            "id": f"msg_{uuid.uuid4().hex}",
            "type": "message",
            "role": "assistant",
            "model": req.model,
            "content": blocks,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": _usage_payload(usage),
        }
    )


@router.post("/messages/count_tokens")
async def anthropic_count_tokens(request: Request):
    try:
        body = await request.json()
    except Exception:
        return _anthropic_error(400, "Invalid JSON body")
    serialized = json.dumps(body.get("messages", []), ensure_ascii=False)
    sys_text = json.dumps(body.get("system", ""), ensure_ascii=False)
    tools_text = json.dumps(body.get("tools", []), ensure_ascii=False)
    # Lightweight deterministic token estimate (~4 chars per token)
    approx = max(1, (len(serialized) + len(sys_text) + len(tools_text)) // 4)
    return {"input_tokens": approx}
