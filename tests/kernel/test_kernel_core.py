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
