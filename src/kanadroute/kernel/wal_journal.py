"""Fail-closed file-based write-ahead journal scoped to a plugin's data directory.

Layout:
    <data_dir>/plugins/<plugin_id>/wal/<account_id>/<biz_date>.json
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kanadroute_sdk import JournalCorruptError

_SAFE_SEG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")


def _safe_seg(value: str, label: str) -> str:
    val = (value or "").strip()
    if not val or ".." in val or not _SAFE_SEG_RE.match(val):
        raise ValueError(f"Invalid WAL {label}: {value!r}")
    return val


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    text = json.dumps(data, ensure_ascii=False, indent=2)
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


class FileWalJournal:
    """Crash-safe fail-closed WAL stored strictly inside each plugin's `wal/` directory."""

    def __init__(self, plugins_data_dir: Path, plugin_id: str) -> None:
        self._plugin_id = _safe_seg(plugin_id, "plugin_id")
        self._root = (plugins_data_dir.resolve() / self._plugin_id / "wal").resolve()
        self._lock = asyncio.Lock()

    def _entry_path(self, account_id: str, biz_date: str) -> Path:
        aid = _safe_seg(account_id, "account_id")
        bd = _safe_seg(biz_date, "biz_date")
        target = (self._root / aid / f"{bd}.json").resolve()
        if not str(target).startswith(str(self._root)):
            raise ValueError(f"Unsafe WAL path for {account_id!r}/{biz_date!r}")
        return target

    def _read_entry(self, path: Path, account_id: str, biz_date: str) -> dict[str, Any]:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise JournalCorruptError(
                f"Corrupt WAL JSON for {account_id}/{biz_date}: {exc}"
            ) from exc
        if not isinstance(raw, dict):
            raise JournalCorruptError(
                f"WAL entry is not an object for {account_id}/{biz_date}"
            )
        if raw.get("corrupt"):
            raise JournalCorruptError(
                f"Checkin journal marked corrupt for {account_id}/{biz_date}"
            )
        payload = raw.get("payload")
        if not isinstance(payload, dict):
            raise JournalCorruptError(
                f"Corrupt payload in checkin journal for {account_id}/{biz_date}"
            )
        return {
            "account_id": str(raw.get("account_id") or account_id),
            "biz_date": str(raw.get("biz_date") or biz_date),
            "state": str(raw.get("state") or "idle"),
            "attempt_id": raw.get("attempt_id"),
            "payload": dict(payload),
            "corrupt": False,
            "updated_at": raw.get("updated_at"),
        }

    async def get(self, account_id: str, biz_date: str) -> dict[str, Any] | None:
        path = self._entry_path(account_id, biz_date)
        if not path.is_file():
            return None
        return self._read_entry(path, account_id, biz_date)

    async def list_recent(self, account_id: str, limit: int = 60) -> list[dict[str, Any]]:
        aid = _safe_seg(account_id, "account_id")
        acc_dir = (self._root / aid).resolve()
        if not str(acc_dir).startswith(str(self._root)) or not acc_dir.is_dir():
            return []
        files = sorted(acc_dir.glob("*.json"), key=lambda p: p.stem, reverse=True)[: max(1, limit)]
        items: list[dict[str, Any]] = []
        for f in files:
            try:
                items.append(self._read_entry(f, aid, f.stem))
            except JournalCorruptError:
                items.append(
                    {
                        "account_id": aid,
                        "biz_date": f.stem,
                        "state": "corrupt",
                        "attempt_id": None,
                        "payload": {},
                        "corrupt": True,
                        "updated_at": None,
                    }
                )
        return items

    async def put(
        self,
        account_id: str,
        biz_date: str,
        state: str,
        payload: dict[str, Any],
        *,
        attempt_id: str | None = None,
    ) -> dict[str, Any]:
        async with self._lock:
            path = self._entry_path(account_id, biz_date)
            prev_attempt: str | None = None
            if path.is_file():
                # Fail closed: never silently overwrite a corrupt WAL file
                existing = self._read_entry(path, account_id, biz_date)
                prev_attempt = existing.get("attempt_id")
            now_iso = datetime.now(timezone.utc).isoformat()
            doc = {
                "schema_version": 1,
                "account_id": account_id,
                "plugin_id": self._plugin_id,
                "biz_date": biz_date,
                "state": state,
                "attempt_id": attempt_id if attempt_id is not None else prev_attempt,
                "payload": dict(payload),
                "corrupt": False,
                "updated_at": now_iso,
            }
            _atomic_write_json(path, doc)
            return {
                "account_id": doc["account_id"],
                "biz_date": doc["biz_date"],
                "state": doc["state"],
                "attempt_id": doc["attempt_id"],
                "payload": dict(doc["payload"]),
                "corrupt": False,
                "updated_at": now_iso,
            }

    async def delete(self, account_id: str, biz_date: str) -> bool:
        async with self._lock:
            path = self._entry_path(account_id, biz_date)
            if not path.is_file():
                return False
            path.unlink(missing_ok=True)
            return True
