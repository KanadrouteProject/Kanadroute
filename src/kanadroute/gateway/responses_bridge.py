"""Cross-plugin OpenAI Responses API (`/v1/responses`) <-> Canonical Chat converter."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from kanadroute_sdk import CanonicalChatRequest, StreamEvent, StreamEventKind, UsageData


def _normalize_input_part(part: Any) -> dict[str, Any] | None:
    if isinstance(part, str):
        return {"type": "text", "text": part}
    if not isinstance(part, dict):
        return None
    ptype = part.get("type", "")
    if ptype in ("input_text", "output_text", "text"):
        return {"type": "text", "text": str(part.get("text", ""))}
    if ptype in ("input_image", "image_url", "image"):
        img = part.get("image_url") or part.get("url") or ""
        if isinstance(img, dict):
            return {"type": "image_url", "image_url": img}
        if isinstance(img, str) and img:
            return {"type": "image_url", "image_url": {"url": img}}
    return part


def responses_to_canonical(
    body: dict[str, Any],
    *,
    client_headers: dict[str, str],
    session_key: str | None = None,
) -> CanonicalChatRequest:
    """Convert an OpenAI Responses API payload to `CanonicalChatRequest`."""
    messages: list[dict[str, Any]] = []
    instructions = body.get("instructions")
    if isinstance(instructions, str) and instructions.strip():
        messages.append({"role": "system", "content": instructions})

    raw_input = body.get("input")
    if isinstance(raw_input, str):
        messages.append({"role": "user", "content": raw_input})
    elif isinstance(raw_input, list):
        for item in raw_input:
            if isinstance(item, str):
                messages.append({"role": "user", "content": item})
                continue
            if not isinstance(item, dict):
                continue
            itype = item.get("type")
            if itype == "function_call" or itype == "custom_tool_call":
                call_id = str(item.get("call_id") or item.get("id") or f"call_{uuid.uuid4().hex[:12]}")
                args = item.get("arguments") or item.get("input") or "{}"
                if not isinstance(args, str):
                    args = json.dumps(args, ensure_ascii=False)
                messages.append(
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": call_id,
                                "type": "function",
                                "function": {"name": str(item.get("name", "")), "arguments": args},
                            }
                        ],
                    }
                )
            elif itype == "function_call_output" or itype == "custom_tool_call_output":
                out = item.get("output", "")
                if not isinstance(out, str):
                    out = json.dumps(out, ensure_ascii=False)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(item.get("call_id") or item.get("id") or ""),
                        "content": out,
                    }
                )
            elif itype == "reasoning":
                continue
            else:
                role = str(item.get("role", "user"))
                if role == "developer":
                    role = "system"
                content = item.get("content", "")
                if isinstance(content, list):
                    parts = [p for raw_p in content if (p := _normalize_input_part(raw_p))]
                    has_image = any(p.get("type") == "image_url" for p in parts)
                    if has_image:
                        messages.append({"role": role, "content": parts})
                    else:
                        messages.append(
                            {
                                "role": role,
                                "content": "".join(p.get("text", "") for p in parts),
                            }
                        )
                else:
                    messages.append({"role": role, "content": str(content)})

    # Tools translation
    tools: list[dict[str, Any]] | None = None
    raw_tools = body.get("tools")
    if isinstance(raw_tools, list) and raw_tools:
        tools = []
        for t in raw_tools:
            if not isinstance(t, dict):
                continue
            if t.get("type") == "function" and "function" not in t:
                tools.append(
                    {
                        "type": "function",
                        "function": {
                            "name": t.get("name", ""),
                            "description": t.get("description", ""),
                            "parameters": t.get("parameters", {"type": "object", "properties": {}}),
                        },
                    }
                )
            else:
                tools.append(t)

    reasoning = body.get("reasoning") if isinstance(body.get("reasoning"), dict) else None
    effort = body.get("reasoning_effort") or (reasoning.get("effort") if reasoning else None)

    return CanonicalChatRequest(
        model=str(body.get("model", "")),
        messages=messages,
        stream=bool(body.get("stream", False)),
        tools=tools,
        tool_choice=body.get("tool_choice"),
        temperature=body.get("temperature"),
        top_p=body.get("top_p"),
        max_tokens=body.get("max_output_tokens") or body.get("max_tokens"),
        reasoning_effort=effort,
        reasoning=reasoning,
        client_headers=client_headers,
        session_key=session_key,
    )


def responses_usage(usage: UsageData | None) -> dict[str, Any]:
    if usage is None:
        return {
            "input_tokens": 0,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 0,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 0,
        }
    return {
        "input_tokens": usage.prompt_tokens,
        "input_tokens_details": {
            "cached_tokens": usage.cached_tokens,
            "cache_creation_tokens": usage.cache_creation_tokens,
        },
        "output_tokens": usage.completion_tokens,
        "output_tokens_details": {"reasoning_tokens": usage.reasoning_tokens},
        "total_tokens": usage.total_tokens or (usage.prompt_tokens + usage.completion_tokens),
    }


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class ResponsesStreamConverter:
    """Stateful converter transforming `StreamEvent`s into OpenAI Responses SSE events."""

    def __init__(self, model: str) -> None:
        self.response_id = f"resp_{uuid.uuid4().hex}"
        self.created_at = int(time.time())
        self.model = model
        self._seq = 0
        self._started = False
        self._msg_id = f"msg_{uuid.uuid4().hex[:16]}"
        self._reasoning_id = f"rs_{uuid.uuid4().hex[:16]}"
        self._msg_open = False
        self._reasoning_open = False
        self._text = ""
        self._reasoning = ""
        self._tool_calls: dict[int, dict[str, Any]] = {}
        self._usage: UsageData | None = None
        self._finish_reason = "stop"
        self._output_items: list[dict[str, Any]] = []

    def _next_seq(self) -> int:
        s = self._seq
        self._seq += 1
        return s

    def _base_response(self, status: str) -> dict[str, Any]:
        return {
            "id": self.response_id,
            "object": "response",
            "created_at": self.created_at,
            "status": status,
            "model": self.model,
            "output": list(self._output_items),
            "usage": responses_usage(self._usage) if status == "completed" else None,
        }

    def start_events(self) -> list[str]:
        if self._started:
            return []
        self._started = True
        return [
            _sse(
                "response.created",
                {
                    "type": "response.created",
                    "sequence_number": self._next_seq(),
                    "response": self._base_response("in_progress"),
                },
            ),
            _sse(
                "response.in_progress",
                {
                    "type": "response.in_progress",
                    "sequence_number": self._next_seq(),
                    "response": self._base_response("in_progress"),
                },
            ),
        ]

    def feed(self, ev: StreamEvent) -> list[str]:
        out = self.start_events()
        if ev.usage is not None:
            self._usage = ev.usage
        if ev.finish_reason:
            self._finish_reason = ev.finish_reason

        if ev.reasoning_content:
            if not self._reasoning_open:
                self._reasoning_open = True
                out.append(
                    _sse(
                        "response.output_item.added",
                        {
                            "type": "response.output_item.added",
                            "sequence_number": self._next_seq(),
                            "output_index": 0,
                            "item": {
                                "id": self._reasoning_id,
                                "type": "reasoning",
                                "summary": [],
                            },
                        },
                    )
                )
            self._reasoning += ev.reasoning_content
            out.append(
                _sse(
                    "response.reasoning_summary_text.delta",
                    {
                        "type": "response.reasoning_summary_text.delta",
                        "sequence_number": self._next_seq(),
                        "item_id": self._reasoning_id,
                        "output_index": 0,
                        "summary_index": 0,
                        "delta": ev.reasoning_content,
                    },
                )
            )

        if ev.content:
            if not self._msg_open:
                self._msg_open = True
                out.append(
                    _sse(
                        "response.output_item.added",
                        {
                            "type": "response.output_item.added",
                            "sequence_number": self._next_seq(),
                            "output_index": 1 if self._reasoning_open else 0,
                            "item": {
                                "id": self._msg_id,
                                "type": "message",
                                "status": "in_progress",
                                "role": "assistant",
                                "content": [],
                            },
                        },
                    )
                )
                out.append(
                    _sse(
                        "response.content_part.added",
                        {
                            "type": "response.content_part.added",
                            "sequence_number": self._next_seq(),
                            "item_id": self._msg_id,
                            "output_index": 1 if self._reasoning_open else 0,
                            "content_index": 0,
                            "part": {"type": "output_text", "text": "", "annotations": []},
                        },
                    )
                )
            self._text += ev.content
            out.append(
                _sse(
                    "response.output_text.delta",
                    {
                        "type": "response.output_text.delta",
                        "sequence_number": self._next_seq(),
                        "item_id": self._msg_id,
                        "output_index": 1 if self._reasoning_open else 0,
                        "content_index": 0,
                        "delta": ev.content,
                    },
                )
            )

        if ev.tool_calls:
            for tc in ev.tool_calls:
                idx = int(tc.get("index", 0))
                slot = self._tool_calls.setdefault(
                    idx,
                    {
                        "item_id": f"fc_{uuid.uuid4().hex[:16]}",
                        "call_id": tc.get("id") or f"call_{uuid.uuid4().hex[:12]}",
                        "name": "",
                        "arguments": "",
                        "opened": False,
                    },
                )
                if tc.get("id"):
                    slot["call_id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] += fn["name"]
                if not slot["opened"] and slot["name"]:
                    slot["opened"] = True
                    out.append(
                        _sse(
                            "response.output_item.added",
                            {
                                "type": "response.output_item.added",
                                "sequence_number": self._next_seq(),
                                "output_index": idx + 2,
                                "item": {
                                    "id": slot["item_id"],
                                    "type": "function_call",
                                    "call_id": slot["call_id"],
                                    "name": slot["name"],
                                    "arguments": "",
                                    "status": "in_progress",
                                },
                            },
                        )
                    )
                if fn.get("arguments"):
                    slot["arguments"] += fn["arguments"]
                    out.append(
                        _sse(
                            "response.function_call_arguments.delta",
                            {
                                "type": "response.function_call_arguments.delta",
                                "sequence_number": self._next_seq(),
                                "item_id": slot["item_id"],
                                "output_index": idx + 2,
                                "delta": fn["arguments"],
                            },
                        )
                    )

        return out

    def finish_events(self) -> list[str]:
        out = self.start_events()
        if self._reasoning_open:
            item = {
                "id": self._reasoning_id,
                "type": "reasoning",
                "summary": [{"type": "summary_text", "text": self._reasoning}],
            }
            self._output_items.append(item)
            out.append(
                _sse(
                    "response.output_item.done",
                    {
                        "type": "response.output_item.done",
                        "sequence_number": self._next_seq(),
                        "output_index": 0,
                        "item": item,
                    },
                )
            )
        if self._msg_open:
            part = {"type": "output_text", "text": self._text, "annotations": []}
            idx = 1 if self._reasoning_open else 0
            item = {
                "id": self._msg_id,
                "type": "message",
                "status": "completed",
                "role": "assistant",
                "content": [part],
            }
            self._output_items.append(item)
            out.append(
                _sse(
                    "response.output_text.done",
                    {
                        "type": "response.output_text.done",
                        "sequence_number": self._next_seq(),
                        "item_id": self._msg_id,
                        "output_index": idx,
                        "content_index": 0,
                        "text": self._text,
                    },
                )
            )
            out.append(
                _sse(
                    "response.content_part.done",
                    {
                        "type": "response.content_part.done",
                        "sequence_number": self._next_seq(),
                        "item_id": self._msg_id,
                        "output_index": idx,
                        "content_index": 0,
                        "part": part,
                    },
                )
            )
            out.append(
                _sse(
                    "response.output_item.done",
                    {
                        "type": "response.output_item.done",
                        "sequence_number": self._next_seq(),
                        "output_index": idx,
                        "item": item,
                    },
                )
            )
        for idx in sorted(self._tool_calls.keys()):
            slot = self._tool_calls[idx]
            item = {
                "id": slot["item_id"],
                "type": "function_call",
                "call_id": slot["call_id"],
                "name": slot["name"],
                "arguments": slot["arguments"],
                "status": "completed",
            }
            self._output_items.append(item)
            out.append(
                _sse(
                    "response.function_call_arguments.done",
                    {
                        "type": "response.function_call_arguments.done",
                        "sequence_number": self._next_seq(),
                        "item_id": slot["item_id"],
                        "output_index": idx + 2,
                        "arguments": slot["arguments"],
                    },
                )
            )
            out.append(
                _sse(
                    "response.output_item.done",
                    {
                        "type": "response.output_item.done",
                        "sequence_number": self._next_seq(),
                        "output_index": idx + 2,
                        "item": item,
                    },
                )
            )

        status = "incomplete" if self._finish_reason == "length" else "completed"
        out.append(
            _sse(
                f"response.{status}",
                {
                    "type": f"response.{status}",
                    "sequence_number": self._next_seq(),
                    "response": self._base_response(status),
                },
            )
        )
        out.append("data: [DONE]\n\n")
        return out

    def build_non_stream_response(self) -> dict[str, Any]:
        self.finish_events()
        status = "incomplete" if self._finish_reason == "length" else "completed"
        resp = self._base_response(status)
        resp["output_text"] = self._text
        return resp
