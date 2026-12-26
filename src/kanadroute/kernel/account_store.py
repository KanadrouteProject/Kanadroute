"""Per-plugin JSON file account storage (no accounts stored in the microkernel database).

Layout:
    <data_dir>/plugins/<plugin_id>/accounts/<account_id>.json

Secrets are encrypted with AES-256-GCM via `Keystore` under `secrets_encrypted`.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kanadroute_sdk import AccountContext

from ..security.keystore import Keystore

logger = logging.getLogger(__name__)

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
_SKIP_MUTATION = object()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _validate_safe_segment(value: str, kind: str) -> str:
    val = (value or "").strip()
    if not val or ".." in val or not _SAFE_ID_RE.match(val):
        raise ValueError(f"Invalid {kind} identifier: {value!r}")
    return val


def _parse_dt(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=timezone.utc)
    if isinstance(raw, str):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _fmt_dt(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    try:
        with tmp_path.open("w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


@dataclass
class StoredAccount:
    """In-memory representation of a single `<plugin_id>/accounts/<account_id>.json` record."""

    plugin_id: str
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    external_uid: str | None = None
    region: str = "default"
    alias: str = ""
    kind: str = "oauth"
    device_id: str | None = None
    email: str | None = None
    status: str = "active"
    enabled: bool = True
    manual_disabled: bool = False
    manual_until: datetime | None = None
    manual_reason: str | None = None
    reauth_required: bool = False
    auth_error_code: str | None = None
    auth_error_at: datetime | None = None
    cred_generation: int = 1
    concurrency_limit: int = 0
    checkin_enabled: bool = True
    state_json: dict[str, Any] = field(default_factory=dict)
    last_error: str | None = None
    secrets: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)

    def clone(self) -> StoredAccount:
        return StoredAccount(
            plugin_id=self.plugin_id,
            id=self.id,
            external_uid=self.external_uid,
            region=self.region,
            alias=self.alias,
            kind=self.kind,
            device_id=self.device_id,
            email=self.email,
            status=self.status,
            enabled=self.enabled,
            manual_disabled=self.manual_disabled,
            manual_until=self.manual_until,
            manual_reason=self.manual_reason,
            reauth_required=self.reauth_required,
            auth_error_code=self.auth_error_code,
            auth_error_at=self.auth_error_at,
            cred_generation=self.cred_generation,
            concurrency_limit=self.concurrency_limit,
            checkin_enabled=self.checkin_enabled,
            state_json=dict(self.state_json) if isinstance(self.state_json, dict) else {},
            last_error=self.last_error,
            secrets=dict(self.secrets) if isinstance(self.secrets, dict) else {},
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    def to_context(self) -> AccountContext:
        return AccountContext(
            id=self.id,
            plugin_id=self.plugin_id,
            external_uid=self.external_uid,
            region=self.region,
            alias=self.alias,
            kind=self.kind,
            device_id=self.device_id,
            email=self.email,
            enabled=self.enabled,
            checkin_enabled=self.checkin_enabled,
            reauth_required=self.reauth_required,
            cred_generation=self.cred_generation,
            concurrency_limit=self.concurrency_limit,
            secrets=dict(self.secrets) if isinstance(self.secrets, dict) else {},
            state=dict(self.state_json) if isinstance(self.state_json, dict) else {},
        )


class JsonAccountStore:
    """Stores every plugin account as an individual encrypted-secret JSON file per plugin."""

    SKIP = _SKIP_MUTATION

    def __init__(self, plugins_data_dir: Path, keystore: Keystore) -> None:
        self._plugins_data_dir = plugins_data_dir.resolve()
        self._plugins_data_dir.mkdir(parents=True, exist_ok=True)
        self._keystore = keystore
        self._lock = asyncio.Lock()
        self._id_to_plugin: dict[str, str] = {}
        self._account_cache: dict[Path, tuple[int, int, StoredAccount]] = {}
        self._meta_cache: dict[Path, tuple[int, int, tuple[str, bool, bool, bool]]] = {}

    def plugin_accounts_dir(self, plugin_id: str) -> Path:
        pid = _validate_safe_segment(plugin_id, "plugin_id")
        target = (self._plugins_data_dir / pid / "accounts").resolve()
        if not str(target).startswith(str(self._plugins_data_dir)):
            raise ValueError(f"Unsafe plugin accounts path for {plugin_id!r}")
        return target

    def account_file_path(self, plugin_id: str, account_id: str) -> Path:
        aid = _validate_safe_segment(account_id, "account_id")
        base = self.plugin_accounts_dir(plugin_id)
        target = (base / f"{aid}.json").resolve()
        if not str(target).startswith(str(base)):
            raise ValueError(f"Unsafe account file path for {plugin_id!r}/{account_id!r}")
        return target

    def _serialize(self, rec: StoredAccount) -> dict[str, Any]:
        ciphertext = self._keystore.encrypt_json(rec.secrets or {})
        return {
            "schema_version": 1,
            "id": rec.id,
            "plugin_id": rec.plugin_id,
            "external_uid": rec.external_uid,
            "region": rec.region or "default",
            "alias": rec.alias or "",
            "kind": rec.kind or "oauth",
            "device_id": rec.device_id,
            "email": rec.email,
            "status": rec.status or "active",
            "enabled": bool(rec.enabled),
            "manual_disabled": bool(rec.manual_disabled),
            "manual_until": _fmt_dt(rec.manual_until),
            "manual_reason": rec.manual_reason,
            "reauth_required": bool(rec.reauth_required),
            "auth_error_code": rec.auth_error_code,
            "auth_error_at": _fmt_dt(rec.auth_error_at),
            "cred_generation": int(rec.cred_generation),
            "concurrency_limit": int(rec.concurrency_limit),
            "checkin_enabled": bool(rec.checkin_enabled),
            "state": dict(rec.state_json) if isinstance(rec.state_json, dict) else {},
            "last_error": rec.last_error,
            "secrets_encrypted": base64.b64encode(ciphertext).decode("ascii"),
            "created_at": _fmt_dt(rec.created_at),
            "updated_at": _fmt_dt(rec.updated_at),
        }

    def _deserialize(self, path: Path, fallback_plugin_id: str) -> StoredAccount | None:
        resolved = path.resolve()
        try:
            st = resolved.stat()
        except OSError:
            self._account_cache.pop(resolved, None)
            self._meta_cache.pop(resolved, None)
            return None
        mtime_ns, size = st.st_mtime_ns, st.st_size
        cached = self._account_cache.get(resolved)
        if cached is not None and cached[0] == mtime_ns and cached[1] == size:
            rec = cached[2]
            self._id_to_plugin[rec.id] = rec.plugin_id
            return rec.clone()

        try:
            raw = json.loads(resolved.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed to parse account JSON %s: %s", resolved, exc)
            self._account_cache.pop(resolved, None)
            self._meta_cache.pop(resolved, None)
            return None
        if not isinstance(raw, dict):
            logger.warning("Ignoring non-object account JSON %s", resolved)
            self._account_cache.pop(resolved, None)
            self._meta_cache.pop(resolved, None)
            return None

        secrets: dict[str, Any] = {}
        enc_b64 = raw.get("secrets_encrypted")
        if isinstance(enc_b64, str) and enc_b64:
            try:
                secrets = self._keystore.decrypt_json(base64.b64decode(enc_b64))
            except Exception as exc:
                logger.warning("Failed to decrypt secrets in %s: %s", resolved, exc)
                secrets = {}
        elif isinstance(raw.get("secrets"), dict):
            secrets = dict(raw["secrets"])

        state = raw.get("state")
        if not isinstance(state, dict):
            state = raw.get("state_json") if isinstance(raw.get("state_json"), dict) else {}

        acc_id = str(raw.get("id") or resolved.stem)
        pid = str(raw.get("plugin_id") or fallback_plugin_id)
        rec = StoredAccount(
            id=acc_id,
            plugin_id=pid,
            external_uid=str(raw["external_uid"]) if raw.get("external_uid") is not None else None,
            region=str(raw.get("region") or "default"),
            alias=str(raw.get("alias") or ""),
            kind=str(raw.get("kind") or "oauth"),
            device_id=str(raw["device_id"]) if raw.get("device_id") is not None else None,
            email=str(raw["email"]) if raw.get("email") is not None else None,
            status=str(raw.get("status") or "active"),
            enabled=bool(raw.get("enabled", True)),
            manual_disabled=bool(raw.get("manual_disabled", False)),
            manual_until=_parse_dt(raw.get("manual_until")),
            manual_reason=str(raw["manual_reason"]) if raw.get("manual_reason") is not None else None,
            reauth_required=bool(raw.get("reauth_required", False)),
            auth_error_code=str(raw["auth_error_code"]) if raw.get("auth_error_code") is not None else None,
            auth_error_at=_parse_dt(raw.get("auth_error_at")),
            cred_generation=int(raw.get("cred_generation") or 1),
            concurrency_limit=int(raw.get("concurrency_limit") or 0),
            checkin_enabled=bool(raw.get("checkin_enabled", True)),
            state_json=dict(state),
            last_error=str(raw["last_error"]) if raw.get("last_error") is not None else None,
            secrets=secrets,
            created_at=_parse_dt(raw.get("created_at")) or utcnow(),
            updated_at=_parse_dt(raw.get("updated_at")) or utcnow(),
        )
        self._id_to_plugin[rec.id] = rec.plugin_id
        self._account_cache[resolved] = (mtime_ns, size, rec)
        self._meta_cache[resolved] = (
            mtime_ns,
            size,
            (rec.plugin_id, rec.enabled, rec.manual_disabled, rec.reauth_required),
        )
        return rec.clone()

    def _deserialize_meta(
        self, path: Path, fallback_plugin_id: str
    ) -> tuple[str, bool, bool, bool] | None:
        resolved = path.resolve()
        try:
            st = resolved.stat()
        except OSError:
            self._account_cache.pop(resolved, None)
            self._meta_cache.pop(resolved, None)
            return None
        mtime_ns, size = st.st_mtime_ns, st.st_size
        cached_meta = self._meta_cache.get(resolved)
        if cached_meta is not None and cached_meta[0] == mtime_ns and cached_meta[1] == size:
            return cached_meta[2]
        cached_acc = self._account_cache.get(resolved)
        if cached_acc is not None and cached_acc[0] == mtime_ns and cached_acc[1] == size:
            rec = cached_acc[2]
            meta = (rec.plugin_id, rec.enabled, rec.manual_disabled, rec.reauth_required)
            self._meta_cache[resolved] = (mtime_ns, size, meta)
            return meta
        try:
            raw = json.loads(resolved.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed to parse account JSON metadata %s: %s", resolved, exc)
            self._account_cache.pop(resolved, None)
            self._meta_cache.pop(resolved, None)
            return None
        if not isinstance(raw, dict):
            self._account_cache.pop(resolved, None)
            self._meta_cache.pop(resolved, None)
            return None
        pid = str(raw.get("plugin_id") or fallback_plugin_id)
        meta = (
            pid,
            bool(raw.get("enabled", True)),
            bool(raw.get("manual_disabled", False)),
            bool(raw.get("reauth_required", False)),
        )
        self._meta_cache[resolved] = (mtime_ns, size, meta)
        return meta

    def _find_path_sync(self, account_id: str, plugin_id: str | None = None) -> tuple[Path, str] | None:
        try:
            aid = _validate_safe_segment(account_id, "account_id")
        except ValueError:
            return None
        if plugin_id is not None:
            path = self.account_file_path(plugin_id, aid)
            return (path, plugin_id) if path.is_file() else None
        cached_pid = self._id_to_plugin.get(aid)
        if cached_pid:
            path = self.account_file_path(cached_pid, aid)
            if path.is_file():
                return (path, cached_pid)
        if not self._plugins_data_dir.is_dir():
            return None
        for child in sorted(self._plugins_data_dir.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            candidate = child / "accounts" / f"{aid}.json"
            if candidate.is_file():
                self._id_to_plugin[aid] = child.name
                return (candidate.resolve(), child.name)
        return None

    def _load_sync(self, account_id: str, plugin_id: str | None = None) -> StoredAccount | None:
        found = self._find_path_sync(account_id, plugin_id)
        if found is None:
            return None
        path, pid = found
        return self._deserialize(path, pid)

    def _list_sync(
        self,
        *,
        plugin_id: str | None = None,
        region: str | None = None,
        enabled_only: bool = False,
    ) -> list[StoredAccount]:
        results: list[StoredAccount] = []
        if plugin_id is not None:
            plugin_dirs = [self.plugin_accounts_dir(plugin_id)]
            pid_hints = [plugin_id]
        else:
            plugin_dirs = []
            pid_hints = []
            if self._plugins_data_dir.is_dir():
                for child in sorted(self._plugins_data_dir.iterdir()):
                    if not child.is_dir() or child.name.startswith("."):
                        continue
                    acc_dir = child / "accounts"
                    if acc_dir.is_dir():
                        plugin_dirs.append(acc_dir)
                        pid_hints.append(child.name)

        for acc_dir, pid_hint in zip(plugin_dirs, pid_hints, strict=True):
            if not acc_dir.is_dir():
                continue
            for file_path in sorted(acc_dir.glob("*.json")):
                if not file_path.is_file():
                    continue
                rec = self._deserialize(file_path, pid_hint)
                if rec is None:
                    continue
                if region and rec.region != region:
                    continue
                if enabled_only and not rec.enabled:
                    continue
                results.append(rec)
        results.sort(key=lambda r: (r.plugin_id, r.created_at))
        return results

    def _save_sync(self, record: StoredAccount) -> StoredAccount:
        record.plugin_id = _validate_safe_segment(record.plugin_id, "plugin_id")
        record.id = _validate_safe_segment(record.id, "account_id")
        record.updated_at = utcnow()
        path = self.account_file_path(record.plugin_id, record.id).resolve()
        _atomic_write_json(path, self._serialize(record))
        self._id_to_plugin[record.id] = record.plugin_id
        try:
            st = path.stat()
            self._account_cache[path] = (st.st_mtime_ns, st.st_size, record.clone())
            self._meta_cache[path] = (
                st.st_mtime_ns,
                st.st_size,
                (record.plugin_id, bool(record.enabled), bool(record.manual_disabled), bool(record.reauth_required)),
            )
        except OSError:
            self._account_cache.pop(path, None)
            self._meta_cache.pop(path, None)
        return record

    async def get(self, account_id: str, *, plugin_id: str | None = None) -> StoredAccount | None:
        return self._load_sync(account_id, plugin_id)

    async def find_by_external_uid(
        self, plugin_id: str | None, external_uid: str
    ) -> StoredAccount | None:
        if not external_uid:
            return None
        for acc in self._list_sync(plugin_id=plugin_id):
            if acc.external_uid == external_uid:
                return acc
        return None

    async def find_by_device_id(self, plugin_id: str, device_id: str) -> StoredAccount | None:
        if not device_id:
            return None
        for acc in self._list_sync(plugin_id=plugin_id):
            if acc.device_id == device_id:
                return acc
        return None

    async def list_accounts(
        self,
        *,
        plugin_id: str | None = None,
        region: str | None = None,
        enabled_only: bool = False,
    ) -> list[StoredAccount]:
        return self._list_sync(plugin_id=plugin_id, region=region, enabled_only=enabled_only)

    async def save(self, record: StoredAccount) -> StoredAccount:
        async with self._lock:
            return self._save_sync(record)

    async def mutate(
        self,
        account_id: str,
        fn: Callable[[StoredAccount], Any],
        *,
        plugin_id: str | None = None,
    ) -> tuple[StoredAccount | None, Any]:
        async with self._lock:
            rec = self._load_sync(account_id, plugin_id)
            if rec is None:
                return None, None
            result = fn(rec)
            if result is self.SKIP:
                return rec, result
            self._save_sync(rec)
            return rec, result

    async def delete(self, account_id: str, *, plugin_id: str | None = None) -> StoredAccount | None:
        async with self._lock:
            found = self._find_path_sync(account_id, plugin_id)
            if found is None:
                return None
            path, pid = found
            rec = self._deserialize(path, pid)
            path.unlink(missing_ok=True)
            resolved = path.resolve()
            self._account_cache.pop(resolved, None)
            self._meta_cache.pop(resolved, None)
            self._id_to_plugin.pop(account_id, None)
            # Clean up this account's WAL directory under the owning plugin
            wal_dir = (self._plugins_data_dir / pid / "wal" / account_id).resolve()
            if str(wal_dir).startswith(str(self._plugins_data_dir)) and wal_dir.is_dir():
                shutil.rmtree(wal_dir, ignore_errors=True)
            return rec

    async def delete_plugin_accounts(self, plugin_id: str) -> int:
        async with self._lock:
            pid = _validate_safe_segment(plugin_id, "plugin_id")
            acc_dir = self.plugin_accounts_dir(pid)
            removed = 0
            if acc_dir.is_dir():
                for f in acc_dir.glob("*.json"):
                    resolved = f.resolve()
                    self._account_cache.pop(resolved, None)
                    self._meta_cache.pop(resolved, None)
                    self._id_to_plugin.pop(f.stem, None)
                    removed += 1
                shutil.rmtree(acc_dir, ignore_errors=True)
            wal_dir = (self._plugins_data_dir / pid / "wal").resolve()
            if str(wal_dir).startswith(str(self._plugins_data_dir)) and wal_dir.is_dir():
                shutil.rmtree(wal_dir, ignore_errors=True)
            return removed

    async def counts_by_plugin(self) -> dict[str, dict[str, int]]:
        summary: dict[str, dict[str, int]] = {}
        if not self._plugins_data_dir.is_dir():
            return summary
        for child in sorted(self._plugins_data_dir.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            acc_dir = child / "accounts"
            if not acc_dir.is_dir():
                continue
            for file_path in acc_dir.glob("*.json"):
                if not file_path.is_file():
                    continue
                meta = self._deserialize_meta(file_path, child.name)
                if meta is None:
                    continue
                pid, enabled, manual_disabled, reauth_required = meta
                bucket = summary.setdefault(
                    pid, {"total": 0, "healthy": 0, "reauth_required": 0}
                )
                bucket["total"] += 1
                if reauth_required:
                    bucket["reauth_required"] += 1
                elif enabled and not manual_disabled:
                    bucket["healthy"] += 1
        return summary
