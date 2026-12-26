"""Dashboard KPIs, time-series trends, model breakdown, and request logs."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from sqlalchemy import desc, func, select

from ..db.models import PluginRecord, RequestLog, User
from ..kernel.model_icons import resolve_icon_key
from ..security.rbac import require_user

router = APIRouter(prefix="/api", tags=["logs-stats"])


@router.get("/dashboard/overview")
async def dashboard_overview(
    request: Request,
    hours: int = 24,
    user: User = Depends(require_user),
):
    kernel = request.app.state.kernel
    since = datetime.now(timezone.utc) - timedelta(hours=max(1, min(hours, 24 * 30)))
    is_admin = user.role in ("admin", "root")

    async with kernel.db.session() as session:
        stmt = select(RequestLog).where(RequestLog.created_at >= since)
        if not is_admin:
            stmt = stmt.where(RequestLog.user_id == user.id)
        rows = (await session.execute(stmt)).scalars().all()

        total_accounts = 0
        healthy_accounts = 0
        active_plugins = 0
        if is_admin:
            active_plugins = (
                await session.execute(
                    select(func.count(PluginRecord.id)).where(PluginRecord.enabled.is_(True))
                )
            ).scalar() or 0

    if is_admin:
        counts_map = await kernel.account_store.counts_by_plugin()
        total_accounts = sum(info["total"] for info in counts_map.values())
        healthy_accounts = sum(info["healthy"] for info in counts_map.values())

    req_count = len(rows)
    ok_count = sum(1 for r in rows if 200 <= r.status_code < 400)
    prompt_sum = sum(r.prompt_tokens for r in rows)
    cached_sum = sum(r.cached_tokens for r in rows)
    cache_write_sum = sum(getattr(r, "cache_creation_tokens", 0) or 0 for r in rows)
    comp_sum = sum(r.completion_tokens for r in rows)
    cost_sum = sum(r.cost_micro for r in rows)
    rmb_sum = sum(r.official_cost_rmb for r in rows)
    ttfts = [r.ttft_ms for r in rows if r.ttft_ms is not None]
    tpss = [r.tps for r in rows if r.tps is not None]

    # Hourly buckets for trend chart
    buckets: dict[str, dict[str, Any]] = {}
    for r in rows:
        label = r.created_at.strftime("%m-%d %H:00")
        b = buckets.setdefault(
            label,
            {"time": label, "requests": 0, "tokens": 0, "cost_usd": 0.0, "errors": 0},
        )
        b["requests"] += 1
        b["tokens"] += r.prompt_tokens + r.completion_tokens
        b["cost_usd"] = round(b["cost_usd"] + r.cost_micro / 1_000_000.0, 6)
        if r.status_code >= 400:
            b["errors"] += 1

    # Per-model breakdown
    by_model: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "model": "",
            "requests": 0,
            "tokens": 0,
            "cost_micro": 0,
            "official_rmb": 0.0,
            "cached_tokens": 0,
            "credits": 0.0,
        }
    )
    for r in rows:
        m = by_model[r.public_model or r.upstream_model]
        m["model"] = r.public_model or r.upstream_model
        m["requests"] += 1
        m["tokens"] += r.prompt_tokens + r.completion_tokens
        m["cost_micro"] += r.cost_micro
        m["official_rmb"] = round(m["official_rmb"] + r.official_cost_rmb, 4)
        m["cached_tokens"] = int(m.get("cached_tokens") or 0) + int(r.cached_tokens or 0)
        m["credits"] = round(float(m.get("credits") or 0.0) + float(r.upstream_credits or 0.0), 6)

    return {
        "kpis": {
            "requests": req_count,
            "success_rate": round(ok_count / req_count * 100, 1) if req_count else 100.0,
            "prompt_tokens": prompt_sum,
            "cached_tokens": cached_sum,
            "cache_creation_tokens": cache_write_sum,
            "completion_tokens": comp_sum,
            "total_tokens": prompt_sum + comp_sum,
            "cache_hit_rate": round(min(100.0, cached_sum / prompt_sum * 100), 1) if prompt_sum else 0.0,
            "cost_micro": cost_sum,
            "official_cost_rmb": round(rmb_sum, 4),
            "avg_ttft_ms": int(sum(ttfts) / len(ttfts)) if ttfts else None,
            "avg_tps": round(sum(tpss) / len(tpss), 1) if tpss else None,
            "total_accounts": total_accounts,
            "healthy_accounts": healthy_accounts,
            "active_plugins": active_plugins,
        },
        "trend": [buckets[k] for k in sorted(buckets.keys())],
        "models": [
            {
                **item,
                "icon_key": resolve_icon_key(item["model"]),
                "icon_url": (
                    f"/api/models/icon?model={quote(item['model'], safe='')}&v=color"
                    if resolve_icon_key(item["model"])
                    else None
                ),
            }
            for item in sorted(by_model.values(), key=lambda x: x["requests"], reverse=True)[:10]
        ],
        "concurrency": kernel.concurrency.snapshot() if is_admin else None,
    }


@router.get("/logs")
async def list_logs(
    request: Request,
    page: int = 1,
    page_size: int = 50,
    plugin_id: str | None = None,
    model: str | None = None,
    protocol: str | None = None,
    status: str | None = None,
    user: User = Depends(require_user),
):
    kernel = request.app.state.kernel
    is_admin = user.role in ("admin", "root")
    page = max(1, page)
    page_size = max(1, min(page_size, 200))

    async with kernel.db.session() as session:
        stmt = select(RequestLog)
        count_stmt = select(func.count(RequestLog.id))
        if not is_admin:
            stmt = stmt.where(RequestLog.user_id == user.id)
            count_stmt = count_stmt.where(RequestLog.user_id == user.id)
        if plugin_id:
            stmt = stmt.where(RequestLog.plugin_id == plugin_id)
            count_stmt = count_stmt.where(RequestLog.plugin_id == plugin_id)
        if model:
            stmt = stmt.where(RequestLog.public_model.contains(model))
            count_stmt = count_stmt.where(RequestLog.public_model.contains(model))
        if protocol:
            stmt = stmt.where(RequestLog.protocol == protocol)
            count_stmt = count_stmt.where(RequestLog.protocol == protocol)
        if status == "error":
            stmt = stmt.where(RequestLog.status_code >= 400)
            count_stmt = count_stmt.where(RequestLog.status_code >= 400)
        elif status == "ok":
            stmt = stmt.where(RequestLog.status_code < 400)
            count_stmt = count_stmt.where(RequestLog.status_code < 400)

        total = (await session.execute(count_stmt)).scalar() or 0
        rows = (
            await session.execute(
                stmt.order_by(desc(RequestLog.id))
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": r.id,
                "request_id": r.request_id,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "user_id": r.user_id,
                "token_id": r.token_id,
                "plugin_id": r.plugin_id,
                "account_id": r.account_id,
                "protocol": r.protocol,
                "public_model": r.public_model,
                "upstream_model": r.upstream_model,
                "status_code": r.status_code,
                "ttft_ms": r.ttft_ms,
                "total_ms": r.total_ms,
                "tps": r.tps,
                "prompt_tokens": r.prompt_tokens,
                "cached_tokens": r.cached_tokens,
                "cache_creation_tokens": getattr(r, "cache_creation_tokens", 0) or 0,
                "completion_tokens": r.completion_tokens,
                "reasoning_tokens": r.reasoning_tokens,
                "cost_micro": r.cost_micro,
                "official_cost_rmb": r.official_cost_rmb,
                "upstream_credits": r.upstream_credits,
                "error_code": r.error_code,
                "error_message": r.error_message,
                "client_ip": r.client_ip,
            }
            for r in rows
        ],
    }
