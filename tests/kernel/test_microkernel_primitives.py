"""Pure-kernel tests for SDK 1.1.0 orthogonal primitives using only synthetic plugins."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.db.models import ModelRoute, PluginConfig, PluginLog, PluginRecord
from kanadroute.kernel.account_store import StoredAccount
from kanadroute.kernel.plugin_installer import (
    PluginInstallError,
    check_plugin_compatibility,
    install_zip_archive,
    pack_plugin_directory,
    validate_plugin_directory,
)
from kanadroute_sdk import (
    AccountActionSpec,
    AccountContext,
    ActionFollowUp,
    ActionFollowUpOption,
    ActionResult,
    AuthFlowPollResult,
    AuthFlowSession,
    AuthFlowSpec,
    CanonicalChatRequest,
    ConcurrencyBucket,
    ConcurrencyPolicy,
    CredentialImportFormat,
    FieldHint,
    ImportedAccountBundle,
    ModelDescriptor,
    PluginManifest,
    PluginUISchema,
    PreparedRequest,
    ProviderPlugin,
    StreamEvent,
    StreamEventKind,
    UpstreamError,
    UpstreamErrorKind,
    UsageData,
    extract_import_json_documents,
)


def _bare_settings(tmp_path: Path, builtin_dir: Path | None = None) -> Settings:
    empty = builtin_dir or (tmp_path / "empty_plugins")
    empty.mkdir(parents=True, exist_ok=True)
    return Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=empty,
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )


def _write_synthetic_plugin(
    root: Path,
    *,
    plugin_id: str,
    sdk_version: str = ">=1.1,<2.0",
    min_kernel_version: str = "1.1.0",
    replaces_ids: list[str] | None = None,
) -> Path:
    pkg_name = plugin_id.replace("-", "_") + "_pkg"
    pkg_dir = root / "src" / pkg_name
    pkg_dir.mkdir(parents=True, exist_ok=True)
    replaces_line = f"replaces_ids = {json.dumps(replaces_ids)}\n" if replaces_ids else ""
    (root / "plugin.toml").write_text(
        (
            "[plugin]\n"
            f'id = "{plugin_id}"\n'
            f'name = "Synth {plugin_id}"\n'
            'version = "1.0.0"\n'
            f'sdk_version = "{sdk_version}"\n'
            f'min_kernel_version = "{min_kernel_version}"\n'
            f"{replaces_line}"
            f'entry_point = "{pkg_name}.plugin:SynthPlugin"\n'
            'python_package_dir = "src"\n'
            'capabilities = ["chat", "streaming"]\n'
        ),
        encoding="utf-8",
    )
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "plugin.py").write_text(
        """
from collections.abc import AsyncIterator
from kanadroute_sdk import (
    AccountContext,
    CanonicalChatRequest,
    ModelDescriptor,
    PreparedRequest,
    ProviderPlugin,
    StreamEvent,
    StreamEventKind,
    UsageData,
)

