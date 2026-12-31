"""Tests for OpenAI Responses API <-> Canonical Chat tool call conversion."""

from __future__ import annotations

import json

from kanadroute.gateway.responses_bridge import ResponsesStreamConverter, responses_to_canonical
from kanadroute_sdk import StreamEvent, StreamEventKind


def test_responses_to_canonical_merges_parallel_tool_calls_and_preceding_text() -> None:
    body = {
        "model": "cn:kimi-k3.2-flash",
        "input": [
            {"role": "user", "content": "check both files"},
            {"role": "assistant", "content": "Checking now."},
            {"type": "function_call", "call_id": "call_1", "name": "read_file", "arguments": '{"path":"a.py"}'},
            {"type": "function_call", "call_id": "call_2", "name": "read_file", "arguments": '{"path":"b.py"}'},
            {"type": "function_call_output", "call_id": "call_1", "output": "content a"},
            {"type": "function_call_output", "call_id": "call_2", "output": [{"type": "input_text", "text": "content b"}]},
        ],
    }
    req = responses_to_canonical(body, client_headers={})
    assert [m["role"] for m in req.messages] == ["user", "assistant", "tool", "tool"]
    asst = req.messages[1]
    assert asst["content"] == "Checking now."
    assert [tc["id"] for tc in asst["tool_calls"]] == ["call_1", "call_2"]
    assert req.messages[2] == {"role": "tool", "tool_call_id": "call_1", "content": "content a"}
    assert req.messages[3] == {"role": "tool", "tool_call_id": "call_2", "content": "content b"}


def test_responses_to_canonical_keeps_sequential_turns_separate() -> None:
    body = {
        "model": "cn:kimi-k3.2-flash",
        "input": [
            {"role": "user", "content": "step"},
            {"type": "function_call", "call_id": "c1", "name": "fn1", "arguments": "{}"},
            {"type": "function_call_output", "call_id": "c1", "output": "r1"},
            {"type": "function_call", "call_id": "c2", "name": "fn2", "arguments": "{}"},
            {"type": "function_call_output", "call_id": "c2", "output": "r2"},
        ],
    }
    req = responses_to_canonical(body, client_headers={})
    assert [m["role"] for m in req.messages] == ["user", "assistant", "tool", "assistant", "tool"]
    assert [tc["id"] for tc in req.messages[1]["tool_calls"]] == ["c1"]
    assert [tc["id"] for tc in req.messages[3]["tool_calls"]] == ["c2"]


def test_responses_stream_converter_handles_missing_and_reused_index_and_early_args() -> None:
    conv = ResponsesStreamConverter("cn:kimi-k3.2-flash")
    events: list[str] = []
    # Case 1: missing index, distinct ids, args arrive before name on second call
    events.extend(
        conv.feed(
            StreamEvent(
                kind=StreamEventKind.DELTA,
                tool_calls=[
                    {"id": "call_a", "function": {"name": "tool_a", "arguments": '{"x":'}},
                    {"id": "call_b", "function": {"arguments": '{"y":'}},
                ],
            )
        )
    )
    events.extend(
        conv.feed(
            StreamEvent(
                kind=StreamEventKind.DELTA,
                tool_calls=[
                    {"id": "call_a", "function": {"arguments": "1}"}},
                    {"id": "call_b", "function": {"name": "tool_b", "arguments": "2}"}},
                ],
            )
        )
    )
    # Case 2: reused index=0 with a brand-new call id must allocate a new slot
    events.extend(
        conv.feed(
            StreamEvent(
                kind=StreamEventKind.DELTA,
                tool_calls=[{"index": 0, "id": "call_c", "function": {"name": "tool_c", "arguments": "{}"}}],
            )
        )
    )
    events.extend(conv.finish_events())

    added_items = []
    done_items = []
    for raw in events:
        for line in raw.splitlines():
            if line.startswith("data: ") and line[6:] != "[DONE]":
                obj = json.loads(line[6:])
                if obj.get("type") == "response.output_item.added" and obj["item"]["type"] == "function_call":
                    added_items.append(obj["item"])
                if obj.get("type") == "response.output_item.done" and obj["item"]["type"] == "function_call":
                    done_items.append(obj["item"])

    assert [it["call_id"] for it in added_items] == ["call_a", "call_b", "call_c"]
    assert [(it["call_id"], it["name"], it["arguments"]) for it in done_items] == [
        ("call_a", "tool_a", '{"x":1}'),
        ("call_b", "tool_b", '{"y":2}'),
        ("call_c", "tool_c", "{}"),
    ]

    # Case 3: arguments arrive without any name ever arriving; finish_events still emits added first
    conv2 = ResponsesStreamConverter("cn:kimi-k3.2-flash")
    conv2.feed(StreamEvent(kind=StreamEventKind.DELTA, tool_calls=[{"id": "call_x", "function": {"arguments": '{"k":1}'}}]))
    fin = conv2.finish_events()
    types = []
    for raw in fin:
        for line in raw.splitlines():
            if line.startswith("event: "):
                types.append(line[7:])
    assert "response.output_item.added" in types
    assert types.index("response.output_item.added") < types.index("response.function_call_arguments.delta")
    assert types.index("response.function_call_arguments.delta") < types.index("response.function_call_arguments.done")
