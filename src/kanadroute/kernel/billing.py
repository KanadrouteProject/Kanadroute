"""Billing, micro-unit quota deduction, RPM limiter, and pricing calculation."""

from __future__ import annotations

import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update

from ..db.engine import Database
from ..db.models import ApiToken, BillingLedger, RequestLog, User

# Default fallback reference pricing (RMB per 1M tokens)
DEFAULT_PRICE_PER_1M = {
    "prompt": 2.0,
    "cached": 0.5,
    "completion": 8.0,
}
# 1 USD ~= 7.2 RMB for micro-unit conversion when pricing only specifies RMB
RMB_TO_USD = 1.0 / 7.2


def compute_cost(
    *,
    prompt_tokens: int,
    cached_tokens: int,
    completion_tokens: int,
    pricing: dict[str, Any] | None,
    group_multiplier: float = 1.0,
    is_free_model: bool = False,
) -> tuple[int, float]:
    """Return `(cost_micro_usd, official_cost_rmb)`."""
    billable_cached = max(0, min(cached_tokens, prompt_tokens))
    billable_miss = max(0, prompt_tokens - billable_cached)
    out_tok = max(0, completion_tokens)

    p = pricing or {}
    prompt_rate = float(p.get("prompt_rate", DEFAULT_PRICE_PER_1M["prompt"]))
    cached_rate = float(p.get("cached_rate", min(prompt_rate, DEFAULT_PRICE_PER_1M["cached"])))
    completion_rate = float(p.get("completion_rate", DEFAULT_PRICE_PER_1M["completion"]))

    official_rmb = (
        billable_miss * prompt_rate
        + billable_cached * cached_rate
        + out_tok * completion_rate
    ) / 1_000_000.0

    if is_free_model or group_multiplier <= 0.0:
        return 0, round(official_rmb, 6)

    usd = official_rmb * RMB_TO_USD * max(0.0, group_multiplier)
    cost_micro = int(round(usd * 1_000_000))
    return max(0, cost_micro), round(official_rmb, 6)


class RpmLimiter:
    """In-memory sliding 60-second window RPM limiter keyed by API token ID."""

    def __init__(self) -> None:
        self._windows: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, token_id: str, rpm_limit: int | None) -> bool:
        if not rpm_limit or rpm_limit <= 0:
            return True
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            q = self._windows.setdefault(token_id, deque())
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= rpm_limit:
                return False
            q.append(now)
            return True


class BillingService:
    """Handles atomic quota deductions, request log writes, and RPM checks."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self.rpm = RpmLimiter()

    async def settle_request(
        self,
        *,
        request_id: str,
        user_id: str | None,
        token_id: str | None,
        plugin_id: str | None,
        account_id: str | None,
        protocol: str,
        public_model: str,
        upstream_model: str,
        status_code: int,
        ttft_ms: int | None,
        total_ms: int,
        tps: float | None,
        prompt_tokens: int,
        cached_tokens: int,
        completion_tokens: int,
        reasoning_tokens: int,
        cache_creation_tokens: int,
        cost_micro: int,
        official_cost_rmb: float,
        upstream_credits: float | None,
        error_code: str | None,
        error_message: str | None,
        client_ip: str,
    ) -> None:
        async with self._db.session() as session:
            session.add(
                RequestLog(
                    request_id=request_id,
                    created_at=datetime.now(timezone.utc),
                    user_id=user_id,
                    token_id=token_id,
                    plugin_id=plugin_id,
                    account_id=account_id,
                    protocol=protocol,
                    public_model=public_model,
                    upstream_model=upstream_model,
                    status_code=status_code,
                    ttft_ms=ttft_ms,
                    total_ms=total_ms,
                    tps=tps,
                    prompt_tokens=prompt_tokens,
                    cached_tokens=cached_tokens,
                    cache_creation_tokens=cache_creation_tokens,
                    completion_tokens=completion_tokens,
                    reasoning_tokens=reasoning_tokens,
                    cost_micro=cost_micro,
                    official_cost_rmb=official_cost_rmb,
                    upstream_credits=upstream_credits,
                    error_code=error_code,
                    error_message=(error_message[:500] if error_message else None),
                    client_ip=client_ip,
                )
            )
            if user_id and cost_micro > 0:
                await session.execute(
                    update(User)
                    .where(User.id == user_id)
                    .values(
                        quota_micro=User.quota_micro - cost_micro,
                        used_quota_micro=User.used_quota_micro + cost_micro,
                    )
                )
            if token_id:
                tok_values: dict[str, Any] = {"last_used_at": datetime.now(timezone.utc)}
                if cost_micro > 0:
                    tok_values["used_quota_micro"] = ApiToken.used_quota_micro + cost_micro
                await session.execute(
                    update(ApiToken).where(ApiToken.id == token_id).values(**tok_values)
                )
                if cost_micro > 0:
                    tok = (
                        await session.execute(select(ApiToken).where(ApiToken.id == token_id))
                    ).scalar_one_or_none()
                    if (
                        tok is not None
                        and tok.quota_limit_micro is not None
                        and tok.used_quota_micro >= tok.quota_limit_micro
                        and tok.status == "active"
                    ):
                        tok.status = "exhausted"
            await session.commit()

    async def adjust_user_quota(
        self,
        *,
        user_id: str,
        delta_micro: int,
        kind: str,
        remark: str,
        ref_id: str | None = None,
    ) -> int:
        async with self._db.session() as session:
            user = await session.get(User, user_id)
            if user is None:
                raise ValueError("User not found")
            user.quota_micro += delta_micro
            balance_after = user.quota_micro
            session.add(
                BillingLedger(
                    user_id=user_id,
                    kind=kind,
                    delta_micro=delta_micro,
                    balance_after_micro=balance_after,
                    remark=remark,
                    ref_id=ref_id,
                )
            )
            await session.commit()
            return balance_after
