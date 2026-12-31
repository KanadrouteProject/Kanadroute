"""Kernel unit & integration tests: DB, Keystore, RBAC, Billing, Pool, Concurrency, Gateway, Alerts, Prometheus."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.kernel.alerts import build_webhook_payload
from kanadroute.kernel.concurrency import ConcurrencyManager, ConcurrencyTicket
from kanadroute.kernel.plugin_installer import PluginInstallError, install_zip_archive, pack_plugin_directory
from kanadroute.security.keystore import Keystore
from kanadroute.security.redact import SecretRedactor
from kanadroute_sdk import (
    AccountContext,
    UpstreamError,
    UpstreamErrorKind,
)


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=Path(__file__).resolve().parents[2] / "plugins",
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )


def test_keystore_roundtrip_and_redactor(tmp_path: Path) -> None:
    ks = Keystore.from_settings(tmp_path)
    secret = {"access_token": "tok_super_secret_12345", "ak": "AKIA123456"}
    ct = ks.encrypt_json(secret)
    assert b"tok_super_secret" not in ct
    assert ks.decrypt_json(ct) == secret

    redactor = SecretRedactor()
    redactor.register(["tok_super_secret_12345"])
    scrubbed = redactor.redact('{"access_token": "tok_super_secret_12345", "ok": true}')
    assert "tok_super_secret_12345" not in scrubbed
    assert '"access_token": "***"' in scrubbed


def test_webhook_payload_builders() -> None:
    feishu, _ = build_webhook_payload(
        "feishu", event_type="reauth_required", title="Test", message="Body", secret="sec123"
    )
    assert feishu["msg_type"] == "interactive" and "sign" in feishu

    wecom, _ = build_webhook_payload("wecom", event_type="pool_low_health", title="Test", message="Body")
    assert wecom["msgtype"] == "markdown"

    tg, _ = build_webhook_payload(
        "telegram", event_type="test", title="T", message="M", telegram_chat_id="12345"
    )
    assert tg["chat_id"] == "12345"

    gen, hdrs = build_webhook_payload("generic", event_type="test", title="T", message="M", secret="abc")
    assert gen["source"] == "kanadroute" and hdrs["X-Kanadroute-Signature"].startswith("sha256=")


async def test_concurrency_dynamic_limits_and_cancel() -> None:
    cm = ConcurrencyManager()
    t1, t2 = ConcurrencyTicket(), ConcurrencyTicket()
    assert await cm.try_admit_global(t1, 1) is True
    assert await cm.try_admit_global(t2, 1) is False
    # Raise limit dynamically — takes effect immediately!
    assert await cm.try_admit_global(t2, 2) is True
    assert await cm.try_bind_account(t1, "p1", 0, "acc1", 1) is True
    assert await cm.try_bind_account(t2, "p1", 0, "acc1", 1) is False
    await cm.release(t1)
    assert await cm.try_bind_account(t2, "p1", 0, "acc1", 1) is True
    assert await cm.cancel_account("acc1") == 0  # no cancel_scope attached
    assert cm.active_for_account("acc1") == 1
    await cm.release(t2)
    assert cm.active_for_account("acc1") == 0


def test_plugin_installer_rejects_zip_slip(tmp_path: Path) -> None:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../evil.txt", "boom")
    with pytest.raises(PluginInstallError, match="Path traversal"):
        install_zip_archive(buf.getvalue(), plugins_data_dir=tmp_path / "plugins")


async def test_full_gateway_multi_user_hot_upload_lifecycle(tmp_path: Path) -> None:
    """End-to-end: Root login -> hot-upload template .zip -> create user/token -> call 3 protocols -> rollback/uninstall."""
    template_dir = Path(__file__).resolve().parents[2] / "tests/fixtures/my-provider"
    zip_path = tmp_path / "my-provider-1.0.0.zip"
    _, expected_sha = pack_plugin_directory(template_dir, zip_path)

    app = create_app(_make_settings(tmp_path))
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Health & Prometheus
            assert (await client.get("/healthz")).status_code == 200
            m_resp = await client.get("/metrics")
            assert m_resp.status_code == 200 and b"kanadroute_accounts_healthy" in m_resp.content

            # 2. Root login
            login = await client.post(
                "/api/auth/login", json={"username": "root", "password": "StrongPassword123!"}
            )
            assert login.status_code == 200

            # 3. Built-in 4 plugins loaded
            plug_list = (await client.get("/api/plugins")).json()["plugins"]
            ids = {p["id"] for p in plug_list}
            assert {"codearts", "qodercn", "traecn", "workbuddy", "apiconnector"}.issubset(ids)

            # 4. Hot-upload template plugin `.zip` (NO restart!)
            up = await client.post(
                "/api/plugins/upload",
                files={"file": ("my-provider-1.0.0.zip", zip_path.read_bytes(), "application/zip")},
            )
            assert up.status_code == 200, up.text
            assert up.json()["id"] == "my-provider"
            assert up.json()["sha256"] == expected_sha

            # 5. Add account via declarative auth flow
            start = await client.post(
                "/api/accounts/auth/my-provider/api_key/start",
                json={"alias": "Demo #1", "token": "demo-tok-123"},
            )
            assert start.status_code == 200
            sid = start.json()["session_id"]
            poll = await client.get(f"/api/accounts/auth/my-provider/api_key/poll/{sid}")
            assert poll.status_code == 200 and poll.json()["status"] == "completed"
            acc_id = poll.json()["account"]["id"]

            # 6. Sync model routes (account auth already hot-loaded demo-chat) & issue API token
            sync_r = await client.post("/api/admin/routes/sync?force=true")
            assert sync_r.status_code == 200 and sync_r.json()["total_models"] >= 1

            tok_r = await client.post("/api/tokens", json={"name": "E2E Key"})
            assert tok_r.status_code == 200
            api_key = tok_r.json()["key"]
            auth_h = {"Authorization": f"Bearer {api_key}"}

            # 7. OpenAI Chat Completions (non-stream & stream)
            models_r = await client.get("/v1/models", headers=auth_h)
            assert models_r.status_code == 200
            assert any(m["id"] == "my-provider/demo-chat" for m in models_r.json()["data"])

            chat_r = await client.post(
                "/v1/chat/completions",
                headers=auth_h,
                json={"model": "my-provider/demo-chat", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert chat_r.status_code == 200, chat_r.text
            assert "Echo: hi" in chat_r.json()["choices"][0]["message"]["content"]

            # 8. OpenAI Responses API (`/v1/responses`)
            resp_api = await client.post(
                "/v1/responses",
                headers=auth_h,
                json={"model": "my-provider/demo-chat", "input": "ping responses"},
            )
            assert resp_api.status_code == 200, resp_api.text
            assert "Echo: ping responses" in resp_api.json()["output_text"]

            # 9. Anthropic Messages API (`/v1/messages`) & count_tokens
            anth_r = await client.post(
                "/v1/messages",
                headers={"x-api-key": api_key},
                json={
                    "model": "my-provider/demo-chat",
                    "max_tokens": 256,
                    "messages": [{"role": "user", "content": "ping claude"}],
                },
            )
            assert anth_r.status_code == 200, anth_r.text
            text_blocks = [b["text"] for b in anth_r.json()["content"] if b["type"] == "text"]
            assert any("Echo: ping claude" in t for t in text_blocks)

            cnt_r = await client.post(
                "/v1/messages/count_tokens",
                headers={"x-api-key": api_key},
                json={"messages": [{"role": "user", "content": "hello world"}]},
            )
            assert cnt_r.status_code == 200 and cnt_r.json()["input_tokens"] > 0

            # 10. Check logs recorded all 3 protocols
            logs_r = await client.get("/api/logs")
            assert logs_r.status_code == 200
            protos = {it["protocol"] for it in logs_r.json()["items"]}
            assert {"openai_chat", "openai_responses", "anthropic"}.issubset(protos)

            # 11. Pinned single-account route
            pin_r = await client.post(
                f"/v1/a/my-provider/{acc_id}/chat/completions",
                headers=auth_h,
                json={"model": "my-provider/demo-chat", "messages": [{"role": "user", "content": "pinned"}]},
            )
            assert pin_r.status_code == 200

            # 12. Plugin action (check-in)
            act_r = await client.post(f"/api/accounts/{acc_id}/actions/checkin", json={})
            assert act_r.status_code == 200 and act_r.json()["ok"] is True

            # 13. Hot uninstall uploaded plugin
            del_r = await client.delete("/api/plugins/my-provider?delete_accounts=true")
            assert del_r.status_code == 200
            plug_ids_after = {p["id"] for p in (await client.get("/api/plugins")).json()["plugins"]}
            assert "my-provider" not in plug_ids_after


async def test_pool_cas_reauth_and_free_whitelist(tmp_path: Path) -> None:
    """Verify WorkBuddy invariants: stale generation never locks, refresh never clears reauth, free whitelist respects manual disable."""
    app = create_app(_make_settings(tmp_path))
    async with app.router.lifespan_context(app):
        kernel = app.state.kernel
        from kanadroute.kernel.account_store import StoredAccount

        acc = await kernel.account_store.save(
            StoredAccount(
                plugin_id="workbuddy",
                region="cn",
                alias="wb1",
                cred_generation=2,
                secrets={"access_token": "a"},
            )
        )
        aid = acc.id
        acc_file = kernel.account_store.account_file_path("workbuddy", aid)
        assert acc_file.is_file()

        # Stale generation 1 cannot lock generation 2!
        locked = await kernel.pool.lock_for_reauth(aid, code="12153", reason="late", expected_generation=1)
        assert locked is False
        assert not (await kernel.pool.load_account_context(aid)).reauth_required

        # Matching generation 2 locks properly
        locked = await kernel.pool.lock_for_reauth(aid, code="12153", reason="dead", expected_generation=2)
        assert locked is True
        assert (await kernel.pool.load_account_context(aid)).reauth_required

        # Ordinary refresh (clear_reauth=False) MUST NOT clear reauth_required!
        await kernel.pool.save_secrets(aid, {"access_token": "b"}, increment_generation=True, clear_reauth=False)
        assert (await kernel.pool.load_account_context(aid)).reauth_required is True

        # Free model MUST NOT bypass reauth lock
        wb = kernel.registry.get("workbuddy").instance
        cands = await kernel.pool.pick_candidates(wb, model_id="hy3", region="cn", is_free_model=True)
        assert cands == []


async def test_scheduler_plugin_jobs_have_next_run_time_and_execute() -> None:
    """Plugin jobs with run_on_startup=False must get a real next_run_time (not paused with None)."""
    import asyncio

    from kanadroute.kernel.scheduler import KernelScheduler
    from kanadroute_sdk import ScheduledJobSpec

    sched = KernelScheduler()
    sched.start()
    try:
        ran = asyncio.Event()
        calls: list[str] = []

        async def runner(jid: str) -> dict[str, int]:
            calls.append(jid)
            if jid == "tick":
                ran.set()
            return {"ok": 1}

        specs = [
            ScheduledJobSpec(
                id="checkin",
                label="Daily Checkin",
                trigger="cron",
                cron="0 9,21 * * *",
                timezone="Asia/Shanghai",
                enabled=True,
                run_on_startup=False,
                handler_name="run_scheduled_job",
            ),
            ScheduledJobSpec(
                id="tick",
                label="Fast Tick",
                trigger="interval",
                interval_seconds=5,
                enabled=True,
                run_on_startup=False,
                handler_name="run_scheduled_job",
            ),
        ]
        sched.register_plugin_jobs("demo", specs, runner)

        jobs = {j["id"]: j for j in sched.list_jobs("demo")}
        assert jobs["checkin"]["next_run_at"] is not None
        assert jobs["checkin"]["next_run_at"].endswith("+08:00")
        assert jobs["tick"]["next_run_at"] is not None

        # Verify interval job actually fires automatically without run_on_startup=True
        await asyncio.wait_for(ran.wait(), timeout=7.0)
        assert "tick" in calls
        await asyncio.sleep(0.05)

        first_last_run = next(j["last_run_at"] for j in sched.list_jobs("demo") if j["id"] == "tick")
        assert first_last_run is not None

        # Re-registering preserves last_run_at and keeps next_run_at populated
        sched.register_plugin_jobs("demo", specs, runner)
        jobs_after = {j["id"]: j for j in sched.list_jobs("demo")}
        assert jobs_after["tick"]["last_run_at"] == first_last_run
        assert jobs_after["checkin"]["next_run_at"] is not None
    finally:
        await sched.stop()


async def test_workbuddy_free_whitelist_429_failover_and_cooldowns(tmp_path: Path) -> None:
    """Verify HARD_CREDIT exemption, SOFT_RATE respect, bare/prefixed MODEL_RATE(6004) matching, and gateway failover."""
    from kanadroute.kernel.account_store import StoredAccount
    from kanadroute_sdk import StreamEvent, StreamEventKind, UsageData

    app = create_app(_make_settings(tmp_path))
    async with app.router.lifespan_context(app):
        kernel = app.state.kernel
        wb = kernel.registry.get("workbuddy").instance

        acc1 = await kernel.account_store.save(
            StoredAccount(
                plugin_id="workbuddy",
                region="cn",
                alias="wb-1",
                external_uid="u-wb-1",
                secrets={"access_token": "t1", "domain": "copilot.tencent.com"},
            )
        )
        acc2 = await kernel.account_store.save(
            StoredAccount(
                plugin_id="workbuddy",
                region="cn",
                alias="wb-2",
                external_uid="u-wb-2",
                secrets={"access_token": "t2", "domain": "copilot.tencent.com"},
            )
        )

        # 1. HARD_CREDIT is exempted by free_models whitelist, blocked for paid models
        await kernel.pool.apply_error(
            acc1.to_context(),
            UpstreamError(
                UpstreamErrorKind.HARD_CREDIT,
                "no credit",
                http_status=402,
                cooldown_until=time.time() + 3600,
            ),
            model_id="deepseek-v4.1-flash",
        )
        paid_cands = await kernel.pool.pick_candidates(
            wb, model_id="cn:glm-5.4", region="cn", is_free_model=False
        )
        assert [c.id for c in paid_cands] == [acc2.id]
        free_cands = await kernel.pool.pick_candidates(
            wb, model_id="cn:deepseek-v4.1-flash", region="cn", is_free_model=True
        )
        assert {c.id for c in free_cands} == {acc1.id, acc2.id}

        # Clear hard credit and test SOFT_RATE (429) on free model
        kernel.pool.clear_credit_cooldown(acc1.id)
        await kernel.pool.apply_error(
            acc1.to_context(),
            UpstreamError(UpstreamErrorKind.SOFT_RATE, "429 limit", http_status=429, retry_after=120.0),
            model_id="deepseek-v4.1-flash",
        )
        # Healthy acc2 must be chosen ahead of soft-cooled acc1 even for a free model
        cands_after_429 = await kernel.pool.pick_candidates(
            wb, model_id="cn:deepseek-v4.1-flash", region="cn", is_free_model=True
        )
        assert [c.id for c in cands_after_429] == [acc2.id]

        # When both are soft-cooled, fallback orders by earliest expiry
        await kernel.pool.apply_error(
            acc2.to_context(),
            UpstreamError(UpstreamErrorKind.SOFT_RATE, "429 limit", http_status=429, retry_after=30.0),
            model_id="deepseek-v4.1-flash",
        )
        fallback_cands = await kernel.pool.pick_candidates(
            wb, model_id="cn:deepseek-v4.1-flash", region="cn", is_free_model=True
        )
        assert [c.id for c in fallback_cands] == [acc2.id, acc1.id]

        # 2. MODEL_RATE (6004) with bare model_id matches prefixed cn:<model>, not global:<model> or other model
        kernel.pool.runtime_for(acc1.id).soft_rate_until = 0.0
        kernel.pool.runtime_for(acc2.id).soft_rate_until = 0.0
        await kernel.pool.apply_error(
            acc1.to_context(),
            UpstreamError(
                UpstreamErrorKind.MODEL_RATE,
                '{"code":6004}',
                http_status=429,
                upstream_code="6004",
                cooldown_until=time.time() + 1800,
                model_id="deepseek-v4.1-flash",
            ),
        )
        rt1 = kernel.pool.runtime_for(acc1.id)
        assert rt1.is_model_rate_limited("cn:deepseek-v4.1-flash", time.time()) is True
        assert rt1.is_model_rate_limited("deepseek-v4.1-flash", time.time()) is True
        assert rt1.is_model_rate_limited("cn:hy4.1-flash", time.time()) is False

        # Prefixed entry does NOT collide across regions
        rt1.model_rate_until.clear()
        rt1.model_rate_until["cn:deepseek-v4.1-flash"] = time.time() + 1800
        assert rt1.is_model_rate_limited("cn:deepseek-v4.1-flash", time.time()) is True
        assert rt1.is_model_rate_limited("global:deepseek-v4.1-flash", time.time()) is False
        rt1.model_rate_until.clear()

        # 3. End-to-end gateway failover & subsequent routing skips cooled acc1
        calls: list[str] = []
        fail_first_id: dict[str, bool] = {"armed": True}
        first_failed_acc: list[str] = []

        async def fake_stream(account, prepared):  # noqa: ARG001
            calls.append(account.id)
            if fail_first_id["armed"]:
                fail_first_id["armed"] = False
                first_failed_acc.append(account.id)
                raise UpstreamError(
                    UpstreamErrorKind.SOFT_RATE,
                    "rate limited",
                    http_status=429,
                    retry_after=120.0,
                )
            yield StreamEvent(kind=StreamEventKind.DELTA, content=f"ok:{account.id}")
            yield StreamEvent(
                kind=StreamEventKind.FINISH,
                finish_reason="stop",
                usage=UsageData(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            )
            yield StreamEvent(kind=StreamEventKind.DONE)

        wb.stream_chat = fake_stream

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            await client.post(
                "/api/admin/routes",
                json={
                    "public_model_id": "cn:deepseek-v4.1-flash",
                    "plugin_id": "workbuddy",
                    "upstream_model_id": "cn:deepseek-v4.1-flash",
                    "region": "cn",
                    "is_free_model": True,
                },
            )
            tok = (await client.post("/api/tokens", json={"name": "wb-429-key"})).json()["key"]
            headers = {"Authorization": f"Bearer {tok}"}

            r1 = await client.post(
                "/v1/chat/completions",
                headers=headers,
                json={"model": "cn:deepseek-v4.1-flash", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert r1.status_code == 200, r1.text
            assert len(calls) == 2
            failed_id = first_failed_acc[0]
            other_id = acc2.id if failed_id == acc1.id else acc1.id
            assert calls == [failed_id, other_id]

            # Next request goes straight to healthy other_id without hitting failed_id
            calls.clear()
            r2 = await client.post(
                "/v1/chat/completions",
                headers=headers,
                json={"model": "cn:deepseek-v4.1-flash", "messages": [{"role": "user", "content": "hi2"}]},
            )
            assert r2.status_code == 200, r2.text
            assert calls == [other_id]
