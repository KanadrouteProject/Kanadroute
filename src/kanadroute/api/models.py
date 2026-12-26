"""Model Square, usage leaderboard, model icons, and routing CRUD."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select

from ..db.models import ModelFallbackChain, ModelRoute, RequestLog, User, UserGroup
from ..kernel.model_icons import get_or_fetch_icon, resolve_icon_key
from ..security.rbac import require_admin, require_user

router = APIRouter(prefix="/api", tags=["models"])

_LEADERBOARD_SORTS = {
    "requests": "requests",
    "tokens": "total_tokens",
    "credits": "credits",
    "cache": "cached_tokens",
}


def _icon_fields(model_id: str) -> dict[str, Any]:
    key = resolve_icon_key(model_id)
    url = f"/api/models/icon?model={quote(model_id, safe='')}&v=color" if key else None
    return {"icon_key": key, "icon_url": url}


class ModelRouteBody(BaseModel):
    public_model_id: str
    plugin_id: str
    upstream_model_id: str
    region: str = "default"
    priority: int = 10
    weight: int = Field(default=10, ge=1)
    enabled: bool = True
    is_free_model: bool = False
    dispatch_mode: str | None = None
    allowed_groups: list[str] | None = None
    pricing_json: dict[str, Any] = {}


class FallbackChainBody(BaseModel):
    source_model: str
    fallback_models: list[str]
    enabled: bool = True
    trigger_on_status: list[str] = Field(default_factory=lambda: ["5xx", "429", "no_account"])


class ModelSyncConfigBody(BaseModel):
    enabled: bool = True
    interval_minutes: int = Field(default=30, ge=1, le=1440)
    on_startup: bool = True
    prune_stale: bool = True


@router.get("/models")
async def model_square(request: Request, refresh: bool = False, user: User = Depends(require_user)):
    kernel = request.app.state.kernel
    if refresh:
        try:
            await kernel.sync_plugin_models(force=True, trigger="manual")
        except Exception:
            pass
    async with kernel.db.session() as session:
        group = await session.get(UserGroup, user.group_id) if user.group_id else None
        routes = (
            await session.execute(select(ModelRoute).where(ModelRoute.enabled.is_(True)))
        ).scalars().all()

    multiplier = group.multiplier if group else 1.0
    allowed_plugins = (
        set(group.allowed_plugins)
        if group and group.allowed_plugins is not None
        else None
    )
    allowed_models = (
        set(group.allowed_models)
        if group and group.allowed_models is not None
        else None
    )

    # Build enriched descriptor index from live plugins
    meta_map: dict[tuple[str, str], dict[str, Any]] = {}
    for rt in kernel.registry.active():
        if allowed_plugins is not None and rt.manifest.id not in allowed_plugins:
            continue
        for m in await kernel.fetch_plugin_models(rt.manifest.id, force=refresh):
            meta_map[(rt.manifest.id, m.id)] = m.model_dump(mode="json")

    items: list[dict[str, Any]] = []
    seen_pub: set[str] = set()
    for r in routes:
        if allowed_plugins is not None and r.plugin_id not in allowed_plugins:
            continue
        if allowed_models is not None and r.public_model_id not in allowed_models:
            continue
        if r.public_model_id in seen_pub:
            continue
        seen_pub.add(r.public_model_id)
        m = meta_map.get((r.plugin_id, r.upstream_model_id), {})
        pricing = r.pricing_json if isinstance(r.pricing_json, dict) else {}
        items.append(
            {
                "id": r.public_model_id,
                "display_name": m.get("display_name") or r.public_model_id,
                "plugin_id": r.plugin_id,
                "region": r.region,
                "context_window": m.get("context_window"),
                "max_output_tokens": m.get("max_output_tokens"),
                "supports_tools": m.get("supports_tools", True),
                "supports_reasoning": m.get("supports_reasoning", False),
                "supports_vision": m.get("supports_vision", False),
                "reasoning_efforts": m.get("reasoning_efforts", []),
                "is_free_model": r.is_free_model,
                "pricing": pricing,
                "group_multiplier": multiplier,
                "description": m.get("description", ""),
                "credit_multiplier": m.get("credit_multiplier") if m.get("credit_multiplier") is not None else m.get("price_factor"),
                "price_factor": m.get("price_factor"),
                **_icon_fields(r.public_model_id),
            }
        )

    # Also include live plugin models if not yet synced to DB
    for (pid, mid), m in meta_map.items():
        if mid in seen_pub:
            continue
        if allowed_models is not None and mid not in allowed_models:
            continue
        items.append(
            {
                "id": mid,
                "display_name": m.get("display_name") or mid,
                "plugin_id": pid,
                "region": m.get("region", "default"),
                "context_window": m.get("context_window"),
                "max_output_tokens": m.get("max_output_tokens"),
                "supports_tools": m.get("supports_tools", True),
                "supports_reasoning": m.get("supports_reasoning", False),
                "supports_vision": m.get("supports_vision", False),
                "reasoning_efforts": m.get("reasoning_efforts", []),
                "is_free_model": m.get("is_free_model", False),
                "pricing": {},
                "group_multiplier": multiplier,
                "description": m.get("description", ""),
                "credit_multiplier": m.get("credit_multiplier") if m.get("credit_multiplier") is not None else m.get("price_factor"),
                "price_factor": m.get("price_factor"),
                **_icon_fields(mid),
            }
        )
    items.sort(key=lambda x: x["id"])
    return {
        "models": items,
        "group_multiplier": multiplier,
        "sync": await kernel.get_model_sync_status(),
    }


@router.get("/models/leaderboard")
async def model_leaderboard(
    request: Request,
    hours: int = Query(default=168, ge=0, le=24 * 365),
    sort: str = Query(default="requests"),
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(require_user),
):
    """Aggregate request logs into a model usage leaderboard."""
    kernel = request.app.state.kernel
    sort_key = _LEADERBOARD_SORTS.get(sort, "requests")
    is_admin = user.role in ("admin", "root")
    model_col = func.coalesce(func.nullif(RequestLog.public_model, ""), RequestLog.upstream_model)

    filters = []
    if hours > 0:
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        filters.append(RequestLog.created_at >= since)
    if not is_admin:
        filters.append(RequestLog.user_id == user.id)

    requests_col = func.count(RequestLog.id)
    prompt_col = func.coalesce(func.sum(RequestLog.prompt_tokens), 0)
    completion_col = func.coalesce(func.sum(RequestLog.completion_tokens), 0)
    cached_col = func.coalesce(func.sum(RequestLog.cached_tokens), 0)
    cache_write_col = func.coalesce(func.sum(RequestLog.cache_creation_tokens), 0)
    credits_col = func.coalesce(func.sum(RequestLog.upstream_credits), 0.0)
    tokens_col = prompt_col + completion_col

    stmt = select(
        model_col.label("model"),
        func.max(RequestLog.plugin_id).label("plugin_id"),
        requests_col.label("requests"),
        prompt_col.label("prompt_tokens"),
        completion_col.label("completion_tokens"),
        tokens_col.label("total_tokens"),
        cached_col.label("cached_tokens"),
        cache_write_col.label("cache_creation_tokens"),
        credits_col.label("credits"),
        func.coalesce(func.sum(RequestLog.cost_micro), 0).label("cost_micro"),
        func.sum(case((RequestLog.status_code < 400, 1), else_=0)).label("successes"),
    ).group_by(model_col)
    if filters:
        stmt = stmt.where(*filters)

    async with kernel.db.session() as session:
        rows = (await session.execute(stmt)).all()

    items: list[dict[str, Any]] = []
    totals = {
        "requests": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "cached_tokens": 0,
        "cache_creation_tokens": 0,
        "credits": 0.0,
        "cost_micro": 0,
    }
    for row in rows:
        model_id = str(row.model or "").strip()
        if not model_id:
            continue
        item = {
            "model": model_id,
            "plugin_id": row.plugin_id,
            "requests": int(row.requests or 0),
            "successes": int(row.successes or 0),
            "prompt_tokens": int(row.prompt_tokens or 0),
            "completion_tokens": int(row.completion_tokens or 0),
            "total_tokens": int(row.total_tokens or 0),
            "cached_tokens": int(row.cached_tokens or 0),
            "cache_creation_tokens": int(row.cache_creation_tokens or 0),
            "credits": round(float(row.credits or 0.0), 6),
            "cost_micro": int(row.cost_micro or 0),
            **_icon_fields(model_id),
        }
        items.append(item)
        totals["requests"] += item["requests"]
        totals["prompt_tokens"] += item["prompt_tokens"]
        totals["completion_tokens"] += item["completion_tokens"]
        totals["total_tokens"] += item["total_tokens"]
        totals["cached_tokens"] += item["cached_tokens"]
        totals["cache_creation_tokens"] += item["cache_creation_tokens"]
        totals["credits"] = round(totals["credits"] + item["credits"], 6)
        totals["cost_micro"] += item["cost_micro"]

    items.sort(key=lambda x: (x[sort_key], x["requests"], x["total_tokens"]), reverse=True)
    ranked = []
    for idx, item in enumerate(items[:limit], start=1):
        ranked.append({"rank": idx, **item})

    return {
        "hours": hours,
        "sort": sort if sort in _LEADERBOARD_SORTS else "requests",
        "totals": totals,
        "items": ranked,
    }


@router.get("/models/icon")
async def model_icon(
    request: Request,
    model: str = Query(min_length=1, max_length=200),
    theme: str = Query(default="light"),
    _: User = Depends(require_user),
):
    kernel = request.app.state.kernel
    fetched = await get_or_fetch_icon(kernel.settings.resolved_data_dir(), model, theme=theme)
    if fetched is None:
        raise HTTPException(status_code=404, detail="No remote icon for this model")
    body, media_type = fetched
    return Response(
        content=body,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/admin/models/catalog")
async def admin_model_catalog(
    request: Request,
    refresh: bool = False,
    plugin_id: str | None = None,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    if refresh:
        await kernel.sync_plugin_models(plugin_id=plugin_id, force=True, trigger="manual")

    async with kernel.db.session() as session:
        stmt = select(ModelRoute).where(ModelRoute.enabled.is_(True))
        if plugin_id:
            stmt = stmt.where(ModelRoute.plugin_id == plugin_id)
        routes = (await session.execute(stmt)).scalars().all()

    items: dict[str, dict[str, Any]] = {}
    for rt in kernel.registry.active():
        pid = rt.manifest.id
        if plugin_id and pid != plugin_id:
            continue
        pname = rt.manifest.name
        for m in await kernel.fetch_plugin_models(pid, force=False):
            key = f"{pid}:{m.id}"
            items[key] = {
                "id": m.id,
                "display_name": m.display_name or m.id,
                "plugin_id": pid,
                "plugin_name": pname,
                "region": m.region or "default",
                "context_window": m.context_window,
                "max_output_tokens": m.max_output_tokens,
                "supports_tools": m.supports_tools,
                "supports_reasoning": m.supports_reasoning,
                "supports_vision": m.supports_vision,
                "reasoning_efforts": m.reasoning_efforts,
                "is_free_model": m.is_free_model,
                "description": m.description or "",
                "credit_multiplier": m.credit_multiplier,
                "price_factor": m.price_factor,
                "source": "live",
                **_icon_fields(m.id),
            }

    for r in routes:
        key = f"{r.plugin_id}:{r.public_model_id}"
        if key in items:
            continue
        rt = kernel.registry.get(r.plugin_id)
        items[key] = {
            "id": r.public_model_id,
            "display_name": r.public_model_id,
            "plugin_id": r.plugin_id,
            "plugin_name": rt.manifest.name if rt else r.plugin_id,
            "region": r.region or "default",
            "context_window": None,
            "max_output_tokens": None,
            "supports_tools": True,
            "supports_reasoning": False,
            "supports_vision": False,
            "reasoning_efforts": [],
            "is_free_model": r.is_free_model,
            "description": "",
            "credit_multiplier": None,
            "price_factor": None,
            "source": "route",
            **_icon_fields(r.public_model_id),
        }

    models_list = sorted(items.values(), key=lambda x: (x["plugin_id"], x["id"]))
    return {
        "models": models_list,
        "sync": await kernel.get_model_sync_status(),
    }


@router.put("/admin/models/sync-config")
async def update_model_sync_config(
    body: ModelSyncConfigBody,
    request: Request,
    actor: User = Depends(require_admin),
):
    from ..db.models import AuditLog

    kernel = request.app.state.kernel
    await kernel.set_system_setting("model_sync_enabled", body.enabled)
    await kernel.set_system_setting("model_sync_interval_minutes", body.interval_minutes)
    await kernel.set_system_setting("model_sync_on_startup", body.on_startup)
    await kernel.set_system_setting("model_sync_prune_stale", body.prune_stale)
    status = await kernel.configure_model_sync_schedule()
    async with kernel.db.session() as session:
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="models.sync_config_update",
                target_type="system",
                target_id="model_sync",
                detail_json=body.model_dump(),
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return {"ok": True, "sync": status}


@router.get("/admin/routes")
async def list_routes(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        rows = (
            await session.execute(
                select(ModelRoute).order_by(ModelRoute.public_model_id.asc(), ModelRoute.priority.desc())
            )
        ).scalars().all()
    return {
        "routes": [
            {
                "id": r.id,
                "public_model_id": r.public_model_id,
                "plugin_id": r.plugin_id,
                "upstream_model_id": r.upstream_model_id,
                "region": r.region,
                "priority": r.priority,
                "weight": r.weight,
                "enabled": r.enabled,
                "is_free_model": r.is_free_model,
                "dispatch_mode": r.dispatch_mode,
                "allowed_groups": r.allowed_groups,
                "pricing_json": r.pricing_json,
            }
            for r in rows
        ],
        "sync": await kernel.get_model_sync_status(),
    }


@router.post("/admin/routes/sync")
async def sync_routes(
    request: Request,
    force: bool = True,
    plugin_id: str | None = None,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    res = await kernel.sync_plugin_models(plugin_id=plugin_id, force=force, trigger="manual")
    res["sync"] = await kernel.get_model_sync_status()
    return res


@router.post("/admin/routes")
async def create_route(body: ModelRouteBody, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        route = ModelRoute(**body.model_dump())
        session.add(route)
        await session.commit()
        await session.refresh(route)
    return {"id": route.id}


@router.patch("/admin/routes/{route_id}")
async def update_route(
    route_id: str, body: ModelRouteBody, request: Request, _: User = Depends(require_admin)
):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        route = await session.get(ModelRoute, route_id)
        if route is None:
            raise HTTPException(status_code=404, detail="Route not found")
        for k, v in body.model_dump().items():
            setattr(route, k, v)
        await session.commit()
    return {"ok": True}


@router.delete("/admin/routes/{route_id}")
async def delete_route(route_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        route = await session.get(ModelRoute, route_id)
        if route is None:
            raise HTTPException(status_code=404, detail="Route not found")
        await session.delete(route)
        await session.commit()
    return {"ok": True}


@router.get("/admin/fallback-chains")
async def list_fallback_chains(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        rows = (await session.execute(select(ModelFallbackChain))).scalars().all()
    return {
        "chains": [
            {
                "id": c.id,
                "source_model": c.source_model,
                "fallback_models": c.fallback_models,
                "enabled": c.enabled,
                "trigger_on_status": c.trigger_on_status,
                "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            }
            for c in rows
        ]
    }


@router.post("/admin/fallback-chains")
async def upsert_fallback_chain(
    body: FallbackChainBody, request: Request, _: User = Depends(require_admin)
):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        existing = (
            await session.execute(
                select(ModelFallbackChain).where(ModelFallbackChain.source_model == body.source_model)
            )
        ).scalar_one_or_none()
        if existing is None:
            existing = ModelFallbackChain(**body.model_dump())
            session.add(existing)
        else:
            existing.fallback_models = body.fallback_models
            existing.enabled = body.enabled
            existing.trigger_on_status = body.trigger_on_status
        await session.commit()
        await session.refresh(existing)
    return {"id": existing.id}


@router.delete("/admin/fallback-chains/{chain_id}")
async def delete_fallback_chain(chain_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        row = await session.get(ModelFallbackChain, chain_id)
        if row:
            await session.delete(row)
            await session.commit()
    return {"ok": True}
