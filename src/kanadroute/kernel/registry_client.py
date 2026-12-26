"""Remote JSON Plugin Registry client (browse, sync, SHA-256 verify & 1-click install)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

import httpx
from packaging.version import Version
from sqlalchemy import select

from ..db.engine import Database
from ..db.models import PluginRecord, PluginRegistrySource
from .http_factory import get_shared_ssl_context
from .plugin_installer import PluginInstallError
from .plugin_manager import PluginManager


class PluginRegistryClient:
    """Fetches remote JSON plugin indexes and installs verified `.zip` packages."""

    def __init__(self, db: Database, plugin_manager: PluginManager) -> None:
        self._db = db
        self._pm = plugin_manager

    async def sync_source(self, source_id: str) -> dict[str, Any]:
        async with self._db.session() as session:
            src = await session.get(PluginRegistrySource, source_id)
            if src is None:
                raise PluginInstallError("Registry source not found")
            url = src.index_url

        async with httpx.AsyncClient(
            verify=get_shared_ssl_context(http2=False),
            timeout=15.0,
            follow_redirects=True,
        ) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                err = f"Failed to fetch registry index: HTTP {resp.status_code}"
                async with self._db.session() as session:
                    s = await session.get(PluginRegistrySource, source_id)
                    if s:
                        s.last_error = err
                        await session.commit()
                raise PluginInstallError(err)
            data = resp.json()

        if not isinstance(data, dict) or not isinstance(data.get("plugins"), list):
            raise PluginInstallError("Invalid registry index JSON: expected object with 'plugins' array")

        now = datetime.now(timezone.utc)
        async with self._db.session() as session:
            s = await session.get(PluginRegistrySource, source_id)
            if s:
                s.cached_index_json = data
                s.last_synced_at = now
                s.last_error = None
                await session.commit()
        return data

    async def list_annotated_plugins(self) -> list[dict[str, Any]]:
        async with self._db.session() as session:
            sources = (
                await session.execute(select(PluginRegistrySource))
            ).scalars().all()
            installed = {
                r.id: r for r in (await session.execute(select(PluginRecord))).scalars().all()
            }

        results: list[dict[str, Any]] = []
        for src in sources:
            if not src.enabled or not isinstance(src.cached_index_json, dict):
                continue
            for item in src.cached_index_json.get("plugins", []):
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                pid = str(item["id"])
                remote_ver = str(item.get("version", "0.0.0"))
                cur = installed.get(pid)
                state = "available"
                if cur is not None:
                    try:
                        state = (
                            "update_available"
                            if Version(remote_ver) > Version(cur.version)
                            else "installed"
                        )
                    except Exception:
                        state = "installed" if cur.version == remote_ver else "update_available"
                results.append(
                    {
                        **item,
                        "source_id": src.id,
                        "source_name": src.name,
                        "installed_version": cur.version if cur else None,
                        "install_state": state,
                    }
                )
        return results

    async def install_from_source(
        self, source_id: str, plugin_id: str, *, allow_uv_install: bool = True
    ) -> dict[str, Any]:
        async with self._db.session() as session:
            src = await session.get(PluginRegistrySource, source_id)
            if src is None:
                raise PluginInstallError("Registry source not found")
            index = src.cached_index_json
        if not isinstance(index, dict) or not isinstance(index.get("plugins"), list):
            index = await self.sync_source(source_id)

        entry = next(
            (p for p in index.get("plugins", []) if isinstance(p, dict) and p.get("id") == plugin_id),
            None,
        )
        if entry is None:
            raise PluginInstallError(f"Plugin '{plugin_id}' not found in registry")
        dl_url = str(entry.get("download_url") or "")
        if not dl_url.startswith(("https://", "http://")):
            raise PluginInstallError("Invalid plugin download_url")
        expected_sha = str(entry.get("sha256") or "").strip().lower()

        async with httpx.AsyncClient(
            verify=get_shared_ssl_context(http2=False),
            timeout=60.0,
            follow_redirects=True,
        ) as client:
            resp = await client.get(dl_url)
            if resp.status_code != 200:
                raise PluginInstallError(f"Failed to download plugin archive: HTTP {resp.status_code}")
            archive = resp.content

        actual_sha = hashlib.sha256(archive).hexdigest()
        if expected_sha and actual_sha != expected_sha:
            raise PluginInstallError(
                f"SHA-256 mismatch for '{plugin_id}': expected {expected_sha}, got {actual_sha}"
            )
        return await self._pm.install_uploaded_zip(archive, allow_uv_install=allow_uv_install)
