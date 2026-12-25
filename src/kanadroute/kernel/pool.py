"""Unified high-availability account pool with CAS reauth locks, single-flight refresh, and breaker."""

from __future__ import annotations

import asyncio
import fnmatch
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from kanadroute_sdk import (
    AccountContext,
    ProviderPlugin,
    RefreshOutcome,
    UpstreamError,
    UpstreamErrorKind,
)
from sqlalchemy import select

from ..db.engine import Database
from ..db.models import Account, AccountSecret
from ..security.keystore import Keystore
from .alerts import AlertService
from .sticky import fnv1a_32

_SCALE = 1_000_000


def cooldown_until_next_4am() -> float:
    """Return epoch timestamp of the next local 04:00."""
    now = datetime.now()
    target = now.replace(hour=4, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target.timestamp()


@dataclass
class AccountRuntime:
    """Hot in-memory operational state for one upstream account."""

    account_id: str
    plugin_id: str
    region: str = "default"
    credits: float = 0.0
    last_used_at: float = 0.0
    last_pick_at: float = 0.0
    success_count: int = 0
    failure_count: int = 0
    hard_credit_until: float = 0.0
    soft_rate_until: float = 0.0
    soft_rate_streak: int = 0
    model_rate_until: dict[str, float] = field(default_factory=dict)
    breaker_fails: int = 0
    breaker_retry_count: int = 0
    breaker_until: float = 0.0
    last_error: str | None = None

    def is_hard_blocked(self, now: float) -> bool:
        return self.breaker_until > now

    def is_model_rate_limited(self, model_id: str, now: float) -> bool:
        until = self.model_rate_until.get(model_id, 0.0)
        if until <= now and model_id in self.model_rate_until:
            self.model_rate_until.pop(model_id, None)
            return False
        return until > now

    def is_auto_cooled(self, now: float) -> bool:
        return self.hard_credit_until > now or self.soft_rate_until > now

    def cooldown_remaining(self, now: float | None = None) -> int:
        ts = time.time() if now is None else now
        until = max(self.hard_credit_until, self.soft_rate_until, self.breaker_until)
        return max(0, int(round(until - ts)))

    def success_rate(self) -> float | None:
        total = self.success_count + self.failure_count
        if total == 0:
            return None
        return self.success_count / total


class RefreshCoordinator:
    """Single-flight per-account token refresh coordinator.

    Strictly honors `RefreshPolicy.single_attempt=True` (critical for Qoder OAuth
    where repeating a refresh token revokes the entire token family).
    """

    def __init__(self, pool: AccountPool) -> None:
        self._pool = pool
        self._locks: dict[str, asyncio.Lock] = {}
        self._meta_lock = asyncio.Lock()

    async def _lock_for(self, account_id: str) -> asyncio.Lock:
        async with self._meta_lock:
            lock = self._locks.get(account_id)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[account_id] = lock
            return lock

    async def refresh(
        self,
        plugin: ProviderPlugin,
        account_id: str,
        *,
        force: bool = False,
        observed_generation: int | None = None,
    ) -> RefreshOutcome:
        lock = await self._lock_for(account_id)
        async with lock:
            ctx = await self._pool.load_account_context(account_id)
            if ctx is None:
                return RefreshOutcome(updated=False, error="Account not found")
            if ctx.reauth_required:
                return RefreshOutcome(updated=False, error="Account requires reauthorization")
            # Another waiter already rotated the credential!
            if observed_generation is not None and ctx.cred_generation != observed_generation:
                return RefreshOutcome(updated=True, secrets=ctx.secrets)
            policy = plugin.get_refresh_policy()
            if not force and not plugin.account_needs_refresh(ctx, policy.skew_seconds):
                return RefreshOutcome(updated=False, secrets=ctx.secrets)

            # Strictly single attempt when policy demands it (e.g. Qoder)
            attempts = 1 if policy.single_attempt else 1
            outcome = RefreshOutcome(updated=False)
            for _ in range(attempts):
                outcome = await plugin.refresh_account(ctx, force=force)
                if outcome.updated or outcome.mark_reauth:
                    break

            if outcome.updated and outcome.secrets is not None:
                # Refresh NEVER clears reauth_required (WorkBuddy invariant)
                await self._pool.save_secrets(
                    account_id,
                    outcome.secrets,
                    state_patch=outcome.state_patch,
                    external_uid=outcome.external_uid,
                    email=outcome.email,
                    increment_generation=True,
                    clear_reauth=False,
                )
            elif outcome.mark_reauth:
                await self._pool.lock_for_reauth(
                    account_id,
                    code="refresh_failed",
                    reason=outcome.error or "Token refresh failed",
                    expected_generation=ctx.cred_generation,
                )
            return outcome


class AccountPool:
    """Unified multi-plugin upstream account pool & health state machine."""

    def __init__(
        self,
        db: Database,
        keystore: Keystore,
        alerts: AlertService | None = None,
    ) -> None:
        self._db = db
        self._keystore = keystore
        self._alerts = alerts
        self._runtime: dict[str, AccountRuntime] = {}
        self._rr_cursor: dict[str, int] = {}
        self._active_id: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self.refresh_coordinator = RefreshCoordinator(self)

        # Tunables
        self.soft_rate_base = 30.0
        self.soft_rate_max = 7200.0
        self.breaker_threshold = 3
        self.breaker_base = 120.0
        self.breaker_max = 21600.0
        self.min_pick_gap = 0.1
        self.idle_weight_per_hour = 0.5
        self.idle_weight_max = 4.0
        self.low_health_threshold = 0.3

    def runtime_for(self, account_id: str, plugin_id: str = "", region: str = "default") -> AccountRuntime:
        rt = self._runtime.get(account_id)
        if rt is None:
            rt = AccountRuntime(account_id=account_id, plugin_id=plugin_id, region=region)
            self._runtime[account_id] = rt
        return rt

    def remove_runtime(self, account_id: str) -> None:
        self._runtime.pop(account_id, None)

    async def load_account_context(self, account_id: str) -> AccountContext | None:
        async with self._db.session() as session:
            acc = await session.get(Account, account_id)
            if acc is None:
                return None
            sec = await session.get(AccountSecret, account_id)
            secrets = self._keystore.decrypt_json(sec.ciphertext) if sec else {}
            return AccountContext(
                id=acc.id,
                plugin_id=acc.plugin_id,
                external_uid=acc.external_uid,
                region=acc.region,
                alias=acc.alias,
                kind=acc.kind,
                device_id=acc.device_id,
                email=acc.email,
                enabled=acc.enabled,
                checkin_enabled=acc.checkin_enabled,
                reauth_required=acc.reauth_required,
                cred_generation=acc.cred_generation,
                concurrency_limit=acc.concurrency_limit,
                secrets=secrets,
                state=dict(acc.state_json) if isinstance(acc.state_json, dict) else {},
            )

    async def list_account_contexts(
        self,
        plugin_id: str,
        *,
        region: str | None = None,
        enabled_only: bool = False,
    ) -> list[AccountContext]:
        async with self._db.session() as session:
            stmt = select(Account).where(Account.plugin_id == plugin_id)
            if region:
                stmt = stmt.where(Account.region == region)
            if enabled_only:
                stmt = stmt.where(Account.enabled.is_(True))
            stmt = stmt.order_by(Account.created_at.asc())
            accounts = (await session.execute(stmt)).scalars().all()
            if not accounts:
                return []
            ids = [a.id for a in accounts]
            sec_rows = (
                await session.execute(
                    select(AccountSecret).where(AccountSecret.account_id.in_(ids))
                )
            ).scalars().all()
            sec_map = {s.account_id: self._keystore.decrypt_json(s.ciphertext) for s in sec_rows}
            return [
                AccountContext(
                    id=a.id,
                    plugin_id=a.plugin_id,
                    external_uid=a.external_uid,
                    region=a.region,
                    alias=a.alias,
                    kind=a.kind,
                    device_id=a.device_id,
                    email=a.email,
                    enabled=a.enabled,
                    checkin_enabled=a.checkin_enabled,
                    reauth_required=a.reauth_required,
                    cred_generation=a.cred_generation,
                    concurrency_limit=a.concurrency_limit,
                    secrets=sec_map.get(a.id, {}),
                    state=dict(a.state_json) if isinstance(a.state_json, dict) else {},
                )
                for a in accounts
            ]

    async def save_secrets(
        self,
        account_id: str,
        secrets: dict[str, Any],
        *,
        state_patch: dict[str, Any] | None = None,
        external_uid: str | None = None,
        email: str | None = None,
        increment_generation: bool = True,
        clear_reauth: bool = False,
    ) -> None:
        encrypted = self._keystore.encrypt_json(secrets)
        async with self._db.session() as session:
            acc = await session.get(Account, account_id)
            if acc is None:
                return
            sec = await session.get(AccountSecret, account_id)
            if sec is None:
                session.add(AccountSecret(account_id=account_id, ciphertext=encrypted))
            else:
                sec.ciphertext = encrypted
            if increment_generation:
                acc.cred_generation += 1
            if clear_reauth:
                acc.reauth_required = False
                acc.auth_error_code = None
                acc.auth_error_at = None
                acc.status = "active"
                acc.last_error = None
            if external_uid is not None:
                acc.external_uid = external_uid
            if email is not None:
                acc.email = email
            if state_patch:
                merged = dict(acc.state_json) if isinstance(acc.state_json, dict) else {}
                merged.update(state_patch)
                acc.state_json = merged
            await session.commit()
        if clear_reauth:
            rt = self._runtime.get(account_id)
            if rt:
                rt.breaker_until = 0.0
                rt.breaker_fails = 0
                rt.soft_rate_until = 0.0
                rt.hard_credit_until = 0.0
                rt.last_error = None

    async def update_state(self, account_id: str, patch: dict[str, Any]) -> None:
        async with self._db.session() as session:
            acc = await session.get(Account, account_id)
            if acc is None:
                return
            merged = dict(acc.state_json) if isinstance(acc.state_json, dict) else {}
            merged.update(patch)
            acc.state_json = merged
            if "credits_remaining" in patch and isinstance(patch["credits_remaining"], (int, float)):
                rt = self.runtime_for(acc.id, acc.plugin_id, acc.region)
                rt.credits = float(patch["credits_remaining"])
                if rt.credits > 0 and rt.hard_credit_until > 0:
                    rt.hard_credit_until = 0.0
            await session.commit()

    async def lock_for_reauth(
        self,
        account_id: str,
        *,
        code: str | None,
        reason: str,
        expected_generation: int | None = None,
    ) -> bool:
        """CAS-guarded reauthorization lock. Late errors from stale generations are ignored."""
        now = datetime.now(timezone.utc)
        async with self._db.session() as session:
            acc = await session.get(Account, account_id)
            if acc is None:
                return False
            if expected_generation is not None and acc.cred_generation != expected_generation:
                return False
            already_locked = acc.reauth_required
            acc.reauth_required = True
            acc.status = "reauth_required"
            acc.auth_error_code = code
            acc.auth_error_at = now
            acc.last_error = reason[:500]
            plugin_id = acc.plugin_id
            alias = acc.alias or acc.external_uid or acc.id[:8]
            await session.commit()

        rt = self.runtime_for(account_id, plugin_id)
        rt.last_error = reason[:300]
        if self._alerts and not already_locked:
            await self._alerts.emit(
                "reauth_required",
                f"账号需重新授权 ({plugin_id})",
                f"账号 `{alias}` 触发重新授权锁定\n错误码: `{code or '-'}`\n原因: {reason[:200]}",
                severity="warning",
                meta={"plugin_id": plugin_id, "account_id": account_id, "code": code},
            )
        return True

    def clear_credit_cooldown(self, account_id: str) -> None:
        rt = self._runtime.get(account_id)
        if rt:
            rt.hard_credit_until = 0.0

    def is_model_exempt_from_auto_cool(
        self, model_id: str, patterns: list[str]
    ) -> bool:
        if not model_id or not patterns:
            return False
        low = model_id.lower()
        bare = low.split(":", 1)[-1].split("/", 1)[-1]
        for raw_pat in patterns:
            pat = raw_pat.strip().lower()
            if not pat:
                continue
            if fnmatch.fnmatch(low, pat) or fnmatch.fnmatch(bare, pat):
                return True
        return False

    async def pick_candidates(
        self,
        plugin: ProviderPlugin,
        *,
        model_id: str,
        region: str | None = None,
        strategy: str | None = None,
        is_free_model: bool = False,
        exclude_ids: set[str] | None = None,
        sticky_account_id: str | None = None,
    ) -> list[AccountContext]:
        """Return ordered eligible candidate accounts honoring region, status, free whitelist, and cooldown."""
        exclude = exclude_ids or set()
        now_dt = datetime.now(timezone.utc)
        now = time.time()
        chosen_strategy = strategy or plugin.get_pool_strategy()
        exempt_free = is_free_model or plugin.is_free_model(model_id) or self.is_model_exempt_from_auto_cool(
            model_id, plugin.get_free_model_patterns()
        )

        async with self._db.session() as session:
            stmt = select(Account).where(
                Account.plugin_id == plugin.manifest.id,
                Account.enabled.is_(True),
            )
            if region and region != "default":
                stmt = stmt.where(Account.region == region)
            stmt = stmt.order_by(Account.created_at.asc())
            rows = (await session.execute(stmt)).scalars().all()
            if not rows:
                return []
            ids = [a.id for a in rows]
            sec_rows = (
                await session.execute(
                    select(AccountSecret).where(AccountSecret.account_id.in_(ids))
                )
            ).scalars().all()
            sec_map = {s.account_id: self._keystore.decrypt_json(s.ciphertext) for s in sec_rows}

        available: list[AccountContext] = []
        soft_cooled: list[tuple[float, AccountContext]] = []

        for acc in rows:
            if acc.id in exclude:
                continue
            # Hard exclusions — NEVER bypassed by free model whitelist!
            if acc.manual_disabled or acc.reauth_required:
                continue
            if acc.manual_until is not None:
                manual_dt = acc.manual_until
                if manual_dt.tzinfo is None:
                    manual_dt = manual_dt.replace(tzinfo=timezone.utc)
                if manual_dt > now_dt:
                    continue

            rt = self.runtime_for(acc.id, acc.plugin_id, acc.region)
            if rt.is_hard_blocked(now):
                continue
            if rt.is_model_rate_limited(model_id, now):
                continue

            ctx = AccountContext(
                id=acc.id,
                plugin_id=acc.plugin_id,
                external_uid=acc.external_uid,
                region=acc.region,
                alias=acc.alias,
                kind=acc.kind,
                device_id=acc.device_id,
                email=acc.email,
                enabled=acc.enabled,
                checkin_enabled=acc.checkin_enabled,
                reauth_required=acc.reauth_required,
                cred_generation=acc.cred_generation,
                concurrency_limit=acc.concurrency_limit,
                secrets=sec_map.get(acc.id, {}),
                state=dict(acc.state_json) if isinstance(acc.state_json, dict) else {},
            )

            # Sync credit score hint from persisted state if present
            if rt.credits == 0.0 and isinstance(ctx.state.get("credits_remaining"), (int, float)):
                rt.credits = float(ctx.state["credits_remaining"])

            if rt.is_auto_cooled(now) and not exempt_free:
                # Track soft-rate cooled accounts for earliest-expiry fallback
                if rt.hard_credit_until <= now:
                    soft_cooled.append((rt.soft_rate_until, ctx))
                continue

            available.append(ctx)

        if not available:
            if soft_cooled:
                soft_cooled.sort(key=lambda item: item[0])
                return [item[1] for item in soft_cooled]
            return []

        async with self._lock:
            pool_key = f"{plugin.manifest.id}:{region or 'all'}"
            if chosen_strategy == "single_affinity":
                if sticky_account_id:
                    for c in available:
                        if c.id == sticky_account_id:
                            return [c]
                return [available[0]]

            if chosen_strategy == "failover":
                active_id = self._active_id.get(pool_key)
                ordered = list(available)
                if active_id:
                    ordered.sort(key=lambda c: 0 if c.id == active_id else 1)
                return ordered

            if chosen_strategy == "random":
                shuffled = list(available)
                random.shuffle(shuffled)
                return shuffled

            if chosen_strategy == "round_robin":
                idx = self._rr_cursor.get(pool_key, 0) % len(available)
                self._rr_cursor[pool_key] = (idx + 1) % len(available)
                return available[idx:] + available[:idx]

            # Default: 3-factor weighted Top-5 anti-thundering-herd (WorkBuddy algorithm)
            max_credits = max(
                (self.runtime_for(c.id).credits for c in available), default=0.0
            )
            scored: list[tuple[float, AccountContext]] = []
            for c in available:
                rt = self.runtime_for(c.id)
                credit_score = (rt.credits / max_credits * 10.0) if max_credits > 0 else 0.0
                idle_hours = (now - rt.last_used_at) / 3600.0 if rt.last_used_at > 0 else 2.0
                idle_score = max(0.0, min(idle_hours * self.idle_weight_per_hour, self.idle_weight_max))
                sr = rt.success_rate()
                rate_score = sr * 3.0 if sr is not None else 1.5
                scored.append((1.0 + credit_score + idle_score + rate_score, c))
            scored.sort(key=lambda item: item[0], reverse=True)

            # Sticky hint gets placed first when healthy
            if sticky_account_id:
                for i, (_, c) in enumerate(scored):
                    if c.id == sticky_account_id:
                        sticky_item = scored.pop(i)
                        return [sticky_item[1]] + [x[1] for x in scored]

            top = scored[:5]
            fresh_top = [
                item for item in top if (now - self.runtime_for(item[1].id).last_pick_at) >= self.min_pick_gap
            ]
            chosen_pool = fresh_top or top
            weights = [max(1, int(s * _SCALE)) for s, _ in chosen_pool]
            total_w = sum(weights)
            pick_val = random.randrange(total_w)
            acc_w = 0
            picked_idx = 0
            for i, w in enumerate(weights):
                acc_w += w
                if pick_val < acc_w:
                    picked_idx = i
                    break
            first = chosen_pool[picked_idx][1]
            self.runtime_for(first.id).last_pick_at = now
            rest = [c for _, c in scored if c.id != first.id]
            return [first] + rest

    def sticky_pick_index(self, session_key: str, count: int) -> int:
        return fnv1a_32(session_key) % count if count > 0 else 0

    def record_success(self, account_id: str, plugin_id: str, region: str = "default") -> None:
        now = time.time()
        rt = self.runtime_for(account_id, plugin_id, region)
        rt.last_used_at = now
        rt.success_count += 1
        rt.soft_rate_streak = 0
        rt.soft_rate_until = 0.0
        rt.breaker_fails = 0
        rt.breaker_retry_count = 0
        rt.breaker_until = 0.0
        rt.last_error = None
        self._active_id[f"{plugin_id}:{region}"] = account_id

    async def apply_error(
        self,
        account: AccountContext,
        err: UpstreamError,
        *,
        model_id: str | None = None,
    ) -> None:
        """Apply plugin-classified error semantics to pool health state."""
        now = time.time()
        rt = self.runtime_for(account.id, account.plugin_id, account.region)
        rt.last_error = err.message[:300]

        # Session limits & fingerprint errors NEVER penalize the account
        if err.kind in (
            UpstreamErrorKind.SESSION_LIMIT,
            UpstreamErrorKind.FINGERPRINT,
            UpstreamErrorKind.BAD_PARAMS,
            UpstreamErrorKind.CLIENT,
            UpstreamErrorKind.CANCELLED,
        ):
            return

        rt.failure_count += 1

        if err.kind == UpstreamErrorKind.SESSION_DEAD or err.should_mark_reauth:
            await self.lock_for_reauth(
                account.id,
                code=err.upstream_code or str(err.http_status),
                reason=err.message,
                expected_generation=account.cred_generation,
            )
            return

        if err.kind == UpstreamErrorKind.HARD_CREDIT:
            rt.hard_credit_until = err.cooldown_until or cooldown_until_next_4am()
            return

        if err.kind == UpstreamErrorKind.MODEL_RATE:
            target_model = err.model_id or model_id or ""
            if target_model:
                rt.model_rate_until[target_model] = err.cooldown_until or (now + (err.retry_after or 60.0))
            return

        if err.kind == UpstreamErrorKind.SOFT_RATE:
            if err.retry_after and err.retry_after > 0:
                rt.soft_rate_until = now + min(err.retry_after, self.soft_rate_max)
            else:
                rt.soft_rate_streak += 1
                delay = min(
                    self.soft_rate_base * (2 ** (rt.soft_rate_streak - 1)),
                    self.soft_rate_max,
                )
                rt.soft_rate_until = now + delay
            return

        if err.kind == UpstreamErrorKind.NOT_FOUND:
            rt.soft_rate_until = max(rt.soft_rate_until, now + 60.0)
            rt.breaker_fails += 1
        elif err.kind == UpstreamErrorKind.SERVER:
            rt.breaker_fails += 1

        if rt.breaker_fails >= self.breaker_threshold:
            delay = min(
                self.breaker_base * (2 ** rt.breaker_retry_count),
                self.breaker_max,
            )
            rt.breaker_until = now + delay
            rt.breaker_retry_count += 1
            rt.breaker_fails = 0
