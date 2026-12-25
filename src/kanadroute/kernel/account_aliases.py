"""Kernel-owned account alias persistence independent of plugin account files."""

from __future__ import annotations

from sqlalchemy import select

from ..db.engine import Database
from ..db.models import AccountAlias, utcnow
from .account_store import StoredAccount


class AccountAliasStore:
    """Aliases live in the microkernel database, not in plugin-controlled files."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def get_alias(
        self,
        *,
        plugin_id: str,
        account_id: str,
        external_uid: str | None = None,
    ) -> str | None:
        async with self._db.session() as session:
            row = (
                await session.execute(
                    select(AccountAlias).where(
                        AccountAlias.plugin_id == plugin_id,
                        AccountAlias.account_id == account_id,
                    )
                )
            ).scalar_one_or_none()
            if row is not None and row.alias:
                return row.alias
            if external_uid:
                row = (
                    await session.execute(
                        select(AccountAlias).where(
                            AccountAlias.plugin_id == plugin_id,
                            AccountAlias.external_uid == external_uid,
                        )
                    )
                ).scalars().first()
                if row is not None and row.alias:
                    return row.alias
        return None

    async def set_alias(
        self,
        *,
        plugin_id: str,
        account_id: str,
        alias: str,
        external_uid: str | None = None,
    ) -> str:
        cleaned = (alias or "").strip()
        async with self._db.session() as session:
            row = (
                await session.execute(
                    select(AccountAlias).where(
                        AccountAlias.plugin_id == plugin_id,
                        AccountAlias.account_id == account_id,
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                row = AccountAlias(
                    plugin_id=plugin_id,
                    account_id=account_id,
                    external_uid=external_uid,
                    alias=cleaned,
                )
                session.add(row)
            else:
                row.alias = cleaned
                if external_uid:
                    row.external_uid = external_uid
                row.updated_at = utcnow()
            await session.commit()
        return cleaned

    async def overlay_account(self, acc: StoredAccount) -> StoredAccount:
        stored = await self.get_alias(
            plugin_id=acc.plugin_id,
            account_id=acc.id,
            external_uid=acc.external_uid,
        )
        if stored:
            acc.alias = stored
        elif acc.alias:
            await self.set_alias(
                plugin_id=acc.plugin_id,
                account_id=acc.id,
                alias=acc.alias,
                external_uid=acc.external_uid,
            )
        return acc

    async def overlay_accounts(self, accounts: list[StoredAccount]) -> list[StoredAccount]:
        if not accounts:
            return accounts
        plugin_ids = {a.plugin_id for a in accounts}
        account_ids = {a.id for a in accounts}
        uids = {a.external_uid for a in accounts if a.external_uid}
        async with self._db.session() as session:
            rows = (
                await session.execute(select(AccountAlias).where(AccountAlias.plugin_id.in_(plugin_ids)))
            ).scalars().all()
        by_account = {(r.plugin_id, r.account_id): r.alias for r in rows if r.alias}
        by_uid = {(r.plugin_id, r.external_uid): r.alias for r in rows if r.alias and r.external_uid}
        missing: list[StoredAccount] = []
        for acc in accounts:
            alias = by_account.get((acc.plugin_id, acc.id)) or (
                by_uid.get((acc.plugin_id, acc.external_uid)) if acc.external_uid else None
            )
            if alias:
                acc.alias = alias
            elif acc.alias:
                missing.append(acc)
        for acc in missing:
            await self.set_alias(
                plugin_id=acc.plugin_id,
                account_id=acc.id,
                alias=acc.alias,
                external_uid=acc.external_uid,
            )
        return accounts

    async def list_orphans(self, live_account_ids: set[str]) -> list[dict[str, str]]:
        async with self._db.session() as session:
            rows = (await session.execute(select(AccountAlias))).scalars().all()
        orphans: list[dict[str, str]] = []
        for row in rows:
            if row.account_id not in live_account_ids:
                orphans.append(
                    {
                        "plugin_id": row.plugin_id,
                        "account_id": row.account_id,
                        "external_uid": row.external_uid or "",
                        "alias": row.alias,
                    }
                )
        return orphans

    async def delete_orphans(self, live_account_ids: set[str]) -> int:
        async with self._db.session() as session:
            rows = (await session.execute(select(AccountAlias))).scalars().all()
            removed = 0
            for row in rows:
                if row.account_id not in live_account_ids:
                    await session.delete(row)
                    removed += 1
            await session.commit()
            return removed

    async def remap_plugin_id(self, old_plugin_id: str, new_plugin_id: str) -> int:
        if old_plugin_id == new_plugin_id:
            return 0
        async with self._db.session() as session:
            rows = (
                await session.execute(select(AccountAlias).where(AccountAlias.plugin_id == old_plugin_id))
            ).scalars().all()
            for row in rows:
                row.plugin_id = new_plugin_id
            await session.commit()
            return len(rows)
