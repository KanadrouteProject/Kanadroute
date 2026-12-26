"""Scoped KernelContext implementation injected into every loaded plugin."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import httpx
from kanadroute_sdk import AccountContext, WalJournalClient
from pydantic import BaseModel

from ..security.redact import SecretRedactor
from .alerts import AlertService
from .concurrency import ConcurrencyManager
from .pool import AccountPool


class ScopedKernelContext:
    """Concrete KernelContext bound to a single plugin instance (zero DB access)."""

    def __init__(
        self,
        *,
        plugin_id: str,
        data_dir: Path,
        accounts_dir: Path,
        http_client: httpx.AsyncClient,
        config_getter,
        pool: AccountPool,
        wal_journal: WalJournalClient,
        redactor: SecretRedactor,
        alerts: AlertService,
        pool_change_hook=None,
        plugin_logs=None,
        model_sync_hook=None,
        concurrency: ConcurrencyManager | None = None,
    ) -> None:
        self.plugin_id = plugin_id
        self.data_dir = data_dir
        self.accounts_dir = accounts_dir
        self.http_client = http_client
        self.wal_journal = wal_journal
        self.logger = logging.getLogger(f"kanadroute.plugin.{plugin_id}")
        self._config_getter = config_getter
        self._pool = pool
        self._redactor = redactor
        self._alerts = alerts
        self._pool_change_hook = pool_change_hook
        self._plugin_logs = plugin_logs
        self._model_sync_hook = model_sync_hook
        self._concurrency = concurrency

    def get_config(self) -> BaseModel:
        return self._config_getter()

    async def get_accounts(
        self, *, region: str | None = None, enabled_only: bool = False
    ) -> list[AccountContext]:
        return await self._pool.list_account_contexts(
            self.plugin_id, region=region, enabled_only=enabled_only
        )

    async def get_account(self, account_id: str) -> AccountContext | None:
        ctx = await self._pool.load_account_context(account_id)
        if ctx is None or ctx.plugin_id != self.plugin_id:
            return None
        return ctx

    async def update_account_state(self, account_id: str, patch: dict[str, Any]) -> None:
        await self._pool.update_state(account_id, patch)

    async def save_account_secrets(
        self,
        account_id: str,
        secrets: dict[str, Any],
        *,
        increment_generation: bool = False,
        clear_reauth: bool = False,
    ) -> None:
        await self._pool.save_secrets(
            account_id,
            secrets,
            increment_generation=increment_generation,
            clear_reauth=clear_reauth,
        )

    async def mark_account_reauth(
        self,
        account_id: str,
        code: str | None,
        reason: str,
        *,
        expected_generation: int | None = None,
    ) -> bool:
        updated = await self._pool.lock_for_reauth(
            account_id,
            code=code,
            reason=reason,
            expected_generation=expected_generation,
        )
        if updated and self._plugin_logs is not None:
            await self._plugin_logs.record(
                self.plugin_id,
                "account.reauth_required",
                f"账号已标记需重新授权：{reason}",
                level="warning",
                status="error",
                account_id=account_id,
                detail={"code": code, "expected_generation": expected_generation},
            )
        return updated

    def register_secrets_for_redaction(self, values: list[str]) -> None:
        self._redactor.register(values)

    async def emit_alert(
        self,
        event_type: str,
        title: str,
        message: str,
        *,
        severity: str = "warning",
        meta: dict[str, Any] | None = None,
    ) -> None:
        merged_meta = {"plugin_id": self.plugin_id, **(meta or {})}
        if self._plugin_logs is not None:
            await self._plugin_logs.record(
                self.plugin_id,
                "alert.emit",
                f"{title}：{message}",
                level="error" if severity == "error" else "warning",
                status="ok",
                detail={"event_type": event_type, "severity": severity, **(meta or {})},
            )
        await self._alerts.emit(event_type, title, message, severity=severity, meta=merged_meta)

    async def notify_pool_changed(self) -> None:
        if self._pool_change_hook is not None:
            await self._pool_change_hook()

    async def set_account_credit_cooldown_clear(self, account_id: str) -> None:
        self._pool.clear_credit_cooldown(account_id)

    async def sync_models(self, *, force: bool = True) -> None:
        if self._model_sync_hook is not None:
            await self._model_sync_hook(self.plugin_id, force=force)

    def get_active_concurrency(self, bucket_key: str) -> int:
        if self._concurrency is None:
            return 0
        return self._concurrency.active_for_bucket(bucket_key)