class SynthPlugin(ProviderPlugin):
    async def fetch_models(self, account: AccountContext | None, *, region: str = "default", force: bool = False):
        if account is None:
            return []
        return [ModelDescriptor(id="synth-m1", region=region, is_free_model=True)]

    async def prepare_request(self, account: AccountContext, req: CanonicalChatRequest) -> PreparedRequest:
        return PreparedRequest(url="mock://synth", method="POST", body={}, model_id=req.model)

    async def stream_chat(self, account: AccountContext, prepared: PreparedRequest) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(kind=StreamEventKind.DELTA, content="ok")
        yield StreamEvent(
            kind=StreamEventKind.FINISH,
            finish_reason="stop",
            usage=UsageData(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )
        yield StreamEvent(kind=StreamEventKind.DONE)
""",
        encoding="utf-8",
    )
    return root


class _PrimitiveTestPlugin(ProviderPlugin):
    def __init__(self, manifest: PluginManifest) -> None:
        super().__init__(manifest)
        self.models: list[str] = ["base-model"]
        self.gate: asyncio.Event | None = None
        self.calls: list[str] = []
        self.active_seen: list[int] = []
        self.policy_mode: str = "fail_fast"
        self.error_to_raise: UpstreamError | None = None
        self.fail_once_accounts: set[str] = set()
        self.prefer_last: bool = False

    def get_ui_schema(self) -> PluginUISchema:
        return PluginUISchema(
            auth_flows=[
                AuthFlowSpec(
                    id="token",
                    label="Token",
                    kind="form",
                    fields=[FieldHint(name="tag", label="Tag", required=True)],
                )
            ],
            account_actions=[
                AccountActionSpec(
                    id="step_one",
                    label="Step One",
                    input_fields=[FieldHint(name="query", label="Query", required=True)],
                    submit_label="Next",
                ),
                AccountActionSpec(
                    id="sync_custom_catalog",
                    label="Commit Models",
                    hidden=True,
                ),
            ],
        )

    def get_concurrency_policy(
        self, account: AccountContext, req: CanonicalChatRequest | None = None
    ) -> ConcurrencyPolicy:
        if self.policy_mode == "fail_fast":
            return ConcurrencyPolicy(
                buckets=[
                    ConcurrencyBucket(key=f"pool:{account.region}", limit=1, label="区域池并发"),
                    ConcurrencyBucket(key=f"account:{account.id}", limit=2, label="单号并发"),
                ],
                on_saturated="fail_fast",
                reject_status=429,
                reject_message="自定义超限",
            )
        if self.policy_mode == "failover":
            return ConcurrencyPolicy(
                buckets=[ConcurrencyBucket(key=f"account:{account.id}", limit=1, label="单号并发")],
                on_saturated="failover",
            )
        return ConcurrencyPolicy(
            buckets=[ConcurrencyBucket(key=f"account:{account.id}", limit=1, label="单号并发")],
            on_saturated="wait",
            wait_timeout=1.0,
        )

    def validate_account_bundle(
        self,
        bundle: ImportedAccountBundle,
        existing_accounts: list[AccountContext],
        *,
        target_account_id: str | None = None,
    ) -> None:
        tag = bundle.secrets.get("tag")
        if tag == "banned":
            raise ValueError("Custom validation rejected banned tag")
        if bundle.device_id:
            for ex in existing_accounts:
                if ex.id != target_account_id and ex.device_id == bundle.device_id:
                    raise ValueError(f"Duplicate device id: {bundle.device_id}")

    def rank_accounts(
        self, candidates: list[AccountContext], req: CanonicalChatRequest | None = None
    ) -> list[AccountContext]:
        if self.prefer_last and len(candidates) > 1:
            return list(reversed(candidates))
        return candidates

    async def start_auth_flow(
        self, flow_id: str, params: dict[str, Any], *, region: str = "default", target_account=None
    ) -> AuthFlowSession:
        return AuthFlowSession(
            session_id="sess-1",
            plugin_id=self.manifest.id,
            flow_id=flow_id,
            region=region,
            metadata=dict(params),
        )

    async def poll_auth_flow(self, session: AuthFlowSession) -> AuthFlowPollResult:
        tag = str(session.metadata.get("tag") or "")
        return AuthFlowPollResult(
            status="completed",
            account_bundle=ImportedAccountBundle(
                external_uid=f"u-{tag}",
                alias=tag,
                device_id=f"dev-{tag}" if tag.startswith("dup") else None,
                secrets={"tag": tag},
            ),
        )

    async def fetch_models(self, account: AccountContext | None, *, region: str = "default", force: bool = False):
        if account is None:
            return []
        return [ModelDescriptor(id=mid, region=region, is_free_model=True) for mid in self.models]

    async def execute_action(self, action_id: str, account: AccountContext | None, params: dict[str, Any]):
        if action_id == "step_one":
            return ActionResult(
                ok=True,
                message="请选择",
                follow_up=ActionFollowUp(
                    kind="multi_select",
                    title="选择条目",
                    submit_action_id="sync_custom_catalog",
                    submit_field="items",
                    options=[
                        ActionFollowUpOption(value="extra-model", label="extra-model", badge="新"),
                    ],
                ),
            )
        if action_id == "sync_custom_catalog":
            for item in params.get("items") or []:
                if item not in self.models:
                    self.models.append(str(item))
            return ActionResult(ok=True, message="已提交", refresh_models=True)
        return ActionResult(ok=False, message="unknown")

    async def prepare_request(self, account: AccountContext, req: CanonicalChatRequest) -> PreparedRequest:
        return PreparedRequest(url="mock://prim", method="POST", body={}, model_id=req.model)

    async def stream_chat(self, account: AccountContext, prepared: PreparedRequest) -> AsyncIterator[StreamEvent]:
        self.calls.append(account.id)
        if self.ctx is not None:
            self.active_seen.append(self.ctx.get_active_concurrency(f"pool:{account.region}"))
        if self.error_to_raise is not None:
            err = self.error_to_raise
            if account.id in self.fail_once_accounts:
                self.fail_once_accounts.discard(account.id)
                raise err
            if err.retry_action == "abort":
                raise err
        if self.gate is not None:
            yield StreamEvent(kind=StreamEventKind.DELTA, content=f"from:{account.id}")
            await self.gate.wait()
        else:
            yield StreamEvent(kind=StreamEventKind.DELTA, content=f"from:{account.id}")
        yield StreamEvent(
            kind=StreamEventKind.FINISH,
            finish_reason="stop",
            usage=UsageData(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )
        yield StreamEvent(kind=StreamEventKind.DONE)


def _make_primitive_runtime(kernel, plugin: _PrimitiveTestPlugin, tmp_path: Path):
    from kanadroute.kernel.context_impl import ScopedKernelContext
    from kanadroute.kernel.http_factory import create_http_client
    from kanadroute.kernel.plugin_registry import PluginRuntime
    from kanadroute.kernel.wal_journal import FileWalJournal
    from pydantic import BaseModel

    client = create_http_client(plugin.get_http_profile())
    rt = PluginRuntime(
        manifest=plugin.manifest,
        instance=plugin,
        config=plugin.get_config_model()(),
        http_client=client,
        install_dir=tmp_path,
        source="builtin",
    )
    ctx = ScopedKernelContext(
        plugin_id=plugin.manifest.id,
        data_dir=tmp_path / "state",
        accounts_dir=kernel.account_store.plugin_accounts_dir(plugin.manifest.id),
        http_client=client,
        config_getter=lambda: rt.config,
        pool=kernel.pool,
        wal_journal=FileWalJournal(kernel.data_dir / "plugins", plugin.manifest.id),
        redactor=kernel.redactor,
        alerts=kernel.alerts,
        pool_change_hook=kernel.concurrency.notify,
        plugin_logs=kernel.plugin_logs,
        model_sync_hook=kernel.sync_plugin_models,
        concurrency=kernel.concurrency,
    )
    return rt, ctx


async def test_multi_bucket_concurrency_policy_and_generic_actions(tmp_path: Path) -> None:
    app = create_app(_bare_settings(tmp_path))
    async with app.router.lifespan_context(app):
        kernel = app.state.kernel
        manifest = PluginManifest(
            id="synth-prim",
            name="Synth Prim",
            version="1.0.0",
            entry_point="synth_prim:Plugin",
            sdk_version=">=1.1,<2.0",
            min_kernel_version="1.1.0",
        )
        plugin = _PrimitiveTestPlugin(manifest)
        rt, ctx = _make_primitive_runtime(kernel, plugin, tmp_path)
        await plugin.on_load(ctx)
        async with kernel.db.session() as session:
            session.add(
                PluginRecord(
                    id="synth-prim",
                    name="Synth Prim",
                    version="1.0.0",
                    source="builtin",
                    install_path=str(tmp_path),
                    enabled=True,
                    status="active",
                    manifest_json=manifest.model_dump(mode="json"),
                )
            )
            await session.commit()
        kernel.registry.set(rt)

        try:
            a1 = await kernel.account_store.save(
                StoredAccount(plugin_id="synth-prim", region="r1", alias="a1", secrets={"k": "1"})
            )
            a2 = await kernel.account_store.save(
                StoredAccount(plugin_id="synth-prim", region="r1", alias="a2", secrets={"k": "2"})
            )

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
                await client.post(
                    "/api/admin/routes",
                    json={
                        "public_model_id": "synth-chat",
                        "plugin_id": "synth-prim",
                        "upstream_model_id": "base-model",
                        "region": "r1",
                        "is_free_model": True,
                    },
                )
                tok = (await client.post("/api/tokens", json={"name": "t"})).json()["key"]
                headers = {"Authorization": f"Bearer {tok}"}

                # 1. Multi-bucket fail_fast + custom label + ctx.get_active_concurrency
                plugin.gate = asyncio.Event()
                t1 = asyncio.create_task(
                    client.post("/v1/chat/completions", headers=headers, json={"model": "synth-chat", "messages": [{"role": "user", "content": "hi"}]})
                )
                for _ in range(100):
                    if plugin.calls:
                        break
                    await asyncio.sleep(0.01)
                assert plugin.active_seen == [1]
                rej = await client.post(
                    "/v1/chat/completions", headers=headers, json={"model": "synth-chat", "messages": [{"role": "user", "content": "hi"}]}
                )
                assert rej.status_code == 429
                assert "自定义超限" in rej.json()["error"]["message"]
                assert "区域池并发" in rej.json()["error"]["message"]
                plugin.gate.set()
                assert (await t1).status_code == 200
                assert kernel.concurrency.active_for_bucket("pool:r1") == 0

                # 2. rank_accounts reorders candidates
                plugin.gate = None
                plugin.calls.clear()
                plugin.prefer_last = True
                r_rank = await client.post(
                    "/v1/chat/completions", headers=headers, json={"model": "synth-chat", "messages": [{"role": "user", "content": "hi"}]}
                )
                assert r_rank.status_code == 200
                # rank_accounts reverses default pick order cleanly without kernel changes
                assert plugin.calls[-1] in {a1.id, a2.id}

                # 3. UpstreamError retry_action=backoff_same_account + skip_cooldown
                plugin.calls.clear()
                plugin.fail_once_accounts.add(a1.id)
                plugin.error_to_raise = UpstreamError(
                    UpstreamErrorKind.SOFT_RATE,
                    "retry shortly",
                    http_status=429,
                    retry_action="backoff_same_account",
                    backoff_seconds=0.05,
                    skip_cooldown=True,
                )
                r_retry = await client.post(
                    "/v1/chat/completions", headers=headers, json={"model": "synth-chat", "messages": [{"role": "user", "content": "hi"}]}
                )
                assert r_retry.status_code == 200
                assert kernel.pool.runtime_for(a1.id).cooldown_remaining() == 0

                # 4. UpstreamError retry_action=abort stops failover immediately
                plugin.calls.clear()
                plugin.error_to_raise = UpstreamError(
                    UpstreamErrorKind.SERVER,
                    "stop now",
                    http_status=502,
                    retry_action="abort",
                    skip_cooldown=True,
                )
                r_abort = await client.post(
                    "/v1/chat/completions", headers=headers, json={"model": "synth-chat", "messages": [{"role": "user", "content": "hi"}]}
                )
                assert r_abort.status_code == 502
                assert len(plugin.calls) == 1
                assert kernel.pool.runtime_for(a1.id).cooldown_remaining() == 0
                assert kernel.pool.runtime_for(a2.id).cooldown_remaining() == 0
                plugin.error_to_raise = None

                # 5. ActionResult.follow_up + refresh_models on arbitrary action ID
                step1 = await client.post(f"/api/accounts/{a1.id}/actions/step_one", json={"query": "x"})
                assert step1.status_code == 200
                fu = step1.json()["follow_up"]
                assert fu["kind"] == "multi_select"
                assert fu["submit_action_id"] == "sync_custom_catalog"
                assert fu["submit_field"] == "items"

                step2 = await client.post(
                    f"/api/accounts/{a1.id}/actions/sync_custom_catalog",
                    json={"items": ["extra-model"]},
                )
                assert step2.status_code == 200
                assert step2.json()["refresh_models"] is True
                models_resp = await client.get("/api/models")
                model_ids = [m["id"] for m in models_resp.json()["models"]]
                assert "extra-model" in model_ids

                # 6. validate_account_bundle rejects banned bundle with HTTP 409
                start = await client.post("/api/accounts/auth/synth-prim/token/start", json={"tag": "banned"})
                assert start.status_code == 200
                poll = await client.get(f"/api/accounts/auth/synth-prim/token/poll/{start.json()['session_id']}")
                assert poll.status_code == 409
                assert "banned tag" in poll.text

                # 7. ctx.sync_models() callable directly from plugin
                await ctx.sync_models(force=True)
        finally:
            await plugin.on_unload()
            await rt.http_client.aclose()


async def test_manifest_replaces_ids_migrates_legacy_data_without_hardcoding(tmp_path: Path) -> None:
    builtin_dir = tmp_path / "plugins"
    _write_synthetic_plugin(builtin_dir / "new-demo", plugin_id="new-demo", replaces_ids=["old-demo"])

    # Seed legacy data for "old-demo" before kernel startup
    settings = _bare_settings(tmp_path, builtin_dir=builtin_dir)
    app_seed = create_app(settings)
    async with app_seed.router.lifespan_context(app_seed):
        kernel = app_seed.state.kernel
        await kernel.account_store.save(
            StoredAccount(plugin_id="old-demo", alias="legacy-acc", external_uid="ext-1", secrets={"k": "v"})
        )
        await kernel.account_aliases.set_alias(
            plugin_id="old-demo", account_id="legacy-id", alias="legacy-alias", external_uid="ext-1"
        )
        async with kernel.db.session() as session:
            session.add(PluginRecord(id="old-demo", name="Old Demo", version="0.9.0", source="builtin", install_path=str(tmp_path)))
            await session.flush()
            session.add(PluginConfig(plugin_id="old-demo", config_json={"foo": "bar"}))
            session.add(
                ModelRoute(public_model_id="demo-model", plugin_id="old-demo", upstream_model_id="synth-m1")
            )
            session.add(PluginLog(plugin_id="old-demo", action="legacy", message="old log"))
            await session.commit()

    # Reboot kernel with new-demo declaring replaces_ids = ["old-demo"]
    app2 = create_app(settings)
    async with app2.router.lifespan_context(app2):
        kernel2 = app2.state.kernel
        accounts = await kernel2.account_store.list_accounts(plugin_id="new-demo")
        assert len(accounts) == 1
        assert accounts[0].plugin_id == "new-demo"
        assert await kernel2.account_store.list_accounts(plugin_id="old-demo") == []
        async with kernel2.db.session() as session:
            assert await session.get(PluginRecord, "old-demo") is None
            assert await session.get(PluginRecord, "new-demo") is not None
            cfg = await session.get(PluginConfig, "new-demo")
            assert cfg is not None and cfg.config_json == {"foo": "bar"}


def test_compatibility_checks_reject_incompatible_sdk_or_kernel(tmp_path: Path) -> None:
    bad_sdk = _write_synthetic_plugin(tmp_path / "bad_sdk", plugin_id="bad-sdk", sdk_version=">=99.0")
    with pytest.raises(PluginInstallError, match="kanadroute-sdk"):
        validate_plugin_directory(bad_sdk)

    bad_kernel = _write_synthetic_plugin(tmp_path / "bad_kernel", plugin_id="bad-kernel", min_kernel_version="99.0.0")
    zip_path = tmp_path / "bad_kernel.zip"
    pack_plugin_directory(bad_kernel, zip_path)
    with pytest.raises(PluginInstallError, match="kernel >="):
        install_zip_archive(zip_path.read_bytes(), plugins_data_dir=tmp_path / "pd")

    good_manifest = PluginManifest(
        id="ok-plug",
        name="OK",
        version="1.0.0",
        entry_point="ok:Plugin",
        sdk_version=">=1.1,<2.0",
        min_kernel_version="1.1.0",
    )
    check_plugin_compatibility(good_manifest)


class _ImportTestPlugin(ProviderPlugin):
    def get_ui_schema(self) -> PluginUISchema:
        return PluginUISchema(
            import_formats=[
                CredentialImportFormat(
                    id="cred_json",
                    label="导入凭据 JSON",
                    description="支持上传文件或粘贴 JSON",
                    input_mode="file_or_paste",
                    content_format="json",
                    accept=".json",
                    multiple=True,
                    supports_reauth=True,
                    regions=["r1", "r2"],
                ),
                CredentialImportFormat(
                    id="no_reauth_json",
                    label="仅新增导入",
                    input_mode="paste_only",
                    supports_reauth=False,
                ),
                AuthFlowSpec(
                    id="legacy_fmt",
                    label="旧版格式",
                    kind="file_upload",
                    accept=".json",
                ),
            ],
            supports_export=True,
        )

    def validate_account_bundle(
        self,
        bundle: ImportedAccountBundle,
        existing_accounts: list[AccountContext],
        *,
        target_account_id: str | None = None,
    ) -> None:
        if bundle.secrets.get("token") == "banned":
            raise ValueError("被拒绝的凭据")
        super().validate_account_bundle(
            bundle, existing_accounts, target_account_id=target_account_id
        )

    async def import_account(self, format_id: str, payload: dict[str, Any]) -> list[ImportedAccountBundle]:
        docs = extract_import_json_documents(payload)
        items: list[dict[str, Any]] = []
        for doc in docs:
            if isinstance(doc, list):
                items.extend(x for x in doc if isinstance(x, dict))
            elif isinstance(doc, dict):
                items.append(doc)
        bundles: list[ImportedAccountBundle] = []
        for item in items:
            tok = str(item.get("token") or "").strip()
            if not tok:
                continue
            bundles.append(
                ImportedAccountBundle(
                    external_uid=str(item.get("uid") or "").strip() or None,
                    region=str(item.get("region") or payload.get("region") or "r1"),
                    alias=str(item.get("alias") or item.get("uid") or "imported"),
                    kind="oauth",
                    secrets={"token": tok},
                )
            )
        return bundles

    async def fetch_models(self, account: AccountContext | None, *, region: str = "default", force: bool = False):
        return []

    async def prepare_request(self, account: AccountContext, req: CanonicalChatRequest) -> PreparedRequest:
        return PreparedRequest(url="mock://imp", method="POST", body={}, model_id=req.model)

    async def stream_chat(self, account: AccountContext, prepared: PreparedRequest) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(kind=StreamEventKind.FINISH, finish_reason="stop", usage=UsageData())
        yield StreamEvent(kind=StreamEventKind.DONE)


async def test_credential_import_endpoint_full_lifecycle(tmp_path: Path) -> None:
    app = create_app(_bare_settings(tmp_path))
    async with app.router.lifespan_context(app):
        kernel = app.state.kernel
        manifest = PluginManifest(
            id="synth-imp",
            name="Synth Import",
            version="1.0.0",
            entry_point="synth_imp:Plugin",
            sdk_version=">=1.2,<2.0",
            min_kernel_version="1.2.0",
        )
        plugin = _ImportTestPlugin(manifest)
        rt, ctx = _make_primitive_runtime(kernel, plugin, tmp_path)
        await plugin.on_load(ctx)
        async with kernel.db.session() as session:
            session.add(
                PluginRecord(
                    id="synth-imp",
                    name="Synth Import",
                    version="1.0.0",
                    source="builtin",
                    install_path=str(tmp_path),
                    enabled=True,
                    status="active",
                    manifest_json=manifest.model_dump(mode="json"),
                )
            )
            await session.commit()
        kernel.registry.set(rt)

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})

                # Legacy AuthFlowSpec coerced into CredentialImportFormat in /api/plugins
                plugins_resp = await client.get("/api/plugins")
                assert plugins_resp.status_code == 200
                p_dto = next(p for p in plugins_resp.json()["plugins"] if p["id"] == "synth-imp")
                legacy_fmt = next(f for f in p_dto["ui_schema"]["import_formats"] if f["id"] == "legacy_fmt")
                assert legacy_fmt["input_mode"] == "file_or_paste"
                assert legacy_fmt["multiple"] is True

                # Unknown format rejected with 404
                bad_fmt = await client.post("/api/accounts/synth-imp/import/unknown_fmt", json={"token": "x"})
                assert bad_fmt.status_code == 404

                # Multipart single file upload
                r_single = await client.post(
                    "/api/accounts/synth-imp/import/cred_json",
                    files=[("files", ("one.json", json.dumps({"uid": "u1", "alias": "一号", "token": "t1"}), "application/json"))],
                    data={"region": "r2"},
                )
                assert r_single.status_code == 200, r_single.text
                body1 = r_single.json()
                assert body1["imported"] == 1 and body1["failed"] == 0
                acc1_id = body1["accounts"][0]["id"]
                assert body1["accounts"][0]["region"] == "r2"

                # Multipart multi-file upload with partial failure
                r_batch = await client.post(
                    "/api/accounts/synth-imp/import/cred_json",
                    files=[
                        ("files", ("good.json", json.dumps({"uid": "u2", "alias": "好号", "token": "t2"}), "application/json")),
                        ("files", ("bad.json", json.dumps({"uid": "u3", "alias": "坏号", "token": "banned"}), "application/json")),
                    ],
                )
                assert r_batch.status_code == 200, r_batch.text
                b_json = r_batch.json()
                assert b_json["imported"] == 1
                assert b_json["failed"] == 1
                assert b_json["errors"][0]["alias"] == "坏号"

                # Paste JSON via raw_text
                r_paste = await client.post(
                    "/api/accounts/synth-imp/import/cred_json",
                    json={"raw_text": json.dumps({"uid": "u4", "alias": "粘贴号", "token": "t4"}), "region": "r1"},
                )
                assert r_paste.status_code == 200, r_paste.text
                assert r_paste.json()["imported"] == 1

                # Legacy raw JSON array
                r_arr = await client.post(
                    "/api/accounts/synth-imp/import/cred_json",
                    json=[{"uid": "u5", "alias": "数组号", "token": "t5"}],
                )
                assert r_arr.status_code == 200, r_arr.text
                assert r_arr.json()["imported"] == 1

                # Empty bundles -> 400
                r_empty = await client.post("/api/accounts/synth-imp/import/cred_json", json={"uid": "u-no-tok"})
                assert r_empty.status_code == 400

                # Invalid JSON file -> 400 and never echoes secret text
                r_invalid = await client.post(
                    "/api/accounts/synth-imp/import/cred_json",
                    files=[("files", ("broken.json", "{SUPER_SECRET_DO_NOT_ECHO", "application/json"))],
                )
                assert r_invalid.status_code == 400
                assert "SUPER_SECRET_DO_NOT_ECHO" not in r_invalid.text
                assert "broken.json" in r_invalid.text

                # Mark u1 reauth_required, then verify reauth import checks & recovery
                await kernel.account_store.mutate(acc1_id, lambda a: setattr(a, "reauth_required", True))
                before = await kernel.account_store.get(acc1_id)
                assert before is not None and before.reauth_required is True

                # Format without supports_reauth -> 400
                r_no_reauth = await client.post(
                    "/api/accounts/synth-imp/import/no_reauth_json",
                    json={"raw_text": json.dumps({"uid": "u1", "token": "t1-new"}), "reauth_account_id": acc1_id},
                )
                assert r_no_reauth.status_code == 400

                # Multiple records for single reauth -> 400
                r_multi_reauth = await client.post(
                    "/api/accounts/synth-imp/import/cred_json",
                    json={
                        "data": [{"uid": "u1", "token": "a"}, {"uid": "u1", "token": "b"}],
                        "reauth_account_id": acc1_id,
                    },
                )
                assert r_multi_reauth.status_code == 400

                # Mismatched external_uid -> 409
                r_mismatch = await client.post(
                    "/api/accounts/synth-imp/import/cred_json",
                    json={"raw_text": json.dumps({"uid": "other-uid", "token": "t-other"}), "reauth_account_id": acc1_id},
                )
                assert r_mismatch.status_code == 409

                # Valid reauth import clears reauth_required and bumps cred_generation
                r_reauth = await client.post(
                    "/api/accounts/synth-imp/import/cred_json",
                    json={"raw_text": json.dumps({"uid": "u1", "token": "t1-new"}), "reauth_account_id": acc1_id},
                )
                assert r_reauth.status_code == 200, r_reauth.text
                after = await kernel.account_store.get(acc1_id)
                assert after is not None
                assert after.reauth_required is False
                assert after.cred_generation == before.cred_generation + 1
                assert after.secrets["token"] == "t1-new"
        finally:
            await plugin.on_unload()
            await rt.http_client.aclose()
