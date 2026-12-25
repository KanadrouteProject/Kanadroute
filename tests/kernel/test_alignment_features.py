"""Usage mapping, reasoning caps, aliases, and TRAE callback parsing."""

from __future__ import annotations

from pathlib import Path

from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.kernel.reasoning import map_reasoning_effort
from kanadroute.kernel.usage import parse_peer_usage
from kanadroute_sdk import AuthFlowSession

import importlib
import sys

from kanadroute_sdk import PluginManifest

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


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=Path(__file__).resolve().parents[2] / "plugins",
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )


def test_parse_peer_usage_maps_cache_fields_across_protocols() -> None:
    chat = parse_peer_usage(
        {
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
            "prompt_tokens_details": {"cached_tokens": 40},
        }
    )
    assert chat is not None
    assert chat.cached_tokens == 40
    assert chat.prompt_tokens == 100

    responses = parse_peer_usage(
        {
            "input_tokens": 80,
            "output_tokens": 10,
            "input_tokens_details": {"cached_tokens": 16, "cache_creation_tokens": 4},
            "output_tokens_details": {"reasoning_tokens": 3},
        }
    )
    assert responses is not None
    assert responses.cached_tokens == 16
    assert responses.cache_creation_tokens == 4
    assert responses.prompt_tokens == 80
    assert responses.reasoning_tokens == 3

    anthropic = parse_peer_usage(
        {
            "input_tokens": 50,
            "output_tokens": 8,
            "cache_read_input_tokens": 12,
            "cache_creation_input_tokens": 5,
        }
    )
    assert anthropic is not None
    assert anthropic.cached_tokens == 12
    assert anthropic.cache_creation_tokens == 5
    assert anthropic.prompt_tokens == 62


def test_map_max_reasoning_to_model_highest() -> None:
    assert map_reasoning_effort("max", ["light", "high"]) == "high"
    assert map_reasoning_effort("max", ["low", "medium", "high", "max"]) == "max"
    assert map_reasoning_effort("xhigh", ["light", "high", "extra_high"]) == "extra_high"


async def test_account_alias_survives_plugin_account_file_rewrite(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            start = await client.post(
                "/api/accounts/auth/apiconnector/api_key/start",
                json={
                    "alias": "原始别名",
                    "api_key": "sk-test-key-123456",
                    "base_url": "https://example.invalid/v1",
                    "protocol": "openai_chat",
                },
            )
            assert start.status_code == 200, start.text
            sid = start.json()["session_id"]
            poll = await client.get(f"/api/accounts/auth/apiconnector/api_key/poll/{sid}")
            assert poll.status_code == 200, poll.text
            acc_id = poll.json()["account"]["id"]
            patched = await client.patch(f"/api/accounts/{acc_id}", json={"alias": "内核别名"})
            assert patched.status_code == 200
            assert patched.json()["account"]["alias"] == "内核别名"
            listed = await client.get("/api/accounts?search=内核别名")
            assert any(a["id"] == acc_id and a["alias"] == "内核别名" for a in listed.json()["accounts"])
            filtered = await client.get("/api/accounts?plugin_id=apiconnector")
            assert any(a["id"] == acc_id for a in filtered.json()["accounts"])
            kernel = app.state.kernel
            await kernel.account_aliases.set_alias(
                plugin_id="gone-plugin",
                account_id="orphan-account",
                alias="残留别名",
            )
            orphans = await client.get("/api/accounts/aliases/orphans")
            assert orphans.status_code == 200
            assert orphans.json()["total"] >= 1
            cleaned = await client.post("/api/accounts/aliases/orphans/cleanup")
            assert cleaned.status_code == 200
            assert cleaned.json()["removed"] >= 1
            after = await client.get("/api/accounts/aliases/orphans")
            assert after.json()["total"] == 0


async def test_trae_callback_accepts_auth_code_info() -> None:
    plugin = _load_plugin("traecn")
    session = AuthFlowSession(session_id="s1", plugin_id="traecn", flow_id="oauth")
    plugin._oauth_sessions["s1"] = {
        "verifier": "v",
        "priv_pem": "priv",
        "pub_pem": "pub",
        "device_id": "123456789012345",
        "machine_id": "m" * 64,
        "alias": "",
        "target_id": None,
    }
    # Missing ctx should fail later, but parser must accept authCodeInfo before network.
    try:
        await plugin.submit_auth_callback(
            session,
            "http://127.0.0.1:18924/authorize?authCodeInfo=%7B%22AuthCode%22%3A%22abc%22%7D",
        )
    except Exception as exc:
        assert "未找到 AuthCode" not in str(exc)
        assert "自检失败" not in str(exc)


def test_traecn_callback_self_check_rejects_wrong_loopback() -> None:
    plugin = _load_plugin("traecn")
    diagnose = plugin.__class__.__module__
    import importlib

    mod = importlib.import_module(diagnose)
    assert mod.diagnose_callback_url("https://example.com/authorize?AuthCode=1")
    assert mod.diagnose_callback_url("http://127.0.0.1:18924/oauth/callback?AuthCode=1")
    assert mod.diagnose_callback_url("http://127.0.0.1:9/authorize?AuthCode=1")
    assert mod.diagnose_callback_url("http://127.0.0.1:18924/authorize?AuthCode=1") is None


async def test_apiconnector_prepares_three_protocol_urls() -> None:
    plugin = _load_plugin("apiconnector")
    assert plugin.manifest.id == "apiconnector"
    assert plugin.manifest.name == "APIConnector"
    from kanadroute_sdk import AccountContext, CanonicalChatRequest

    req = CanonicalChatRequest(model="gpt-4o", messages=[{"role": "user", "content": "hi"}])
    for protocol, suffix in (
        ("openai_chat", "/chat/completions"),
        ("openai_responses", "/responses"),
        ("anthropic", "/messages"),
    ):
        acc = AccountContext(
            id="a1",
            plugin_id="apiconnector",
            region="default",
            secrets={"api_key": "sk-test", "base_url": "https://example.invalid/v1", "protocol": protocol},
        )
        prepared = await plugin.prepare_request(acc, req)
        assert prepared.url.endswith(suffix)
        assert prepared.stream_state["protocol"] == protocol
