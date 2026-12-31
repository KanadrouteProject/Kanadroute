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

from .account_store import JsonAccountStore, StoredAccount
from .alerts import AlertService
from .sticky import fnv1a_32

_SCALE = 1_000_000


def _bare_model_id(model_id: str) -> str:
    low = (model_id or "").strip().lower()
    return low.split(":", 1)[-1].split("/", 1)[-1]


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
        req_low = (model_id or "").strip().lower()
        if not req_low:
            return False
        req_bare = _bare_model_id(req_low)
        req_has_prefix = ":" in req_low or "/" in req_low
        expired: list[str] = []
        limited = False
        for key, until in self.model_rate_until.items():
            if until <= now:
                expired.append(key)
                continue
            k_low = (key or "").strip().lower()
            if k_low == req_low:
                limited = True
            elif not req_has_prefix or (":" not in k_low and "/" not in k_low):
                if _bare_model_id(k_low) == req_bare:
                    limited = True
        for key in expired:
            self.model_rate_until.pop(key, None)
        return limited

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

    Strictly honors `RefreshPolicy.single_attempt=True` (for rotating OAuth
    token families where repeating a refresh token revokes the entire session).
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

            # Strictly single attempt when policy demands it
            attempts = 1 if policy.single_attempt else 1
            outcome = RefreshOutcome(updated=False)
            for _ in range(attempts):
                outcome = await plugin.refresh_account(ctx, force=force)
                if outcome.updated or outcome.mark_reauth:
                    break

            if outcome.updated and outcome.secrets is not None:
                # Refresh NEVER clears reauth_required (security invariant)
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
        store: JsonAccountStore,
        alerts: AlertService | None = None,
    ) -> None:
        self.store = store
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
        rec = await self.store.get(account_id)
        if rec is None:
            return None
        alias_store = getattr(self, "alias_store", None)
        if alias_store is not None:
            rec = await alias_store.overlay_account(rec)
        return rec.to_context()

    async def list_account_contexts(
        self,
        plugin_id: str,
        *,
        region: str | None = None,
        enabled_only: bool = False,
    ) -> list[AccountContext]:
        records = await self.store.list_accounts(
            plugin_id=plugin_id, region=region, enabled_only=enabled_only
        )
        alias_store = getattr(self, "alias_store", None)
        if alias_store is not None:
            records = await alias_store.overlay_accounts(records)
        return [r.to_context() for r in records]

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
        def _apply(acc: StoredAccount) -> None:
            acc.secrets = dict(secrets)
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

        updated, _ = await self.store.mutate(account_id, _apply)
        if updated is not None and clear_reauth:
            rt = self._runtime.get(account_id)
            if rt:
                rt.breaker_until = 0.0
                rt.breaker_fails = 0
                rt.soft_rate_until = 0.0
                rt.hard_credit_until = 0.0
                rt.model_rate_until.clear()
                rt.last_error = None

    async def update_state(self, account_id: str, patch: dict[str, Any]) -> None:
        def _apply(acc: StoredAccount) -> None:
            merged = dict(acc.state_json) if isinstance(acc.state_json, dict) else {}
            merged.update(patch)
            acc.state_json = merged

        acc, _ = await self.store.mutate(account_id, _apply)
        if acc is not None and "credits_remaining" in patch and isinstance(patch["credits_remaining"], (int, float)):
            rt = self.runtime_for(acc.id, acc.plugin_id, acc.region)
            rt.credits = float(patch["credits_remaining"])
            if rt.credits > 0 and rt.hard_credit_until > 0:
                rt.hard_credit_until = 0.0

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

        def _apply(acc: StoredAccount) -> Any:
            if expected_generation is not None and acc.cred_generation != expected_generation:
                return self.store.SKIP
            already = acc.reauth_required
            acc.reauth_required = True
            acc.status = "reauth_required"
            acc.auth_error_code = code
            acc.auth_error_at = now
            acc.last_error = reason[:500]
            return already

        acc, already_locked = await self.store.mutate(account_id, _apply)
        if acc is None or already_locked is self.store.SKIP:
            return False

        plugin_id = acc.plugin_id
        alias = acc.alias or acc.external_uid or acc.id[:8]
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

        reg_filter = region if (region and region != "default") else None
        rows = await self.store.list_accounts(
            plugin_id=plugin.manifest.id,
            region=reg_filter,
            enabled_only=True,
        )
        if not rows:
            return []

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

            ctx = acc.to_context()

            # Sync credit score hint from persisted state if present
            if rt.credits == 0.0 and isinstance(ctx.state.get("credits_remaining"), (int, float)):
                rt.credits = float(ctx.state["credits_remaining"])

            # Free-model whitelist exempts quota/credit exhaustion (HARD_CREDIT),
            # while still respecting 429 rate-limit backoff (SOFT_RATE) so healthy
            # accounts are tried first before falling back to earliest-expiry soft_cooled.
            if rt.hard_credit_until > now and not exempt_free:
                continue
            if rt.soft_rate_until > now:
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

            # Default: 3-factor weighted Top-5 anti-thundering-herd selection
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

        # Non-penalizing or explicit skip_cooldown errors NEVER penalize the account
        if err.skip_cooldown or err.kind in (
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
            target_model = (err.model_id or model_id or "").strip()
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
