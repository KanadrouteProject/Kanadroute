"""Usage mapping, reasoning caps, and persistent kernel account alias tests."""

from __future__ import annotations

import shutil
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.kernel.reasoning import map_reasoning_effort
from kanadroute.kernel.usage import parse_peer_usage

FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "my-provider"


def _settings(tmp_path: Path, builtin_dir: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=builtin_dir,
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
    builtin_dir = tmp_path / "plugins"
    shutil.copytree(FIXTURE_DIR, builtin_dir / "my-provider")
    app = create_app(_settings(tmp_path, builtin_dir))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            start = await client.post(
                "/api/accounts/auth/my-provider/api_key/start",
                json={
                    "alias": "原始别名",
                    "token": "sk-test-key-123456",
                },
            )
            assert start.status_code == 200, start.text
            sid = start.json()["session_id"]
            poll = await client.get(f"/api/accounts/auth/my-provider/api_key/poll/{sid}")
            assert poll.status_code == 200, poll.text
            acc_id = poll.json()["account"]["id"]
            patched = await client.patch(f"/api/accounts/{acc_id}", json={"alias": "内核别名"})
            assert patched.status_code == 200
            assert patched.json()["account"]["alias"] == "内核别名"
            listed = await client.get("/api/accounts?search=内核别名")
            assert any(a["id"] == acc_id and a["alias"] == "内核别名" for a in listed.json()["accounts"])
            filtered = await client.get("/api/accounts?plugin_id=my-provider")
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
