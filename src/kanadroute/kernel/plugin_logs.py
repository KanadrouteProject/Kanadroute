"""Per-plugin behavior log store with redaction and summary aggregation."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import case, desc, func, select

from ..db.engine import Database
from ..db.models import PluginLog
from ..security.redact import SecretRedactor

logger = logging.getLogger(__name__)


class PluginLogStore:
    """Records and queries sanitized plugin lifecycle, config, job, and action logs."""

    def __init__(self, db: Database, redactor: SecretRedactor) -> None:
        self._db = db
        self._redactor = redactor

    def _sanitize_value(self, value: Any, depth: int = 0) -> Any:
        if depth > 4:
            return "..."
        if isinstance(value, str):
            return self._redactor.redact(value)[:500]
        if isinstance(value, dict):
            return {
                str(k): self._sanitize_value(v, depth + 1)
                for k, v in list(value.items())[:40]
            }
        if isinstance(value, list):
            return [self._sanitize_value(v, depth + 1) for v in value[:30]]
        if isinstance(value, (int, float, bool)) or value is None:
            return value
        return self._redactor.redact(str(value))[:500]

    def build_record(
        self,
        plugin_id: str,
        action: str,
        message: str,
        *,
        level: str = "info",
        status: str = "ok",
        account_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> PluginLog:
        safe_msg = self._redactor.redact(str(message or ""))[:1000]
        safe_detail = self._sanitize_value(detail or {})
        if not isinstance(safe_detail, dict):
            safe_detail = {"value": safe_detail}
        return PluginLog(
            plugin_id=str(plugin_id)[:64],
            account_id=str(account_id)[:36] if account_id else None,
            action=str(action)[:64],
            level=str(level)[:16],
            status=str(status)[:16],
            message=safe_msg,
            detail_json=safe_detail,
        )

    async def record(
        self,
        plugin_id: str,
        action: str,
        message: str,
        *,
        level: str = "info",
        status: str = "ok",
        account_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        try:
            row = self.build_record(
                plugin_id,
                action,
                message,
                level=level,
                status=status,
                account_id=account_id,
                detail=detail,
            )
            async with self._db.session() as session:
                session.add(row)
                await session.commit()
        except Exception as exc:
            logger.warning("Failed to record plugin log (%s/%s): %s", plugin_id, action, exc)

    async def record_many(self, entries: list[dict[str, Any]]) -> None:
        if not entries:
            return
        try:
            rows = [
                self.build_record(
                    str(e["plugin_id"]),
                    str(e["action"]),
                    str(e["message"]),
                    level=str(e.get("level", "info")),
                    status=str(e.get("status", "ok")),
                    account_id=e.get("account_id"),
                    detail=e.get("detail"),
                )
                for e in entries
            ]
            async with self._db.session() as session:
                session.add_all(rows)
                await session.commit()
        except Exception as exc:
            logger.warning("Failed to record %d plugin logs: %s", len(entries), exc)

    async def query(
        self,
        *,
        plugin_id: str | None = None,
        action: str | None = None,
        level: str | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        page = max(1, page)
        page_size = max(1, min(page_size, 200))

        async with self._db.session() as session:
            stmt = select(PluginLog)
            count_stmt = select(func.count(PluginLog.id))
            if plugin_id:
                stmt = stmt.where(PluginLog.plugin_id == plugin_id)
                count_stmt = count_stmt.where(PluginLog.plugin_id == plugin_id)
            if action:
                stmt = stmt.where(PluginLog.action == action)
                count_stmt = count_stmt.where(PluginLog.action == action)
            if level:
                stmt = stmt.where(PluginLog.level == level)
                count_stmt = count_stmt.where(PluginLog.level == level)
            if search and search.strip():
                q = search.strip()
                stmt = stmt.where(PluginLog.message.contains(q))
                count_stmt = count_stmt.where(PluginLog.message.contains(q))

            total = (await session.execute(count_stmt)).scalar() or 0
            rows = (
                await session.execute(
                    stmt.order_by(desc(PluginLog.id))
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).scalars().all()

            summary_rows = (
                await session.execute(
                    select(
                        PluginLog.plugin_id,
                        func.count(PluginLog.id).label("total"),
                        func.sum(
                            case((PluginLog.level == "error", 1), else_=0)
                        ).label("errors"),
                        func.max(PluginLog.created_at).label("last_at"),
                    )
                    .group_by(PluginLog.plugin_id)
                    .order_by(PluginLog.plugin_id.asc())
                )
            ).all()

        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "plugins": [
                {
                    "plugin_id": r.plugin_id,
                    "total": int(r.total or 0),
                    "errors": int(r.errors or 0),
                    "last_at": r.last_at.isoformat() if r.last_at else None,
                }
                for r in summary_rows
            ],
            "items": [
                {
                    "id": r.id,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "plugin_id": r.plugin_id,
                    "account_id": r.account_id,
                    "action": r.action,
                    "level": r.level,
                    "status": r.status,
                    "message": r.message,
                    "detail": r.detail_json or {},
                }
                for r in rows
            ],
        }
