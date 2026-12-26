"""Tests for plugin loading performance optimizations and zero-account / region-matching guards."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from unittest.mock import MagicMock

from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.db.models import ModelRoute
from kanadroute.kernel.account_store import JsonAccountStore, StoredAccount
from kanadroute.kernel.http_factory import get_shared_ssl_context
from kanadroute.kernel_service import _select_region_accounts
from kanadroute.security.keystore import Keystore
from kanadroute.security.redact import SecretRedactor
from kanadroute_sdk import AccountContext
from sqlalchemy import select


def _make_settings(tmp_path: Path, extra_dir: Path | None = None, builtin_dir: Path | None = None) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=builtin_dir or (tmp_path / "empty_builtin"),
        extra_plugins_dir=extra_dir,
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )


def _write_fake_plugin(
    base_dir: Path,
    plugin_id: str,
    *,
    regions: list[str] | None = None,
    sleep_seconds: float = 0.0,
    model_id: str = "demo-model",
    track_file: Path | None = None,
) -> Path:
    plugin_dir = base_dir / plugin_id
    pkg_name = f"{plugin_id.replace('-', '_')}_plugin"
    pkg_dir = plugin_dir / "src" / pkg_name
    pkg_dir.mkdir(parents=True, exist_ok=True)
    regions_list = regions or ["default"]
    (plugin_dir / "plugin.toml").write_text(
        f"""
[plugin]
id = "{plugin_id}"
name = "{plugin_id}"
version = "1.0.0"
entry_point = "{pkg_name}.plugin:FakePlugin"
python_package_dir = "src"
regions = {json.dumps(regions_list)}
capabilities = ["chat", "streaming"]
dependencies = []
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    track_literal = repr(str(track_file)) if track_file is not None else "None"
    (pkg_dir / "plugin.py").write_text(
        f"""
from __future__ import annotations
import asyncio
from pathlib import Path
from collections.abc import AsyncIterator
from kanadroute_sdk import (
    AccountContext,
    CanonicalChatRequest,
    ModelDescriptor,
    PreparedRequest,
    ProviderPlugin,
    StreamEvent,
)

class FakePlugin(ProviderPlugin):
    async def fetch_models(
        self, account: AccountContext | None, *, region: str = "default", force: bool = False
    ) -> list[ModelDescriptor]:
        if account is None:
            return []
        track = {track_literal}
        if track:
            with Path(track).open("a", encoding="utf-8") as fh:
                fh.write(f"{{self.manifest.id}}:{{region}}\\n")
        if {sleep_seconds!r} > 0:
            await asyncio.sleep({sleep_seconds!r})
        return [ModelDescriptor(id="{model_id}", display_name="{model_id}", region=region)]

    async def prepare_request(self, account: AccountContext, req: CanonicalChatRequest) -> PreparedRequest:
        return PreparedRequest(method="POST", url="http://example.invalid/chat", headers={{}}, json_body={{}})

    async def stream_chat(self, account: AccountContext, prepared: PreparedRequest) -> AsyncIterator[StreamEvent]:
        if False:
            yield StreamEvent()
""".strip()
        + "\n",
        encoding="utf-8",
    )
    return plugin_dir


def test_shared_ssl_context_cached_and_alpn_isolated() -> None:
    h1_a = get_shared_ssl_context(http2=False)
    h1_b = get_shared_ssl_context(http2=False)
    h2_a = get_shared_ssl_context(http2=True)
    h2_b = get_shared_ssl_context(http2=True)
    assert h1_a is h1_b
    assert h2_a is h2_b
    assert h1_a is not h2_a


def test_secret_redactor_overlapping_longest_first() -> None:
    redactor = SecretRedactor()
    redactor.register(["secret1234", "secret1234567890"])
    # Re-registering existing secrets must remain a clean no-op
    redactor.register(["secret1234"])
    out = redactor.redact("a=secret1234567890 b=secret1234")
    assert out == "a=*** b=***"


