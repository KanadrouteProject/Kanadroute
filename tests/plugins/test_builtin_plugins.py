"""Contract & protocol invariant tests for all 5 built-in plugins."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import httpx
import pytest
from kanadroute_sdk import (
    AccountContext,
    CanonicalChatRequest,
    PluginManifest,
    UpstreamErrorKind,
)
from kanadroute_sdk.testing import DummyKernelContext, verify_plugin_contract

PLUGINS_ROOT = Path(__file__).resolve().parents[2] / "plugins"


def _load_plugin(plugin_dir_name: str):
    pdir = PLUGINS_ROOT / plugin_dir_name
    pkg = str((pdir / "src").resolve())
    if pkg not in sys.path:
        sys.path.insert(0, pkg)
    manifest = PluginManifest.from_toml_file(pdir / "plugin.toml")
    mod_name, cls_name = manifest.entry_point.split(":", 1)
    cls = getattr(importlib.import_module(mod_name), cls_name)
    return cls(manifest)


def _discover_builtin_names() -> list[str]:
    if not PLUGINS_ROOT.is_dir():
        return []
    return sorted(p.parent.name for p in PLUGINS_ROOT.glob("*/plugin.toml"))


_BUILTIN_NAMES = _discover_builtin_names()


@pytest.mark.skipif(not _BUILTIN_NAMES, reason="No builtin plugin submodules checked out")
@pytest.mark.parametrize("name", _BUILTIN_NAMES)
async def test_builtin_plugin_contracts(name: str, tmp_path: Path) -> None:
    plugin = _load_plugin(name)
    await verify_plugin_contract(plugin, tmp_path)


async def test_workbuddy_security_and_error_invariants(tmp_path: Path) -> None:
    wb = _load_plugin("workbuddy")
    acc = AccountContext(
        id="wb1", plugin_id="workbuddy", region="cn", external_uid="u1",
        secrets={"access_token": "tok", "refresh_token": "NEVER_IN_CHAT", "domain": "copilot.tencent.com"},
    )
    req = CanonicalChatRequest(
        model="cn:hy3",
        messages=[
            {"role": "developer", "content": "x-anthropic-billing-header: abc; You are Claude Code, Anthropic's official CLI for Claude."},
            {"role": "user", "content": "hello"},
        ],
        tool_choice={"type": "function", "function": {"name": "search"}},
    )
    prep = await wb.prepare_request(acc, req)
    assert "X-Refresh-Token" not in prep.headers
    assert "NEVER_IN_CHAT" not in str(prep.headers)
    assert b"x-anthropic-billing-header" not in prep.body
    assert b'"tool_choice": "search"' in prep.body

    assert wb.classify_error(http_status=200, body='{"code": 10085, "msg": "请求不合法"}').kind == UpstreamErrorKind.FINGERPRINT
    assert wb.classify_error(http_status=200, body='{"error":{"code":12153}}').kind == UpstreamErrorKind.SESSION_DEAD
    assert wb.classify_error(http_status=400, body='{"code": 11115}').raw_passthrough is True
    assert wb.classify_error(http_status=429, body='{"code": 6004, "msg": "限流"}', model_id="hy4").kind == UpstreamErrorKind.MODEL_RATE


async def test_qoder_cosy_encoding_and_single_attempt_policy(tmp_path: Path) -> None:
    qd = _load_plugin("qodercn")
    assert qd.manifest.id == "qodercn"
    assert qd.get_refresh_policy().single_attempt is True
    assert qd.get_http_profile().http2 is False
    assert qd.classify_error(http_status=200, body='{"code": 112, "message": "Credits exceeded"}').kind == UpstreamErrorKind.HARD_CREDIT

    acc = AccountContext(id="q1", plugin_id="qodercn", region="cn", external_uid="uid1", secrets={"access_token": "at", "machine_id": "mid"})
    prep = await qd.prepare_request(acc, CanonicalChatRequest(model="cn/deepseek-v4.1-flash", messages=[{"role": "user", "content": "hi"}]))
    assert prep.headers["Authorization"].startswith("Bearer COSY.")
    assert prep.headers["Cosy-Sigpath"] == "/api/v2/service/pro/sse/agent_chat_generation"


async def test_codearts_signing_custom_tools_and_session_limit(tmp_path: Path) -> None:
    ca = _load_plugin("codearts")
    assert ca.classify_error(http_status=429, body='{"message": "当前并发会话数已达上限"}').kind == UpstreamErrorKind.SESSION_LIMIT
    assert ca.classify_error(http_status=400, body='{"message": "当前并发会话数已达上限"}').kind == UpstreamErrorKind.SESSION_LIMIT

    acc = AccountContext(id="c1", plugin_id="codearts", region="cn", kind="aksk", secrets={"ak": "AK123", "sk": "SK456"})
    req = CanonicalChatRequest(
        model="codearts/deepseek-v4.1-flash",
        max_tokens=100000,
        messages=[{"role": "assistant", "content": None, "tool_calls": []}],
        tools=[{"type": "custom", "name": "sql_exec", "description": "run sql"}],
    )
    prep = await ca.prepare_request(acc, req)
    assert prep.headers["Authorization"].startswith("SDK-HMAC-SHA256 Access=AK123")
    assert b"65536" in prep.body
    assert prep.stream_state["custom_aliases"]


async def test_trae_anti_waf_and_wal_fail_closed(tmp_path: Path) -> None:
    tr = _load_plugin("traecn")
    assert tr.manifest.id == "traecn"
    assert tr.requires_unique_device_id() is True
    assert tr.allow_cross_account_failover() is False

    acc = AccountContext(
        id="t1", plugin_id="traecn", region="cn", external_uid="u1", device_id="123456789012345",
        secrets={"access_token": "jwt", "machine_id": "mid"},
    )
    req = CanonicalChatRequest(
        model="gpt-5",
        messages=[
            {"role": "assistant", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "foo", "arguments": {"x": 1}}}]},
        ],
        tools=[{"type": "function", "function": {"name": "foo", "parameters": {"type": "object"}}}],
    )
    prep = await tr.prepare_request(acc, req)
    assert prep.headers["User-Agent"] == "node"
    assert b'"function_call"' in prep.body
    assert b'"parameters": "{\\"type\\": \\"object\\"}"' in prep.body

    # Test WAL fail-closed: simulated network error enters `ambiguous` and NEVER resends claim!
    calls = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/status"):
            return httpx.Response(200, json={"code": 0, "enable": True, "checked_in": False})
        raise httpx.ConnectError("network drop during claim")

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        ctx = DummyKernelContext("traecn", tmp_path, tr.get_config_model()(), client, [acc])
        await tr.on_load(ctx)
        r1 = await tr.execute_action("checkin", acc, {})
        assert r1.status == "ambiguous"
        r2 = await tr.execute_action("checkin", acc, {})
        assert r2.status == "ambiguous"
        # claim endpoint must have been hit AT MOST ONCE!
        assert calls.count("/trae/api/v2/ug/checkin_credits/claim") == 1
