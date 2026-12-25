"""Advanced feature tests: Fallback chains, hot-upgrade & rollback, remote registry SHA-256 verify, safe 422."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from unittest.mock import patch

import httpx
from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.kernel.plugin_installer import pack_plugin_directory


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=Path(__file__).resolve().parents[2] / "plugins",
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )


async def test_hot_upgrade_and_rollback_plugin(tmp_path: Path) -> None:
    src_template = Path(__file__).resolve().parents[2] / "tests/fixtures/my-provider"
    v1_dir = tmp_path / "tpl_v1"
    v2_dir = tmp_path / "tpl_v2"
    shutil.copytree(src_template, v1_dir)
    shutil.copytree(src_template, v2_dir)

    toml_v2 = (v2_dir / "plugin.toml").read_text(encoding="utf-8").replace('version = "1.0.0"', 'version = "1.1.0"')
    (v2_dir / "plugin.toml").write_text(toml_v2, encoding="utf-8")

    z1 = tmp_path / "p-1.0.0.zip"
    z2 = tmp_path / "p-1.1.0.zip"
    pack_plugin_directory(v1_dir, z1)
    pack_plugin_directory(v2_dir, z2)

    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})

            r1 = await client.post("/api/plugins/upload", files={"file": ("p1.zip", z1.read_bytes(), "application/zip")})
            assert r1.status_code == 200 and r1.json()["version"] == "1.0.0"

            r2 = await client.post("/api/plugins/upload", files={"file": ("p2.zip", z2.read_bytes(), "application/zip")})
            assert r2.status_code == 200 and r2.json()["version"] == "1.1.0"

            rb = await client.post("/api/plugins/my-provider/rollback")
            assert rb.status_code == 200 and rb.json()["version"] == "1.0.0"


async def test_fallback_chain_cascades_and_safe_422(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Safe 422 must NEVER echo submitted password
            bad = await client.post("/api/auth/login", json={"username": "root", "password": 123})
            assert bad.status_code == 422
            assert "input" not in bad.text

            # 2. Login & upload template plugin
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            z = tmp_path / "tpl.zip"
            pack_plugin_directory(Path(__file__).resolve().parents[2] / "tests/fixtures/my-provider", z)
            await client.post("/api/plugins/upload", files={"file": ("tpl.zip", z.read_bytes(), "application/zip")})

            s = await client.post("/api/accounts/auth/my-provider/api_key/start", json={"alias": "FB", "token": "t"})
            await client.get(f"/api/accounts/auth/my-provider/api_key/poll/{s.json()['session_id']}")
            await client.post("/api/admin/routes/sync?force=true")

            # Configure fallback: nonexistent -> my-provider/demo-chat
            fc = await client.post(
                "/api/admin/fallback-chains",
                json={
                    "source_model": "missing-primary",
                    "fallback_models": ["my-provider/demo-chat"],
                    "enabled": True,
                    "trigger_on_status": ["no_account", "429", "5xx"],
                },
            )
            assert fc.status_code == 200

            tok = (await client.post("/api/tokens", json={"name": "FB Key"})).json()["key"]
            resp = await client.post(
                "/v1/chat/completions",
                headers={"Authorization": f"Bearer {tok}"},
                json={"model": "missing-primary", "messages": [{"role": "user", "content": "fallback works"}]},
            )
            assert resp.status_code == 200, resp.text
            assert "Echo: fallback works" in resp.json()["choices"][0]["message"]["content"]


async def test_remote_registry_sha256_verification(tmp_path: Path) -> None:
    z = tmp_path / "tpl.zip"
    pack_plugin_directory(Path(__file__).resolve().parents[2] / "tests/fixtures/my-provider", z)
    archive = z.read_bytes()
    good_sha = hashlib.sha256(archive).hexdigest()

    def _mock_transport(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/index.json"):
            return httpx.Response(
                200,
                json={
                    "name": "Test Registry",
                    "plugins": [
                        {
                            "id": "my-provider",
                            "name": "My Provider",
                            "version": "1.0.0",
                            "download_url": "https://registry.test/my-provider.zip",
                            "sha256": good_sha,
                        }
                    ],
                },
            )
        return httpx.Response(200, content=archive)

    orig_async_client = httpx.AsyncClient

    def _patched_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(_mock_transport)
        return orig_async_client(*args, **kwargs)

    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            src_id = (
                await client.post(
                    "/api/plugins/registries",
                    json={"name": "Test Reg", "index_url": "https://registry.test/index.json"},
                )
            ).json()["id"]

            with patch("kanadroute.kernel.registry_client.httpx.AsyncClient", _patched_client):
                sync_r = await client.post(f"/api/plugins/registries/{src_id}/sync")
                assert sync_r.status_code == 200 and sync_r.json()["count"] == 1
                inst_r = await client.post(f"/api/plugins/registries/{src_id}/install/my-provider")
                assert inst_r.status_code == 200 and inst_r.json()["id"] == "my-provider"


async def test_auth_wallpapers_upload_config_and_reset(tmp_path: Path) -> None:
    png_1x1 = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15c\x89\x00\x00\x00\rIDATx\x9cc`\x00\x00"
        b"\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Unauthenticated bootstrap returns default wallpaper
            boot = await client.get("/api/auth/bootstrap")
            assert boot.status_code == 200
            wp_default = boot.json()["auth_wallpapers"]
            assert wp_default["items"][0]["url"] == "/wallpapers/default-auth.jpg"

            # 2. Path traversal filenames are rejected
            bad = await client.get("/api/wallpapers/files/../secret.png")
            assert bad.status_code in (400, 404)
            bad2 = await client.get("/api/wallpapers/files/not-a-valid-name.png")
            assert bad2.status_code == 400

            # 3. Login & upload a valid PNG wallpaper
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            up = await client.post(
                "/api/system/wallpapers/upload",
                files={"file": ("my-wall.png", png_1x1, "image/png")},
            )
            assert up.status_code == 200, up.text
            uploaded_url = up.json()["item"]["url"]
            assert uploaded_url.startswith("/api/wallpapers/files/") and uploaded_url.endswith(".png")

            # 4. Uploaded wallpaper is readable without login
            await client.post("/api/auth/logout")
            pub = await client.get(uploaded_url)
            assert pub.status_code == 200
            assert pub.content == png_1x1

            # 5. Admin PUT updates rotation & blur strength
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            cfg = up.json()["config"]
            cfg["blur_strength"] = 24
            cfg["interval_seconds"] = 12
            cfg["order"] = "random"
            put_r = await client.put("/api/system/wallpapers", json=cfg)
            assert put_r.status_code == 200
            assert put_r.json()["blur_strength"] == 24
            assert put_r.json()["order"] == "random"

            # 6. Reset restores default single wallpaper
            rst = await client.post("/api/system/wallpapers/reset")
            assert rst.status_code == 200
            assert len(rst.json()["items"]) == 1
            assert rst.json()["items"][0]["url"] == "/wallpapers/default-auth.jpg"


async def test_plugin_behavior_logs_recorded_and_filtered(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})

            # Trigger disable -> enable -> config update on qoder
            d_r = await client.post("/api/plugins/qodercn/disable")
            assert d_r.status_code == 200
            e_r = await client.post("/api/plugins/qodercn/enable")
            assert e_r.status_code == 200
            cfg = (await client.get("/api/plugins/qodercn/config")).json()["config"]
            c_r = await client.put("/api/plugins/qodercn/config", json={"config": cfg})
            assert c_r.status_code == 200

            all_logs = await client.get("/api/plugins/logs")
            assert all_logs.status_code == 200
            body = all_logs.json()
            plugin_ids = {p["plugin_id"] for p in body["plugins"]}
            assert {"qodercn", "workbuddy", "codearts", "traecn"}.issubset(plugin_ids)

            qoder_logs = await client.get("/api/plugins/qodercn/logs")
            assert qoder_logs.status_code == 200
            actions = {item["action"] for item in qoder_logs.json()["items"]}
            assert {"lifecycle.load", "lifecycle.disable", "lifecycle.enable", "config.update"}.issubset(actions)

            filtered = await client.get("/api/plugins/qodercn/logs?action=config.update")
            assert filtered.status_code == 200
            assert all(it["action"] == "config.update" and it["plugin_id"] == "qodercn" for it in filtered.json()["items"])


async def test_no_hardcoded_models_and_scheduled_hot_sync(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})

            # 1. With zero upstream accounts, built-in plugins expose ZERO hardcoded default models
            cat0 = await client.get("/api/admin/models/catalog")
            assert cat0.status_code == 200
            assert cat0.json()["models"] == []

            sq0 = await client.get("/api/models")
            assert sq0.status_code == 200
            assert sq0.json()["models"] == []

            tok = (await client.post("/api/tokens", json={"name": "Zero Model Key"})).json()["key"]
            v1m0 = await client.get("/v1/models", headers={"Authorization": f"Bearer {tok}"})
            assert v1m0.status_code == 200
            assert v1m0.json()["data"] == []

            # 2. Configure scheduled periodic model sync (enabled -> 15 min, then disabled)
            sc_on = await client.put(
                "/api/admin/models/sync-config",
                json={"enabled": True, "interval_minutes": 15, "on_startup": True, "prune_stale": True},
            )
            assert sc_on.status_code == 200
            assert sc_on.json()["sync"]["enabled"] is True
            assert sc_on.json()["sync"]["interval_minutes"] == 15
            assert sc_on.json()["sync"]["next_sync_at"] is not None
            jobs = app.state.kernel.scheduler.list_jobs("system")
            ms_job = next(j for j in jobs if j["id"] == "model_sync")
            assert ms_job["interval_seconds"] == 900

            sc_off = await client.put(
                "/api/admin/models/sync-config",
                json={"enabled": False, "interval_minutes": 15, "on_startup": True, "prune_stale": True},
            )
            assert sc_off.status_code == 200
            assert sc_off.json()["sync"]["enabled"] is False
            assert sc_off.json()["sync"]["next_sync_at"] is None

            # 3. Hot-upload template plugin: still 0 models before any account exists
            z = tmp_path / "tpl_hot.zip"
            pack_plugin_directory(Path(__file__).resolve().parents[2] / "tests/fixtures/my-provider", z)
            up = await client.post("/api/plugins/upload", files={"file": ("tpl_hot.zip", z.read_bytes(), "application/zip")})
            assert up.status_code == 200
            assert (await client.get("/api/admin/models/catalog")).json()["models"] == []

            # 4. Adding an account hot-loads live model into catalog & routes automatically
            s = await client.post("/api/accounts/auth/my-provider/api_key/start", json={"alias": "HotAcc", "token": "t"})
            poll = await client.get(f"/api/accounts/auth/my-provider/api_key/poll/{s.json()['session_id']}")
            assert poll.status_code == 200 and poll.json()["status"] == "completed"
            acc_id = poll.json()["account"]["id"]

            cat1 = await client.get("/api/admin/models/catalog")
            assert any(m["id"] == "my-provider/demo-chat" for m in cat1.json()["models"])

            # 5. Deleting the last account prunes auto-synced route back to 0 models
            del_acc = await client.delete(f"/api/accounts/{acc_id}")
            assert del_acc.status_code == 200
            assert (await client.get("/api/admin/models/catalog")).json()["models"] == []


async def test_admin_user_edit_and_group_model_whitelist(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})

            # Load template plugin + account so live model exists
            z = tmp_path / "tpl_grp.zip"
            pack_plugin_directory(Path(__file__).resolve().parents[2] / "tests/fixtures/my-provider", z)
            await client.post("/api/plugins/upload", files={"file": ("tpl_grp.zip", z.read_bytes(), "application/zip")})
            s = await client.post("/api/accounts/auth/my-provider/api_key/start", json={"alias": "GrpAcc", "token": "t"})
            await client.get(f"/api/accounts/auth/my-provider/api_key/poll/{s.json()['session_id']}")

            # 1. Create group `beta` with empty whitelist (`[]` -> 0 models permitted)
            g_res = await client.post(
                "/api/admin/groups",
                json={"name": "beta", "description": "Beta group", "multiplier": 0.5, "allowed_models": []},
            )
            assert g_res.status_code == 200
            beta_id = g_res.json()["id"]
            assert g_res.json()["allowed_models"] == []

            # 2. Create user `alice` in `beta` with $2.00
            u_res = await client.post(
                "/api/admin/users",
                json={
                    "username": "alice",
                    "email": "alice@old.test",
                    "password": "AlicePassword1!",
                    "role": "user",
                    "group_id": beta_id,
                    "quota_micro": 2_000_000,
                },
            )
            assert u_res.status_code == 200
            alice_id = u_res.json()["id"]

            # Root cannot disable itself
            root_id = next(u["id"] for u in (await client.get("/api/admin/users")).json()["users"] if u["username"] == "root")
            self_dis = await client.patch(f"/api/admin/users/{root_id}", json={"status": "disabled"})
            assert self_dis.status_code == 400

            # 3. Edit existing user `alice`: email, exact quota $15.00, reset password, disable & re-enable
            p_res = await client.patch(
                f"/api/admin/users/{alice_id}",
                json={
                    "email": "alice@new.test",
                    "quota_micro": 15_000_000,
                    "quota_remark": "Set exact balance",
                    "password": "NewAlicePassword2!",
                    "status": "disabled",
                },
            )
            assert p_res.status_code == 200 and p_res.json()["quota_micro"] == 15_000_000

            # Disabled user cannot log in
            await client.post("/api/auth/logout")
            dis_login = await client.post("/api/auth/login", json={"username": "alice", "password": "NewAlicePassword2!"})
            assert dis_login.status_code in (401, 403)

            # Re-enable alice as root and verify new password works
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            await client.patch(f"/api/admin/users/{alice_id}", json={"status": "active"})
            alice_dto = next(u for u in (await client.get("/api/admin/users")).json()["users"] if u["id"] == alice_id)
            assert alice_dto["email"] == "alice@new.test"
            assert alice_dto["group_id"] == beta_id

            # Verify ledger delta = 13_000_000
            from kanadroute.db.models import BillingLedger
            from sqlalchemy import select
            async with app.state.kernel.db.session() as session:
                entries = (
                    await session.execute(select(BillingLedger).where(BillingLedger.user_id == alice_id))
                ).scalars().all()
            assert any(e.kind == "admin_set" and e.delta_micro == 13_000_000 for e in entries)

            # 4. Login as alice, issue token, verify empty whitelist blocks ALL models
            await client.post("/api/auth/logout")
            ok_login = await client.post("/api/auth/login", json={"username": "alice", "password": "NewAlicePassword2!"})
            assert ok_login.status_code == 200
            alice_tok = (await client.post("/api/tokens", json={"name": "Alice Key"})).json()["key"]
            h = {"Authorization": f"Bearer {alice_tok}"}
            assert (await client.get("/v1/models", headers=h)).json()["data"] == []
            blocked = await client.post(
                "/v1/chat/completions",
                headers=h,
                json={"model": "my-provider/demo-chat", "messages": [{"role": "user", "content": "hi"}]},
            )
            assert blocked.status_code == 403

            # 5. Root assigns `my-provider/demo-chat` to group `beta` -> alice now has access!
            await client.post("/api/auth/logout")
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            upd_g = await client.patch(
                f"/api/admin/groups/{beta_id}",
                json={"allowed_models": ["my-provider/demo-chat"]},
            )
            assert upd_g.status_code == 200
            assert upd_g.json()["group"]["allowed_models"] == ["my-provider/demo-chat"]
            assert any(m["id"] == "my-provider/demo-chat" for m in (await client.get("/v1/models", headers=h)).json()["data"])
            ok_chat = await client.post(
                "/v1/chat/completions",
                headers=h,
                json={"model": "my-provider/demo-chat", "messages": [{"role": "user", "content": "allowed"}]},
            )
            assert ok_chat.status_code == 200

            # 6. Deleting default group fails; deleting `beta` reassigns alice to default
            groups_list = (await client.get("/api/admin/groups")).json()["groups"]
            def_grp = next(g for g in groups_list if g["is_default"])
            assert (await client.delete(f"/api/admin/groups/{def_grp['id']}")).status_code == 400
            del_beta = await client.delete(f"/api/admin/groups/{beta_id}")
            assert del_beta.status_code == 200 and del_beta.json()["reassigned_users"] == 1
            alice_after = next(u for u in (await client.get("/api/admin/users")).json()["users"] if u["id"] == alice_id)
            assert alice_after["group_id"] == def_grp["id"]


async def test_api_token_detailed_lifecycle_and_group_binding(tmp_path: Path) -> None:
    from datetime import datetime, timedelta, timezone

    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})

            # Load template plugin + account so my-provider/demo-chat is live
            z = tmp_path / "tpl_tok.zip"
            pack_plugin_directory(Path(__file__).resolve().parents[2] / "tests/fixtures/my-provider", z)
            await client.post("/api/plugins/upload", files={"file": ("tpl_tok.zip", z.read_bytes(), "application/zip")})
            s = await client.post("/api/accounts/auth/my-provider/api_key/start", json={"alias": "TokAcc", "token": "t"})
            await client.get(f"/api/accounts/auth/my-provider/api_key/poll/{s.json()['session_id']}")

            # Create `locked` group (0 models allowed) and `tok-vip` group (allows demo-chat, x0.5)
            locked_id = (
                await client.post(
                    "/api/admin/groups",
                    json={"name": "locked", "description": "No models", "multiplier": 1.0, "allowed_models": []},
                )
            ).json()["id"]
            vip_id = (
                await client.post(
                    "/api/admin/groups",
                    json={
                        "name": "tok-vip",
                        "description": "VIP token group",
                        "multiplier": 0.5,
                        "allowed_models": ["my-provider/demo-chat"],
                    },
                )
            ).json()["id"]

            # Create regular user `carol` in `locked`
            carol_id = (
                await client.post(
                    "/api/admin/users",
                    json={
                        "username": "carol",
                        "password": "CarolPassword1!",
                        "role": "user",
                        "group_id": locked_id,
                        "quota_micro": 10_000_000,
                    },
                )
            ).json()["id"]

            # Root sees all groups and live models in /api/tokens/options
            root_opts = (await client.get("/api/tokens/options")).json()
            assert root_opts["can_select_any_group"] is True
            assert {locked_id, vip_id}.issubset({g["id"] for g in root_opts["groups"]})
            assert any(m["id"] == "my-provider/demo-chat" for m in root_opts["models"])

            # Regular user `carol` only sees `locked` and cannot bind `tok-vip`
            await client.post("/api/auth/logout")
            await client.post("/api/auth/login", json={"username": "carol", "password": "CarolPassword1!"})
            carol_opts = (await client.get("/api/tokens/options")).json()
            assert carol_opts["can_select_any_group"] is False
            assert [g["id"] for g in carol_opts["groups"]] == [locked_id]
            esc = await client.post("/api/tokens", json={"name": "TryEscalate", "group_id": vip_id})
            assert esc.status_code == 403

            # Root creates a token for `carol` bound explicitly to `tok-vip`
            await client.post("/api/auth/logout")
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            exp_iso = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
            created = await client.post(
                "/api/tokens",
                json={
                    "name": "Carol VIP Key",
                    "user_id": carol_id,
                    "group_id": vip_id,
                    "quota_limit_micro": 10_000_000,
                    "rpm_limit": 60,
                    "expires_at": exp_iso,
                },
            )
            assert created.status_code == 200, created.text
            tok_dto = created.json()["token"]
            tok_id = tok_dto["id"]
            old_key = created.json()["key"]
            assert tok_dto["inherits_user_group"] is False
            assert tok_dto["effective_group_name"] == "tok-vip"
            assert tok_dto["effective_group_multiplier"] == 0.5
            assert tok_dto["owner_username"] == "carol"

            # Token overrides carol's `locked` group with `tok-vip` -> allowed!
            h_old = {"Authorization": f"Bearer {old_key}"}
            assert any(m["id"] == "my-provider/demo-chat" for m in (await client.get("/v1/models", headers=h_old)).json()["data"])
            chat_ok = await client.post(
                "/v1/chat/completions",
                headers=h_old,
                json={"model": "my-provider/demo-chat", "messages": [{"role": "user", "content": "vip ok"}]},
            )
            assert chat_ok.status_code == 200

            # Narrow token allowed_models -> blocked!
            p_narrow = await client.patch(f"/api/tokens/{tok_id}", json={"allowed_models": ["other-model"]})
            assert p_narrow.status_code == 200
            chat_blk = await client.post(
                "/v1/chat/completions",
                headers=h_old,
                json={"model": "my-provider/demo-chat", "messages": [{"role": "user", "content": "blocked"}]},
            )
            assert chat_blk.status_code == 403

            # Explicitly clear optional fields and revert group_id to inherit (`None`) -> falls back to `locked`
            p_clear = await client.patch(
                f"/api/tokens/{tok_id}",
                json={
                    "group_id": None,
                    "allowed_models": None,
                    "quota_limit_micro": None,
                    "rpm_limit": None,
                    "expires_at": None,
                },
            )
            assert p_clear.status_code == 200
            cleared = p_clear.json()["token"]
            assert cleared["inherits_user_group"] is True
            assert cleared["effective_group_name"] == "locked"
            assert cleared["quota_limit_micro"] is None
            assert cleared["rpm_limit"] is None
            assert cleared["expires_at"] is None
            assert cleared["allowed_models"] is None
            chat_locked = await client.post(
                "/v1/chat/completions",
                headers=h_old,
                json={"model": "my-provider/demo-chat", "messages": [{"role": "user", "content": "locked"}]},
            )
            assert chat_locked.status_code == 403

            # Re-bind `tok-vip` -> works again
            await client.patch(f"/api/tokens/{tok_id}", json={"group_id": vip_id})
            assert (await client.get("/v1/models", headers=h_old)).status_code == 200
            chat_ok2 = await client.post(
                "/v1/chat/completions",
                headers=h_old,
                json={"model": "my-provider/demo-chat", "messages": [{"role": "user", "content": "again"}]},
            )
            assert chat_ok2.status_code == 200

            # Rotate key -> old key 401, new key 200
            rot = await client.post(f"/api/tokens/{tok_id}/rotate")
            assert rot.status_code == 200
            new_key = rot.json()["key"]
            assert new_key != old_key
            assert (await client.get("/v1/models", headers=h_old)).status_code == 401
            assert (await client.get("/v1/models", headers={"Authorization": f"Bearer {new_key}"})).status_code == 200

            # Delete token
            assert (await client.delete(f"/api/tokens/{tok_id}")).status_code == 200


async def test_plugin_sidebar_navigation_and_builtin_pages(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})

            # 1. All 4 built-in plugins expose sidebar builtin pages in order
            nav0 = await client.get("/api/plugins/navigation")
            assert nav0.status_code == 200
            items0 = nav0.json()["items"]
            ids0 = [it["plugin_id"] for it in items0]
            assert {"workbuddy", "qodercn", "codearts", "traecn"}.issubset(set(ids0))

            for pid in ("workbuddy", "qodercn", "codearts", "traecn"):
                pg = await client.get(f"/api/plugins/{pid}/pages/accounts")
                assert pg.status_code == 200, pg.text
                body = pg.json()
                assert body["page"]["id"] == "accounts"
                assert len(body["page"]["columns"]) >= 3
                assert len(body["payload"]["stats"]) >= 3
                nav_item = next(it for it in items0 if it["plugin_id"] == pid)
                assert nav_item["has_icon_image"] is True
                assert nav_item["icon_url"]

            # 2. Pack & hot-upload tests/fixtures/my-provider (includes AGENT.md and docs/)
            tpl_dir = Path(__file__).resolve().parents[2] / "tests/fixtures/my-provider"
            assert (tpl_dir / "AGENT.md").is_file()
            assert (tpl_dir / "docs" / "builtin-pages.md").is_file()
            z = tmp_path / "tpl_builtin.zip"
            pack_plugin_directory(tpl_dir, z)
            up = await client.post("/api/plugins/upload", files={"file": ("tpl_builtin.zip", z.read_bytes(), "application/zip")})
            assert up.status_code == 200, up.text

            # Appears immediately in sidebar navigation
            nav1 = (await client.get("/api/plugins/navigation")).json()["items"]
            mp_nav = next(it for it in nav1 if it["plugin_id"] == "my-provider")
            assert mp_nav["path"] == "/admin/p/my-provider/accounts"
            assert mp_nav["account_count"] == 0

            # 3. Add account -> reflected in builtin page extras & nav count
            s = await client.post("/api/accounts/auth/my-provider/api_key/start", json={"alias": "BP1", "token": "t"})
            poll = await client.get(f"/api/accounts/auth/my-provider/api_key/poll/{s.json()['session_id']}")
            assert poll.status_code == 200 and poll.json()["status"] == "completed"

            pg_mp = await client.get("/api/plugins/my-provider/pages/accounts")
            assert pg_mp.status_code == 200
            mp_body = pg_mp.json()
            assert len(mp_body["accounts"]) == 1
            assert mp_body["accounts"][0]["extras"]["tier"] == "演示 Pro"
            assert mp_body["summary"]["total"] == 1

            nav2 = (await client.get("/api/plugins/navigation")).json()["items"]
            assert next(it for it in nav2 if it["plugin_id"] == "my-provider")["account_count"] == 1

            # 4. Disable hides from navigation; re-enable restores it
            await client.post("/api/plugins/my-provider/disable")
            nav3 = (await client.get("/api/plugins/navigation")).json()["items"]
            assert not any(it["plugin_id"] == "my-provider" for it in nav3)

            await client.post("/api/plugins/my-provider/enable")
            nav4 = (await client.get("/api/plugins/navigation")).json()["items"]
            assert any(it["plugin_id"] == "my-provider" for it in nav4)


async def test_plugin_accounts_stored_as_per_plugin_json_not_db(tmp_path: Path) -> None:
    import json
    import sqlite3
    import pytest
    from kanadroute_sdk import JournalCorruptError
    from kanadroute.kernel.wal_journal import FileWalJournal

    settings = _settings(tmp_path)
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        # 1. SQLite DB must NOT contain accounts, account_secrets, or checkin_journals tables
        db_file = settings.resolved_data_dir() / "kanadroute.db"
        conn = sqlite3.connect(db_file)
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        conn.close()
        assert "accounts" not in tables
        assert "account_secrets" not in tables
        assert "checkin_journals" not in tables

        # 2. kanadroute-sdk must expose ZERO database entry points
        sdk_root = Path(__file__).resolve().parents[2] / "packages" / "kanadroute-sdk" / "src"
        for py_file in sdk_root.rglob("*.py"):
            txt = py_file.read_text(encoding="utf-8").lower()
            assert "sqlalchemy" not in txt
            assert "db_session" not in txt
            assert "sqlite" not in txt

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            z = tmp_path / "tpl_json.zip"
            pack_plugin_directory(Path(__file__).resolve().parents[2] / "tests/fixtures/my-provider", z)
            await client.post("/api/plugins/upload", files={"file": ("tpl_json.zip", z.read_bytes(), "application/zip")})

            secret_tok = "super-secret-json-tok-999"
            s = await client.post("/api/accounts/auth/my-provider/api_key/start", json={"alias": "JsonAcc", "token": secret_tok})
            poll = await client.get(f"/api/accounts/auth/my-provider/api_key/poll/{s.json()['session_id']}")
            assert poll.status_code == 200 and poll.json()["status"] == "completed"
            acc_id = poll.json()["account"]["id"]

            # 3. Account persisted as individual JSON file inside plugin's accounts/ directory with encrypted secrets
            acc_json_path = settings.resolved_data_dir() / "plugins" / "my-provider" / "accounts" / f"{acc_id}.json"
            assert acc_json_path.is_file()
            raw_text = acc_json_path.read_text(encoding="utf-8")
            assert secret_tok not in raw_text
            parsed = json.loads(raw_text)
            assert parsed["id"] == acc_id
            assert parsed["plugin_id"] == "my-provider"
            assert isinstance(parsed["secrets_encrypted"], str) and parsed["secrets_encrypted"]

            # 4. FileWalJournal writes per-plugin JSON and fails closed when corrupted
            wal = FileWalJournal(settings.resolved_data_dir() / "plugins", "my-provider")
            await wal.put(acc_id, "2026-12-25", "claimed", {"reward": 50}, attempt_id="a1")
            wal_file = settings.resolved_data_dir() / "plugins" / "my-provider" / "wal" / acc_id / "2026-12-25.json"
            assert wal_file.is_file()
            got = await wal.get(acc_id, "2026-12-25")
            assert got is not None and got["state"] == "claimed" and got["payload"]["reward"] == 50
            assert len(await wal.list_recent(acc_id)) == 1

            wal_file.write_text("{corrupt-json", encoding="utf-8")
            with pytest.raises(JournalCorruptError):
                await wal.get(acc_id, "2026-12-25")
            with pytest.raises(JournalCorruptError):
                await wal.put(acc_id, "2026-12-25", "idle", {})

    # 5. Reboot fresh app against same data_dir -> account reloaded from JSON file
    app2 = create_app(settings)
    async with app2.router.lifespan_context(app2):
        async with AsyncClient(transport=ASGITransport(app=app2), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            lst = (await client.get("/api/accounts?plugin_id=my-provider")).json()["accounts"]
            assert any(a["id"] == acc_id and a["alias"] == "JsonAcc" for a in lst)

            # 6. Deleting account removes JSON file from disk
            del_r = await client.delete(f"/api/accounts/{acc_id}")
            assert del_r.status_code == 200
            assert not acc_json_path.exists()