def test_select_region_accounts_zero_account_and_region_matching() -> None:
    assert _select_region_accounts(["cn", "global"], []) == []

    cn_acc = AccountContext(id="a1", plugin_id="wb", region="cn")
    assert _select_region_accounts(["cn", "global"], [cn_acc]) == [("cn", cn_acc)]

    glb_acc = AccountContext(id="a2", plugin_id="wb", region="global")
    assert _select_region_accounts(["cn", "global"], [cn_acc, glb_acc]) == [
        ("cn", cn_acc),
        ("global", glb_acc),
    ]

    legacy_acc = AccountContext(id="a3", plugin_id="wb", region="default")
    assert _select_region_accounts(["cn", "global"], [legacy_acc]) == [("cn", legacy_acc)]


async def test_account_store_counts_skip_decryption_and_track_external_changes(tmp_path: Path) -> None:
    ks = Keystore.from_settings(tmp_path)
    store = JsonAccountStore(tmp_path / "plugins", ks)
    acc = await store.save(
        StoredAccount(
            plugin_id="alpha",
            alias="a1",
            enabled=True,
            reauth_required=False,
            secrets={"access_token": "very-secret-value-123"},
        )
    )
    acc_path = store.account_file_path("alpha", acc.id)

    # Fresh store so _account_cache is cold and counts_by_plugin must parse metadata only
    decrypt_spy = MagicMock(side_effect=ks.decrypt_json)
    ks_cold = Keystore.from_settings(tmp_path)
    ks_cold.decrypt_json = decrypt_spy  # type: ignore[method-assign]
    cold_store = JsonAccountStore(tmp_path / "plugins", ks_cold)

    counts = await cold_store.counts_by_plugin()
    assert counts == {"alpha": {"total": 1, "healthy": 1, "reauth_required": 0}}
    assert decrypt_spy.call_count == 0

    # External edit updates file -> mtime/size changes -> cache invalidates cleanly
    raw = json.loads(acc_path.read_text(encoding="utf-8"))
    raw["reauth_required"] = True
    acc_path.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    counts2 = await cold_store.counts_by_plugin()
    assert counts2 == {"alpha": {"total": 1, "healthy": 0, "reauth_required": 1}}

    # External deletion removes entry from counts
    acc_path.unlink()
    assert await cold_store.counts_by_plugin() == {}


async def test_bootstrap_and_lifecycle_ops_do_not_block_on_slow_fetch_models(tmp_path: Path) -> None:
    extra_dir = tmp_path / "extra"
    _write_fake_plugin(extra_dir, "slow-sync", sleep_seconds=1.5, model_id="slow-m1")

    settings = _make_settings(tmp_path, extra_dir=extra_dir)
    store = JsonAccountStore(
        settings.resolved_data_dir() / "plugins",
        Keystore.from_settings(settings.resolved_data_dir()),
    )
    await store.save(
        StoredAccount(
            plugin_id="slow-sync",
            region="default",
            alias="s1",
            secrets={"access_token": "tok-slow-123456"},
        )
    )

    app = create_app(settings)
    t0 = time.perf_counter()
    async with app.router.lifespan_context(app):
        startup_elapsed = time.perf_counter() - t0
        assert startup_elapsed < 0.8, f"bootstrap blocked on fetch_models: {startup_elapsed:.3f}s"

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})

            # lifecycle.load behavior log must be committed during bootstrap
            logs_r = await client.get("/api/plugins/slow-sync/logs")
            assert logs_r.status_code == 200
            assert any(item["action"] == "lifecycle.load" for item in logs_r.json()["items"])

            # Disable -> enable must return without blocking on 1.5s fetch_models
            assert (await client.post("/api/plugins/slow-sync/disable")).status_code == 200
            te0 = time.perf_counter()
            en = await client.post("/api/plugins/slow-sync/enable")
            en_elapsed = time.perf_counter() - te0
            assert en.status_code == 200
            assert en_elapsed < 0.8, f"enable blocked on fetch_models: {en_elapsed:.3f}s"

            # Reload must return without blocking on 1.5s fetch_models
            tr0 = time.perf_counter()
            rl = await client.post("/api/plugins/slow-sync/reload")
            rl_elapsed = time.perf_counter() - tr0
            assert rl.status_code == 200
            assert rl_elapsed < 0.8, f"reload blocked on fetch_models: {rl_elapsed:.3f}s"
    # Clean teardown: no pending sync tasks left behind
    assert app.state.kernel._plugin_sync_tasks == {}


