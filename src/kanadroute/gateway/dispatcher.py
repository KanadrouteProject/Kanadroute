"""Core inference dispatcher: RBAC/billing preflight, concurrency, pre-commit peek, fallback chains, shielded teardown."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import anyio
from fastapi import Request
from fastapi.responses import JSONResponse
from kanadroute_sdk import (
    AccountContext,
    CanonicalChatRequest,
    StreamEvent,
    StreamEventKind,
    UpstreamError,
    UpstreamErrorKind,
    UsageData,
)
from sqlalchemy import select

from ..db.engine import Database
from ..db.models import (
    ApiToken,
    ModelFallbackChain,
    ModelRoute,
    SystemSetting,
    User,
    UserGroup,
)
from ..kernel.billing import BillingService, compute_cost
from ..kernel.concurrency import ConcurrencyManager, ConcurrencyTicket
from ..kernel.metrics import MetricsRegistry
from ..kernel.reasoning import apply_model_caps
from ..kernel.plugin_registry import PluginRegistry, PluginRuntime
from ..kernel.pool import AccountPool
from ..kernel.sticky import StickyRouter
from ..security.session import hash_api_key

logger = logging.getLogger(__name__)


@dataclass
class AuthContext:
    user: User
    token: ApiToken | None
    group: UserGroup | None
    client_ip: str


@dataclass
class RouteTarget:
    public_model: str
    runtime: PluginRuntime
    upstream_model: str
    region: str
    priority: int
    weight: int
    is_free_model: bool
    dispatch_mode: str | None
    pricing: dict[str, Any]


def error_response(
    status: int,
    message: str,
    *,
    error_type: str = "api_error",
    code: str | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "message": message,
                "type": error_type,
                "code": code or str(status),
            }
        },
    )


def _match_status_trigger(status: int, triggers: list[str]) -> bool:
    for trig in triggers:
        t = trig.lower()
        if t == "5xx" and 500 <= status <= 599:
            return True
        if t == "429" and status == 429:
            return True
        if t == "no_account" and status in (503, 404):
            return True
        if t == str(status):
            return True
    return False


class OpenedStream:
    """Holds a pre-peeked upstream stream and guarantees shielded teardown + billing settlement."""

    def __init__(
        self,
        *,
        dispatcher: GatewayDispatcher,
        request_id: str,
        auth: AuthContext,
        protocol: str,
        public_model: str,
        upstream_model: str,
        runtime: PluginRuntime,
        account: AccountContext,
        route_is_free: bool,
        pricing: dict[str, Any],
        ticket: ConcurrencyTicket,
        first_event: StreamEvent,
        rest_iter: AsyncIterator[StreamEvent],
        start_time: float,
    ) -> None:
        self._dispatcher = dispatcher
        self.request_id = request_id
        self.auth = auth
        self.protocol = protocol
        self.public_model = public_model
        self.upstream_model = upstream_model
        self.runtime = runtime
        self.account = account
        self.route_is_free = route_is_free
        self.pricing = pricing
        self.ticket = ticket
        self._first_event = first_event
        self._rest_iter = rest_iter
        self._start_time = start_time
        self._first_token_time: float | None = (
            time.monotonic()
            if (first_event.content or first_event.reasoning_content or first_event.tool_calls)
            else None
        )
        self._usage = first_event.usage or UsageData()
        self._status_code = 200
        self._error_code: str | None = None
        self._error_msg: str | None = None
        self._closed = False

    async def iter_events(self) -> AsyncIterator[StreamEvent]:
        try:
            yield self._first_event
            if self._first_event.kind == StreamEventKind.DONE:
                return
            async for ev in self._rest_iter:
                if ev.usage is not None:
                    self._usage = ev.usage
                if self._first_token_time is None and (
                    ev.content or ev.reasoning_content or ev.tool_calls
                ):
                    self._first_token_time = time.monotonic()
                if ev.kind == StreamEventKind.ERROR and ev.error is not None:
                    self._status_code = ev.error.http_status
                    self._error_code = ev.error.upstream_code or ev.error.kind.value
                    self._error_msg = ev.error.message
                    yield ev
                    return
                yield ev
                if ev.kind == StreamEventKind.DONE:
                    return
        except anyio.get_cancelled_exc_class():
            if self.ticket.cancelled_by_operator:
                self._status_code = 409
                self._error_code = "request_cancelled"
                self._error_msg = "Request cancelled by operator"
                yield StreamEvent(
                    kind=StreamEventKind.ERROR,
                    error=UpstreamError(
                        UpstreamErrorKind.CANCELLED,
                        "Request cancelled by operator",
                        http_status=409,
                        upstream_code="request_cancelled",
                    ),
                )
            else:
                self._status_code = 499
                self._error_code = "client_disconnected"
        except UpstreamError as exc:
            self._status_code = exc.http_status
            self._error_code = exc.upstream_code or exc.kind.value
            self._error_msg = exc.message
            await self._dispatcher.pool.apply_error(
                self.account, exc, model_id=self.upstream_model
            )
            yield StreamEvent(kind=StreamEventKind.ERROR, error=exc)
        except Exception as exc:
            self._status_code = 502
            self._error_code = "stream_error"
            self._error_msg = str(exc)
            yield StreamEvent(
                kind=StreamEventKind.ERROR,
                error=UpstreamError(UpstreamErrorKind.SERVER, str(exc), http_status=502),
            )

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with anyio.CancelScope(shield=True):
            try:
                aclose = getattr(self._rest_iter, "aclose", None)
                if aclose is not None:
                    await aclose()
            except Exception:
                pass
            await self._dispatcher.concurrency.release(self.ticket)
            self.runtime.exit()

            end_time = time.monotonic()
            total_ms = int((end_time - self._start_time) * 1000)
            ttft_ms = (
                int((self._first_token_time - self._start_time) * 1000)
                if self._first_token_time is not None
                else None
            )
            gen_s = (end_time - self._first_token_time) if self._first_token_time else 0.0
            tps = (
                round(self._usage.completion_tokens / gen_s, 2)
                if gen_s > 0.05 and self._usage.completion_tokens > 0
                else None
            )
            multiplier = self.auth.group.multiplier if self.auth.group else 1.0
            cost_micro, official_rmb = compute_cost(
                prompt_tokens=self._usage.prompt_tokens,
                cached_tokens=self._usage.cached_tokens,
                completion_tokens=self._usage.completion_tokens,
                pricing=self.pricing,
                group_multiplier=multiplier,
                is_free_model=self.route_is_free,
            )
            if self._status_code == 200:
                self._dispatcher.pool.record_success(
                    self.account.id, self.runtime.manifest.id, self.account.region
                )
            try:
                await self._dispatcher.billing.settle_request(
                    request_id=self.request_id,
                    user_id=self.auth.user.id if self.auth.user else None,
                    token_id=self.auth.token.id if self.auth.token else None,
                    plugin_id=self.runtime.manifest.id,
                    account_id=self.account.id,
                    protocol=self.protocol,
                    public_model=self.public_model,
                    upstream_model=self.upstream_model,
                    status_code=self._status_code,
                    ttft_ms=ttft_ms,
                    total_ms=total_ms,
                    tps=tps,
                    prompt_tokens=self._usage.prompt_tokens,
                    cached_tokens=self._usage.cached_tokens,
                    cache_creation_tokens=self._usage.cache_creation_tokens,
                    completion_tokens=self._usage.completion_tokens,
                    reasoning_tokens=self._usage.reasoning_tokens,
                    cost_micro=cost_micro,
                    official_cost_rmb=official_rmb,
                    upstream_credits=self._usage.credits,
                    error_code=self._error_code,
                    error_message=self._error_msg,
                    client_ip=self.auth.client_ip,
                )
            except Exception as exc:
                logger.warning("Failed to settle request log: %s", exc)
            self._dispatcher.metrics.record_request(
                plugin=self.runtime.manifest.id,
                model=self.public_model,
                protocol=self.protocol,
                status_code=self._status_code,
                total_ms=total_ms,
                ttft_ms=ttft_ms,
                prompt_tokens=self._usage.prompt_tokens,
                cached_tokens=self._usage.cached_tokens,
                completion_tokens=self._usage.completion_tokens,
                reasoning_tokens=self._usage.reasoning_tokens,
            )


class GatewayDispatcher:
    """Central multi-protocol, multi-plugin, multi-account inference router."""

    def __init__(
        self,
        *,
        db: Database,
        registry: PluginRegistry,
        pool: AccountPool,
        concurrency: ConcurrencyManager,
        sticky: StickyRouter,
        billing: BillingService,
        metrics: MetricsRegistry,
        catalog_lookup=None,
    ) -> None:
        self.db = db
        self.registry = registry
        self.pool = pool
        self.concurrency = concurrency
        self.sticky = sticky
        self.billing = billing
        self.metrics = metrics
        self.catalog_lookup = catalog_lookup

    async def authenticate_api_request(
        self, request: Request, *, allow_x_api_key: bool = False
    ) -> AuthContext | JSONResponse:
        raw_key = ""
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            raw_key = auth_header[7:].strip()
        if not raw_key and allow_x_api_key:
            raw_key = request.headers.get("x-api-key", "").strip()
        if not raw_key:
            return error_response(401, "Missing API key", error_type="authentication_error")

        client_ip = request.client.host if request.client else ""
        key_hash = hash_api_key(raw_key)
        async with self.db.session() as session:
            tok = (
                await session.execute(select(ApiToken).where(ApiToken.key_hash == key_hash))
            ).scalar_one_or_none()
            if tok is None:
                return error_response(401, "Invalid API key", error_type="authentication_error")
            if tok.status != "active":
                return error_response(401, f"API key is {tok.status}", error_type="authentication_error")
            if tok.expires_at is not None:
                exp = tok.expires_at
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if exp < datetime.now(timezone.utc):
                    return error_response(401, "API key expired", error_type="authentication_error")
            if tok.allowed_ips and client_ip and client_ip not in tok.allowed_ips:
                return error_response(403, "Client IP not allowed for this API key", error_type="permission_error")
            if tok.quota_limit_micro is not None and tok.used_quota_micro >= tok.quota_limit_micro:
                return error_response(429, "API key quota exhausted", error_type="insufficient_quota")
            if not self.billing.rpm.allow(tok.id, tok.rpm_limit):
                return error_response(429, "API key RPM rate limit exceeded", error_type="rate_limit_error")

            user = await session.get(User, tok.user_id)
            if user is None or user.status != "active":
                return error_response(401, "Owner account disabled", error_type="authentication_error")

            gid = tok.group_id or user.group_id
            group = await session.get(UserGroup, gid) if gid else None

        return AuthContext(user=user, token=tok, group=group, client_ip=client_ip)

    def _check_model_permission(self, auth: AuthContext, model_id: str, plugin_id: str) -> str | None:
        if auth.token and auth.token.allowed_models is not None:
            if model_id not in auth.token.allowed_models and f"{plugin_id}/{model_id}" not in auth.token.allowed_models:
                return f"API key is not permitted to access model '{model_id}'"
        if auth.group:
            if auth.group.allowed_plugins is not None and plugin_id not in auth.group.allowed_plugins:
                return f"Group '{auth.group.name}' cannot access plugin '{plugin_id}'"
            if auth.group.allowed_models is not None:
                if model_id not in auth.group.allowed_models and f"{plugin_id}/{model_id}" not in auth.group.allowed_models:
                    return f"Group '{auth.group.name}' cannot access model '{model_id}'"
        return None

    async def _get_global_concurrency_limit(self) -> int:
        async with self.db.session() as session:
            row = await session.get(SystemSetting, "global_concurrency_limit")
            if row and isinstance(row.value_json, int):
                return max(0, row.value_json)
        return 0

    async def resolve_routes(self, model_id: str) -> list[RouteTarget]:
        targets: list[RouteTarget] = []
        async with self.db.session() as session:
            rows = (
                await session.execute(
                    select(ModelRoute)
                    .where(ModelRoute.public_model_id == model_id, ModelRoute.enabled.is_(True))
                    .order_by(ModelRoute.priority.desc())
                )
            ).scalars().all()
        for r in rows:
            rt = self.registry.get(r.plugin_id)
            if rt is None or rt.status != "active" or rt.draining:
                continue
            targets.append(
                RouteTarget(
                    public_model=r.public_model_id,
                    runtime=rt,
                    upstream_model=r.upstream_model_id,
                    region=r.region or "default",
                    priority=r.priority,
                    weight=max(1, r.weight),
                    is_free_model=r.is_free_model,
                    dispatch_mode=r.dispatch_mode,
                    pricing=dict(r.pricing_json) if isinstance(r.pricing_json, dict) else {},
                )
            )
        if targets:
            # Shuffle within identical priority groups using weighted order
            grouped: dict[int, list[RouteTarget]] = {}
            for t in targets:
                grouped.setdefault(t.priority, []).append(t)
            ordered: list[RouteTarget] = []
            for prio in sorted(grouped.keys(), reverse=True):
                bucket = grouped[prio]
                if len(bucket) > 1:
                    bucket = sorted(bucket, key=lambda item: random.random() ** (1.0 / item.weight), reverse=True)
                ordered.extend(bucket)
            return ordered

        # Direct plugin prefix routing: `<plugin_id>/<model>` or alias resolution
        if "/" in model_id:
            prefix, rest = model_id.split("/", 1)
            rt = self.registry.get(prefix)
            if rt is not None and rt.status == "active" and not rt.draining:
                resolved = rt.instance.resolve_model_alias(model_id) or rt.instance.resolve_model_alias(rest)
                up_model, region = resolved if resolved else (rest, "default")
                return [
                    RouteTarget(
                        public_model=model_id,
                        runtime=rt,
                        upstream_model=up_model,
                        region=region or "default",
                        priority=10,
                        weight=10,
                        is_free_model=rt.instance.is_free_model(up_model),
                        dispatch_mode=None,
                        pricing=rt.instance.get_pricing_defaults().get(up_model, {}),
                    )
                ]

        # Ask every active plugin if it recognizes this alias
        for rt in self.registry.active():
            resolved = rt.instance.resolve_model_alias(model_id)
            if resolved:
                up_model, region = resolved
                return [
                    RouteTarget(
                        public_model=model_id,
                        runtime=rt,
                        upstream_model=up_model,
                        region=region or "default",
                        priority=10,
                        weight=10,
                        is_free_model=rt.instance.is_free_model(up_model),
                        dispatch_mode=None,
                        pricing=rt.instance.get_pricing_defaults().get(up_model, {}),
                    )
                ]
        return []

    async def _get_fallback_models(self, model_id: str) -> tuple[list[str], list[str]]:
        async with self.db.session() as session:
            chain = (
                await session.execute(
                    select(ModelFallbackChain).where(
                        ModelFallbackChain.source_model == model_id,
                        ModelFallbackChain.enabled.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if chain is None or not isinstance(chain.fallback_models, list):
                return [], []
            triggers = chain.trigger_on_status if isinstance(chain.trigger_on_status, list) else ["5xx", "429", "no_account"]
            return [str(m) for m in chain.fallback_models if m], [str(t) for t in triggers]

    async def open_stream(
        self,
        *,
        request: Request,
        auth: AuthContext,
        req: CanonicalChatRequest,
        protocol: str,
        pinned_plugin_id: str | None = None,
        pinned_account_id: str | None = None,
        skip_billing_check: bool = False,
    ) -> OpenedStream | JSONResponse:
        request_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex
        start_time = time.monotonic()

        # Model fallback loop (with cycle guard)
        queue: list[str] = [req.model]
        visited: set[str] = set()
        last_error: JSONResponse | None = None

        while queue:
            current_model = queue.pop(0)
            if current_model in visited:
                continue
            visited.add(current_model)

            result = await self._open_single_model(
                request=request,
                request_id=request_id,
                start_time=start_time,
                auth=auth,
                req=req.model_copy(update={"model": current_model}),
                protocol=protocol,
                pinned_plugin_id=pinned_plugin_id,
                pinned_account_id=pinned_account_id,
                skip_billing_check=skip_billing_check,
            )
            if isinstance(result, OpenedStream):
                return result
            last_error = result

            # Never cascade fallbacks on pinned single-account calls
            if pinned_account_id:
                return last_error
            fallbacks, triggers = await self._get_fallback_models(current_model)
            if fallbacks and _match_status_trigger(result.status_code, triggers):
                for fb in fallbacks:
                    if fb not in visited:
                        queue.append(fb)
                continue
            return last_error

        return last_error or error_response(503, "No available upstream route", code="no_route")

    async def _open_single_model(
        self,
        *,
        request: Request,
        request_id: str,
        start_time: float,
        auth: AuthContext,
        req: CanonicalChatRequest,
        protocol: str,
        pinned_plugin_id: str | None,
        pinned_account_id: str | None,
        skip_billing_check: bool,
    ) -> OpenedStream | JSONResponse:
        if pinned_account_id:
            pinned_res = await self._resolve_pinned_target(pinned_plugin_id, pinned_account_id, req.model)
            if isinstance(pinned_res, JSONResponse):
                return pinned_res
            targets, resolved_pinned_id = pinned_res
        else:
            resolved_pinned_id = None
            targets = await self.resolve_routes(req.model)
            if not targets:
                return error_response(
                    404,
                    f"Model '{req.model}' not found or no active plugin route",
                    error_type="not_found_error",
                    code="model_not_found",
                )

        # Balance check (skip when group multiplier == 0 or all routes are free)
        multiplier = auth.group.multiplier if auth.group else 1.0
        any_free = any(t.is_free_model for t in targets)
        if not skip_billing_check and multiplier > 0 and not any_free and auth.user.quota_micro <= 0:
            return error_response(
                402,
                "Insufficient user quota balance",
                error_type="insufficient_quota",
                code="insufficient_quota",
            )

        global_limit = await self._get_global_concurrency_limit()
        ticket = ConcurrencyTicket()
        if not await self.concurrency.try_admit_global(ticket, global_limit):
            return error_response(
                429,
                "Gateway global concurrency limit reached",
                error_type="rate_limit_error",
                code="concurrency_limit",
            )

        last_err: UpstreamError | None = None
        session_backoff: dict[str, float] = {}
        try:
            for target in targets:
                perm_err = self._check_model_permission(auth, req.model, target.runtime.manifest.id)
                if perm_err:
                    return error_response(403, perm_err, error_type="permission_error")

                if not target.runtime.enter():
                    continue

                keep_runtime = False
                try:
                    plugin = target.runtime.instance
                    allow_failover = plugin.allow_cross_account_failover() and not pinned_account_id
                    if resolved_pinned_id:
                        acc = await self.pool.load_account_context(resolved_pinned_id)
                        if acc is None:
                            return error_response(404, "Pinned account not found", error_type="not_found_error")
                        if acc.reauth_required:
                            return error_response(
                                503,
                                "Pinned account requires reauthorization",
                                error_type="service_unavailable",
                                code="account_reauth_required",
                            )
                        candidates = [acc]
                    else:
                        sticky_id = self.sticky.get(req.session_key)
                        candidates = await self.pool.pick_candidates(
                            plugin,
                            model_id=target.upstream_model,
                            region=target.region,
                            strategy=target.dispatch_mode,
                            is_free_model=target.is_free_model,
                            sticky_account_id=sticky_id,
                        )

                    if not candidates:
                        last_err = UpstreamError(
                            UpstreamErrorKind.HARD_CREDIT,
                            f"No eligible accounts for plugin '{target.runtime.manifest.id}'",
                            http_status=503,
                            upstream_code="no_available_account",
                        )
                        continue

                    candidates = plugin.rank_accounts(candidates, req)
                    if not candidates:
                        last_err = UpstreamError(
                            UpstreamErrorKind.HARD_CREDIT,
                            f"No eligible accounts for plugin '{target.runtime.manifest.id}'",
                            http_status=503,
                            upstream_code="no_available_account",
                        )
                        continue

                    max_tries = len(candidates) if allow_failover else 1
                    idx = 0
                    auth_retried_ids: set[str] = set()
                    concurrency_rejected = False
                    rejected_policy = None
                    rejected_bucket = None
                    while idx < len(candidates) and (idx < max_tries or len(auth_retried_ids) > 0):
                        acc = candidates[idx]
                        idx += 1

                        # Skip account if in per-request backoff
                        if acc.id in session_backoff and time.monotonic() < session_backoff[acc.id]:
                            continue

                        # Declarative multi-bucket concurrency lease
                        conc_policy = plugin.get_concurrency_policy(acc, req)
                        bucket_pairs = [(b.key, b.limit) for b in conc_policy.buckets]
                        bucket_map = {b.key: b for b in conc_policy.buckets}
                        bound, failed_key = await self.concurrency.try_acquire_buckets(
                            ticket,
                            plugin_id=target.runtime.manifest.id,
                            account_id=acc.id,
                            buckets=bucket_pairs,
                        )
                        if not bound:
                            should_wait = conc_policy.on_saturated == "wait" and (
                                not allow_failover or len(candidates) == 1
                            )
                            if should_wait:
                                woken = await self.concurrency.wait_for_slot(
                                    timeout=conc_policy.wait_timeout,
                                    is_disconnected=request.is_disconnected,
                                )
                                if not woken:
                                    return error_response(
                                        conc_policy.reject_status,
                                        "Timed out waiting for account concurrency slot",
                                        error_type="rate_limit_error",
                                        code="queue_timeout",
                                    )
                                bound, failed_key = await self.concurrency.try_acquire_buckets(
                                    ticket,
                                    plugin_id=target.runtime.manifest.id,
                                    account_id=acc.id,
                                    buckets=bucket_pairs,
                                )
                            if not bound:
                                concurrency_rejected = True
                                rejected_policy = conc_policy
                                rejected_bucket = bucket_map.get(failed_key) if failed_key else None
                                continue

                        # Proactive token refresh if near expiry
                        policy = plugin.get_refresh_policy()
                        if plugin.account_needs_refresh(acc, policy.skew_seconds):
                            ref = await self.pool.refresh_coordinator.refresh(
                                plugin,
                                acc.id,
                                force=False,
                                observed_generation=acc.cred_generation,
                            )
                            if ref.updated:
                                reloaded = await self.pool.load_account_context(acc.id)
                                if reloaded is not None:
                                    acc = reloaded

                        # Execute upstream with pre-commit first-event peek inside CancelScope
                        stream_iter: AsyncIterator[StreamEvent] | None = None
                        try:
                            prepared_req = req.model_copy(update={"model": target.upstream_model})
                            descriptor = None
                            if self.catalog_lookup is not None:
                                try:
                                    catalog = await self.catalog_lookup(target.runtime.manifest.id)
                                    descriptor = next(
                                        (
                                            m
                                            for m in catalog
                                            if m.id == target.upstream_model or m.id == req.model
                                        ),
                                        None,
                                    )
                                except Exception:
                                    descriptor = None
                            prepared_req = apply_model_caps(prepared_req, descriptor)
                            prepared = await plugin.prepare_request(acc, prepared_req)
                            stream_iter = plugin.stream_chat(acc, prepared)
                            first_ev = await stream_iter.__anext__()

                            # Check embedded first-frame error before committing HTTP 200!
                            if first_ev.kind == StreamEventKind.ERROR and first_ev.error is not None:
                                raise first_ev.error

                            if req.session_key:
                                self.sticky.bind(req.session_key, acc.id)
                            keep_runtime = True
                            return OpenedStream(
                                dispatcher=self,
                                request_id=request_id,
                                auth=auth,
                                protocol=protocol,
                                public_model=req.model,
                                upstream_model=target.upstream_model,
                                runtime=target.runtime,
                                account=acc,
                                route_is_free=target.is_free_model,
                                pricing=target.pricing,
                                ticket=ticket,
                                first_event=first_ev,
                                rest_iter=stream_iter,
                                start_time=start_time,
                            )
                        except StopAsyncIteration:
                            last_err = UpstreamError(
                                UpstreamErrorKind.SERVER,
                                "Upstream returned an empty stream",
                                http_status=502,
                                upstream_code="empty_stream",
                            )
                            await self.pool.apply_error(acc, last_err, model_id=target.upstream_model)
                        except UpstreamError as err:
                            last_err = err
                            if stream_iter is not None:
                                try:
                                    await stream_iter.aclose()
                                except Exception:
                                    pass
                            # Raw passthrough returns immediately without cooling down the account
                            if err.raw_passthrough and err.raw_body is not None:
                                await self.concurrency.release(ticket)
                                target.runtime.exit()

                                return JSONResponse(
                                    status_code=err.http_status,
                                    content=_safe_json_or_error(err.raw_body, err.message),
                                )
                            # Retryable same-account backoff (also honors legacy SESSION_LIMIT kind)
                            if err.retry_action == "backoff_same_account" or (
                                err.retry_action == "default"
                                and err.kind == UpstreamErrorKind.SESSION_LIMIT
                            ):
                                await self.concurrency.unbind_account(ticket)
                                delay = (
                                    err.backoff_seconds
                                    if err.backoff_seconds is not None
                                    else min(2.0 * (1.5 ** len(session_backoff)), 30.0)
                                )
                                session_backoff[acc.id] = time.monotonic() + delay * random.uniform(0.8, 1.2)
                                if await request.is_disconnected():
                                    return error_response(499, "Client disconnected", code="client_disconnected")
                                if idx >= len(candidates):
                                    await asyncio.sleep(min(delay, 2.0))
                                    idx = 0
                                continue
                            # Explicit abort directive stops failover immediately
                            if err.retry_action == "abort":
                                if not err.skip_cooldown:
                                    await self.pool.apply_error(acc, err, model_id=target.upstream_model)
                                allow_failover = False
                                break
                            # One-shot auth refresh retry before failing over
                            if (
                                err.kind == UpstreamErrorKind.AUTH
                                and acc.id not in auth_retried_ids
                            ):
                                auth_retried_ids.add(acc.id)
                                ref = await self.pool.refresh_coordinator.refresh(
                                    plugin,
                                    acc.id,
                                    force=True,
                                    observed_generation=acc.cred_generation,
                                )
                                if ref.updated:
                                    reloaded = await self.pool.load_account_context(acc.id)
                                    if reloaded is not None:
                                        candidates.insert(idx, reloaded)
                                        continue
                            if not err.skip_cooldown:
                                await self.pool.apply_error(acc, err, model_id=target.upstream_model)
                            self.sticky.unbind(req.session_key, acc.id)
                        except Exception as exc:
                            last_err = UpstreamError(
                                UpstreamErrorKind.SERVER,
                                str(exc),
                                http_status=502,
                                upstream_code="upstream_exception",
                            )
                            if stream_iter is not None:
                                try:
                                    await stream_iter.aclose()
                                except Exception:
                                    pass
                            await self.pool.apply_error(acc, last_err, model_id=target.upstream_model)
                        finally:
                            if not keep_runtime:
                                await self.concurrency.unbind_account(ticket)
                        if not allow_failover:
                            break

                    if (
                        last_err is None or last_err.upstream_code == "no_available_account"
                    ) and concurrency_rejected:
                        suffix = (
                            f" (limit={rejected_bucket.limit})"
                            if (rejected_bucket and rejected_bucket.limit > 0)
                            else ""
                        )
                        label = (
                            (rejected_bucket.label or rejected_bucket.key)
                            if rejected_bucket
                            else "并发数"
                        )
                        base_msg = (
                            rejected_policy.reject_message
                            if rejected_policy
                            else "并发数超限"
                        )
                        msg = f"{base_msg}: {label}已达上限{suffix}"
                        status = rejected_policy.reject_status if rejected_policy else 429
                        last_err = UpstreamError(
                            UpstreamErrorKind.SOFT_RATE,
                            msg,
                            http_status=status,
                            upstream_code="concurrency_limit",
                            error_type="rate_limit_error",
                        )
                finally:
                    if not keep_runtime:
                        target.runtime.exit()

            # All targets exhausted
            if last_err is not None:
                return error_response(
                    last_err.http_status,
                    last_err.message,
                    error_type=last_err.error_type,
                    code=last_err.upstream_code or last_err.kind.value,
                )
            return error_response(503, "No eligible upstream accounts available", code="no_available_account")
        finally:
            if not ticket.account_held:
                await self.concurrency.release(ticket)

    async def _resolve_pinned_target(
        self, plugin_id: str | None, account_id: str, model_id: str
    ) -> tuple[list[RouteTarget], str] | JSONResponse:
        acc = await self.pool.store.get(account_id, plugin_id=plugin_id)
        if acc is None:
            # Try matching external_uid (for /v1/a/{uid}/* compatibility)
            acc = await self.pool.store.find_by_external_uid(plugin_id, account_id)
        if acc is None:
            return error_response(404, f"Account '{account_id}' not found", error_type="not_found_error")
        if plugin_id and acc.plugin_id != plugin_id:
            return error_response(404, "Account does not belong to specified plugin", error_type="not_found_error")

        rt = self.registry.get(acc.plugin_id)
        if rt is None or rt.status != "active":
            return error_response(503, f"Plugin '{acc.plugin_id}' is not active")

        resolved = rt.instance.resolve_model_alias(model_id)
        up_model, _ = resolved if resolved else (model_id, acc.region)
        return (
            [
                RouteTarget(
                    public_model=model_id,
                    runtime=rt,
                    upstream_model=up_model,
                    region=acc.region,
                    priority=100,
                    weight=1,
                    is_free_model=rt.instance.is_free_model(up_model),
                    dispatch_mode="single_affinity",
                    pricing=rt.instance.get_pricing_defaults().get(up_model, {}),
                )
            ],
            acc.id,
        )


def _safe_json_or_error(raw: bytes, fallback_msg: str) -> dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8", errors="replace"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"error": {"message": fallback_msg, "type": "invalid_request_error"}}
