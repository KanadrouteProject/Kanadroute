"""Fail-closed write-ahead journal scoped to a plugin."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from kanadroute_sdk import JournalCorruptError
from sqlalchemy import delete, select

from ..db.engine import Database
from ..db.models import CheckinJournal


class DbWalJournal:
    """Crash-safe fail-closed WAL backed by the `checkin_journals` table."""

    def __init__(self, db: Database, plugin_id: str) -> None:
        self._db = db
        self._plugin_id = plugin_id

    async def get(self, account_id: str, biz_date: str) -> dict[str, Any] | None:
        try:
            async with self._db.session() as session:
                row = (
                    await session.execute(
                        select(CheckinJournal).where(
                            CheckinJournal.account_id == account_id,
                            CheckinJournal.plugin_id == self._plugin_id,
                            CheckinJournal.biz_date == biz_date,
                        )
                    )
                ).scalar_one_or_none()
                if row is None:
                    return None
                if row.corrupt:
                    raise JournalCorruptError(
                        f"Checkin journal marked corrupt for {account_id}/{biz_date}"
                    )
                if not isinstance(row.payload_json, dict):
                    row.corrupt = True
                    await session.commit()
                    raise JournalCorruptError(
                        f"Corrupt payload in checkin journal for {account_id}/{biz_date}"
                    )
                return {
                    "account_id": row.account_id,
                    "biz_date": row.biz_date,
                    "state": row.state,
                    "attempt_id": row.attempt_id,
                    "payload": dict(row.payload_json),
                    "corrupt": row.corrupt,
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                }
        except JournalCorruptError:
            raise
        except Exception as exc:
            raise JournalCorruptError(f"WAL read failed: {exc}") from exc

    async def list_recent(self, account_id: str, limit: int = 60) -> list[dict[str, Any]]:
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(CheckinJournal)
                    .where(
                        CheckinJournal.account_id == account_id,
                        CheckinJournal.plugin_id == self._plugin_id,
                    )
                    .order_by(CheckinJournal.biz_date.desc())
                    .limit(limit)
                )
            ).scalars().all()
            return [
                {
                    "account_id": row.account_id,
                    "biz_date": row.biz_date,
                    "state": row.state,
                    "attempt_id": row.attempt_id,
                    "payload": dict(row.payload_json) if isinstance(row.payload_json, dict) else {},
                    "corrupt": row.corrupt,
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                }
                for row in rows
            ]

    async def put(
        self,
        account_id: str,
        biz_date: str,
        state: str,
        payload: dict[str, Any],
        *,
        attempt_id: str | None = None,
    ) -> dict[str, Any]:
        async with self._db.session() as session:
            row = (
                await session.execute(
                    select(CheckinJournal).where(
                        CheckinJournal.account_id == account_id,
                        CheckinJournal.biz_date == biz_date,
                    )
                )
            ).scalar_one_or_none()
            if row is not None and row.corrupt:
                raise JournalCorruptError(
                    f"Refusing to overwrite corrupt WAL journal {account_id}/{biz_date}"
                )
            now = datetime.now(timezone.utc)
            if row is None:
                row = CheckinJournal(
                    account_id=account_id,
                    plugin_id=self._plugin_id,
                    biz_date=biz_date,
                    state=state,
                    attempt_id=attempt_id,
                    payload_json=dict(payload),
                    corrupt=False,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.state = state
                row.payload_json = dict(payload)
                if attempt_id is not None:
                    row.attempt_id = attempt_id
                row.updated_at = now
            await session.commit()
            return {
                "account_id": row.account_id,
                "biz_date": row.biz_date,
                "state": row.state,
                "attempt_id": row.attempt_id,
                "payload": dict(row.payload_json),
                "corrupt": False,
                "updated_at": now.isoformat(),
            }

    async def delete(self, account_id: str, biz_date: str) -> bool:
        async with self._db.session() as session:
            res = await session.execute(
                delete(CheckinJournal).where(
                    CheckinJournal.account_id == account_id,
                    CheckinJournal.plugin_id == self._plugin_id,
                    CheckinJournal.biz_date == biz_date,
                )
            )
            await session.commit()
            return (res.rowcount or 0) > 0