async def test_zero_account_guard_and_region_matching_and_concurrent_sync(tmp_path: Path) -> None:
    extra_dir = tmp_path / "extra"
    track_file = tmp_path / "calls.log"
    _write_fake_plugin(extra_dir, "no-acc", regions=["cn", "global"], model_id="m-noacc", track_file=track_file)
    _write_fake_plugin(
        extra_dir, "dual-cn", regions=["cn", "global"], sleep_seconds=0.25, model_id="m-dual", track_file=track_file
    )
    _write_fake_plugin(
        extra_dir, "peer-a", regions=["cn"], sleep_seconds=0.25, model_id="m-a", track_file=track_file
    )
    _write_fake_plugin(
        extra_dir, "peer-b", regions=["cn"], sleep_seconds=0.25, model_id="m-b", track_file=track_file
    )

    settings = _make_settings(tmp_path, extra_dir=extra_dir)
    store = JsonAccountStore(
        settings.resolved_data_dir() / "plugins",
        Keystore.from_settings(settings.resolved_data_dir()),
    )
    # no-acc has NO accounts; dual-cn only has a `cn` account
    await store.save(StoredAccount(plugin_id="dual-cn", region="cn", alias="d1", secrets={"token": "tok-d-1234"}))
    await store.save(StoredAccount(plugin_id="peer-a", region="cn", alias="a1", secrets={"token": "tok-a-1234"}))
    await store.save(StoredAccount(plugin_id="peer-b", region="cn", alias="b1", secrets={"token": "tok-b-1234"}))

    app = create_app(settings)
    async with app.router.lifespan_context(app):
        kernel = app.state.kernel
        await kernel.set_system_setting("model_sync_on_startup", False)
        if kernel._startup_sync_task is not None:
            kernel._startup_sync_task.cancel()
            await asyncio.gather(kernel._startup_sync_task, return_exceptions=True)

        # Seed a stale auto-synced route for `no-acc` to verify sync prunes it without calling fetch_models
        async with kernel.db.session() as session:
            session.add(
                ModelRoute(
                    public_model_id="stale-model",
                    plugin_id="no-acc",
                    upstream_model_id="stale-model",
                    region="cn",
                    enabled=True,
                )
            )
            await session.commit()

        if track_file.exists():
            track_file.unlink()

        t0 = time.perf_counter()
        res = await kernel.sync_plugin_models(force=True, trigger="manual")
        elapsed = time.perf_counter() - t0

        assert res["ok"] is True
        assert res["per_plugin"]["no-acc"]["status"] == "no_account"
        assert res["per_plugin"]["no-acc"]["count"] == 0
        assert res["per_plugin"]["no-acc"]["removed"] == 1
        assert elapsed < 0.6, f"expected concurrent fetch across 3 plugins, took {elapsed:.3f}s"

        calls = track_file.read_text(encoding="utf-8").splitlines()
        assert not any(c.startswith("no-acc:") for c in calls)
        assert "dual-cn:cn" in calls
        assert "dual-cn:global" not in calls

        async with kernel.db.session() as session:
            no_acc_routes = (
                await session.execute(select(ModelRoute).where(ModelRoute.plugin_id == "no-acc"))
            ).scalars().all()
        assert no_acc_routes == []
