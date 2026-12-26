"""Instance API keys, hashed storage, remote registry, and account/group proxy."""

from __future__ import annotations

import asyncio
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import uvicorn
from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.db.models import InstanceApiKey, RemoteInstance
from kanadroute.security.instance_keys import generate_instance_api_key, normalize_remote_base_url
from kanadroute.security.session import hash_api_key
from sqlalchemy import select


def _make_settings(tmp_path: Path, name: str) -> Settings:
    return Settings(
        data_dir=tmp_path / name,
        builtin_plugins_dir=Path(__file__).resolve().parents[2] / "plugins",
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


async def _login(client: AsyncClient) -> None:
    resp = await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
    assert resp.status_code == 200, resp.text


def test_instance_key_hash_is_sha256_and_url_validation() -> None:
    raw, prefix, digest = generate_instance_api_key()
    assert raw.startswith("kr-inst-")
    assert prefix.startswith("kr-inst-")
    assert digest == hash_api_key(raw)
    assert raw not in digest
    assert normalize_remote_base_url("https://peer.example:8443/") == "https://peer.example:8443"
    with pytest.raises(ValueError):
        normalize_remote_base_url("ftp://peer.example")
    with pytest.raises(ValueError):
        normalize_remote_base_url("https://user:pass@peer.example")


async def test_instance_key_create_list_revoke_and_auth(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path, "local"))
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await _login(client)
            created = await client.post("/api/instance/keys", json={"name": "peer-admin"})
            assert created.status_code == 200, created.text
            secret = created.json()["secret"]
            assert secret.startswith("kr-inst-")
            key_id = created.json()["key"]["id"]

            listed = await client.get("/api/instance/keys")
            assert listed.status_code == 200
            payload = listed.json()["keys"][0]
            assert payload["name"] == "peer-admin"
            assert "secret" not in payload
            assert secret not in listed.text

            kernel = app.state.kernel
            async with kernel.db.session() as session:
                row = (await session.execute(select(InstanceApiKey))).scalar_one()
                assert row.key_hash == hash_api_key(secret)
                assert secret not in row.key_hash
                assert not hasattr(row, "key_encrypted")

            info = await client.get("/api/instance/info", headers={"Authorization": f"Bearer {secret}"})
            assert info.status_code == 200
            assert info.json()["service"] == "kanadroute"

            groups = await client.get("/api/admin/groups", headers={"Authorization": f"Bearer {secret}"})
            assert groups.status_code == 200
            assert any(g["name"] == "default" for g in groups.json()["groups"])

            denied = await client.get("/api/system/settings", headers={"Authorization": f"Bearer {secret}"})
            assert denied.status_code == 403

            bad = await client.get("/api/admin/groups", headers={"Authorization": "Bearer kr-inst-not-a-real-key"})
            assert bad.status_code == 401

            revoked = await client.post(f"/api/instance/keys/{key_id}/revoke")
            assert revoked.status_code == 200
            after = await client.get("/api/admin/groups", headers={"Authorization": f"Bearer {secret}"})
            assert after.status_code == 401


async def test_expired_instance_key_rejected(tmp_path: Path) -> None:
    app = create_app(_make_settings(tmp_path, "expire"))
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await _login(client)
            expires = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
            created = await client.post("/api/instance/keys", json={"name": "expired", "expires_at": expires})
            assert created.status_code == 200
            secret = created.json()["secret"]
            resp = await client.get("/api/instance/info", headers={"Authorization": f"Bearer {secret}"})
            assert resp.status_code == 401


async def test_remote_url_rejected_and_proxy_account_groups(tmp_path: Path) -> None:
    remote_app = create_app(_make_settings(tmp_path, "remote"))
    local_app = create_app(_make_settings(tmp_path, "local"))
    port = _free_port()
    config = uvicorn.Config(remote_app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    server = uvicorn.Server(config)
    serve_task = asyncio.create_task(server.serve())
    try:
        for _ in range(400):
            if server.started:
                break
            await asyncio.sleep(0.05)
        assert server.started

        async with AsyncClient(base_url=f"http://127.0.0.1:{port}") as remote_client:
            await _login(remote_client)
            created = await remote_client.post("/api/instance/keys", json={"name": "from-local"})
            assert created.status_code == 200, created.text
            secret = created.json()["secret"]
            remote_group = await remote_client.post(
                "/api/admin/groups",
                json={"name": "remote-only", "description": "peer group", "multiplier": 1.2},
            )
            assert remote_group.status_code == 200, remote_group.text

        async with local_app.router.lifespan_context(local_app):
            transport = ASGITransport(app=local_app)
            async with AsyncClient(transport=transport, base_url="http://test") as local_client:
                await _login(local_client)
                bad = await local_client.post(
                    "/api/instance/remotes",
                    json={"name": "bad", "base_url": "ftp://127.0.0.1", "api_key": secret},
                )
                assert bad.status_code == 400

                added = await local_client.post(
                    "/api/instance/remotes",
                    json={
                        "name": "Peer Node",
                        "base_url": f"http://127.0.0.1:{port}",
                        "api_key": secret,
                    },
                )
                assert added.status_code == 200, added.text
                remote_dto = added.json()["remote"]
                remote_id = remote_dto["id"]
                assert remote_dto["status"] == "online"
                assert "api_key" not in remote_dto
                assert secret not in added.text

                kernel = local_app.state.kernel
                async with kernel.db.session() as session:
                    row = await session.get(RemoteInstance, remote_id)
                    assert row is not None
                    assert secret.encode("utf-8") not in row.api_key_encrypted
                    assert kernel.keystore.decrypt_text(row.api_key_encrypted) == secret

                proxied = await local_client.get(
                    "/api/admin/groups",
                    headers={"X-Kanadroute-Instance": remote_id},
                )
                assert proxied.status_code == 200, proxied.text
                names = {g["name"] for g in proxied.json()["groups"]}
                assert "remote-only" in names

                created_remote = await local_client.post(
                    "/api/admin/groups",
                    headers={"X-Kanadroute-Instance": remote_id},
                    json={"name": "via-proxy", "description": "created through proxy", "multiplier": 1.0},
                )
                assert created_remote.status_code == 200, created_remote.text

                local_groups = await local_client.get("/api/admin/groups")
                local_names = {g["name"] for g in local_groups.json()["groups"]}
                assert "via-proxy" not in local_names
                assert "remote-only" not in local_names

                accounts = await local_client.get(
                    "/api/accounts",
                    headers={"X-Kanadroute-Instance": remote_id},
                )
                assert accounts.status_code == 200
                assert "accounts" in accounts.json()

                unreachable = await local_client.post(
                    "/api/instance/remotes",
                    json={
                        "name": "Down Node",
                        "base_url": "http://127.0.0.1:1",
                        "api_key": secret,
                    },
                )
                assert unreachable.status_code == 200
                assert unreachable.json()["remote"]["status"] in {"offline", "auth_failed"}
    finally:
        server.should_exit = True
        await serve_task
