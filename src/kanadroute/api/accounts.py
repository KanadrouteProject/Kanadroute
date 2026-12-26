"""Unified upstream account pool API: CRUD, auth flows, import/export, actions, batch tasks, cancel."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from kanadroute_sdk import ImportedAccountBundle
from pydantic import BaseModel

from ..db.models import User
from ..kernel.account_store import StoredAccount
from ..security.rbac import require_admin

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


class ManualStatusBody(BaseModel):
    action: str  # disable | cooldown | restore
    until: datetime | None = None
    reason: str = ""


class AccountPatchBody(BaseModel):
    alias: str | None = None
    enabled: bool | None = None
    checkin_enabled: bool | None = None
    concurrency_limit: int | None = None


class BatchActionBody(BaseModel):
    account_ids: list[str] | None = None
    params: dict[str, Any] = {}


def _account_dto(acc: StoredAccount, kernel) -> dict[str, Any]:
    rt = kernel.pool.runtime_for(acc.id, acc.plugin_id, acc.region)
    now = time.time()
    state = dict(acc.state_json) if isinstance(acc.state_json, dict) else {}
    effective_concurrency_limit = acc.concurrency_limit
    plug_rt = kernel.registry.get(acc.plugin_id)
    if plug_rt is not None and plug_rt.status == "active":
        inst = plug_rt.instance
        ctx = acc.to_context()
        policy = inst.get_concurrency_policy(ctx)
        acc_bucket = next((b for b in policy.buckets if b.key == f"account:{acc.id}"), None)
        if acc_bucket is not None:
            effective_concurrency_limit = int(acc_bucket.limit)
        else:
            effective_concurrency_limit = int(inst.get_account_concurrency_limit(ctx))
    return {
        "id": acc.id,
        "plugin_id": acc.plugin_id,
        "external_uid": acc.external_uid,
        "region": acc.region,
        "alias": acc.alias,
        "kind": acc.kind,
        "device_id": acc.device_id,
        "email": acc.email,
        "status": acc.status,
        "enabled": acc.enabled,
        "manual_disabled": acc.manual_disabled,
        "manual_until": acc.manual_until.isoformat() if acc.manual_until else None,
        "manual_reason": acc.manual_reason,
        "reauth_required": acc.reauth_required,
        "auth_error_code": acc.auth_error_code,
        "auth_error_at": acc.auth_error_at.isoformat() if acc.auth_error_at else None,
        "cred_generation": acc.cred_generation,
        "concurrency_limit": acc.concurrency_limit,
        "effective_concurrency_limit": effective_concurrency_limit,
        "active_requests": kernel.concurrency.active_for_account(acc.id),
        "checkin_enabled": acc.checkin_enabled,
        "cooldown_remaining": rt.cooldown_remaining(now),
        "credits_remaining": state.get("credits_remaining", rt.credits or None),
        "last_checkin": state.get("last_checkin"),
        "last_checkin_at": state.get("last_checkin_at"),
        "last_error": acc.last_error or rt.last_error,
        "state": state,
        "created_at": acc.created_at.isoformat() if acc.created_at else None,
        "updated_at": acc.updated_at.isoformat() if acc.updated_at else None,
    }


async def _upsert_account_bundle(
    kernel,
    plugin_id: str,
    bundle: ImportedAccountBundle,
    *,
    reauth_account_id: str | None = None,
) -> StoredAccount:
    rt = kernel.registry.get(plugin_id)
    store = kernel.account_store

    existing: StoredAccount | None = None
    if reauth_account_id:
        existing = await store.get(reauth_account_id, plugin_id=plugin_id)
    if existing is None and bundle.external_uid:
        existing = await store.find_by_external_uid(plugin_id, bundle.external_uid)

    if rt is not None:
        existing_accounts = await kernel.pool.list_account_contexts(plugin_id)
        try:
            rt.instance.validate_account_bundle(
                bundle,
                existing_accounts,
                target_account_id=existing.id if existing else None,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    if existing is None:
        acc = StoredAccount(
            plugin_id=plugin_id,
            external_uid=bundle.external_uid,
            region=bundle.region or "default",
            alias=bundle.alias,
            kind=bundle.kind,
            device_id=bundle.device_id,
            email=bundle.email,
            status="active",
            enabled=bundle.enabled,
            checkin_enabled=bundle.checkin_enabled,
            concurrency_limit=bundle.concurrency_limit,
            state_json=dict(bundle.state),
            secrets=dict(bundle.secrets),
        )
    else:
        acc = existing
        if bundle.alias and not acc.alias:
            acc.alias = bundle.alias
        if bundle.external_uid:
            acc.external_uid = bundle.external_uid
        if bundle.device_id:
            acc.device_id = bundle.device_id
        if bundle.email:
            acc.email = bundle.email
        acc.kind = bundle.kind
        acc.region = bundle.region or acc.region
        acc.reauth_required = False
        acc.auth_error_code = None
        acc.auth_error_at = None
        acc.status = "active"
        acc.last_error = None
        acc.cred_generation += 1
        merged_state = dict(acc.state_json) if isinstance(acc.state_json, dict) else {}
        merged_state.update(bundle.state)
        acc.state_json = merged_state
        acc.secrets = dict(bundle.secrets)

    acc = await store.save(acc)
    kernel_alias = await kernel.account_aliases.get_alias(
        plugin_id=plugin_id,
        account_id=acc.id,
        external_uid=acc.external_uid,
    )
    if kernel_alias:
        acc.alias = kernel_alias
        acc = await store.save(acc)
    elif acc.alias:
        await kernel.account_aliases.set_alias(
            plugin_id=plugin_id,
            account_id=acc.id,
            alias=acc.alias,
            external_uid=acc.external_uid,
        )

    # Register secret values for log redaction & clear in-memory cooldowns
    secret_strs = [v for v in bundle.secrets.values() if isinstance(v, str) and len(v) >= 8]
    if secret_strs:
        kernel.redactor.register(secret_strs)
    runtime = kernel.pool.runtime_for(acc.id, acc.plugin_id, acc.region)
    runtime.breaker_until = 0.0
    runtime.breaker_fails = 0
    runtime.hard_credit_until = 0.0
    runtime.soft_rate_until = 0.0
    runtime.last_error = None
    await kernel.concurrency.notify()
    try:
        await kernel.sync_plugin_models(plugin_id, force=True, trigger="account_change")
    except Exception:
        kernel._model_cache.pop(plugin_id, None)
    await kernel.plugin_logs.record(
        plugin_id,
        "auth.complete",
        f"已完成账号授权/导入：{acc.alias or acc.external_uid or acc.id[:8]}",
        account_id=acc.id,
        detail={"region": acc.region, "kind": acc.kind, "reauth": bool(reauth_account_id)},
    )
    return acc


@router.get("")
async def list_accounts(
    request: Request,
    plugin_id: str | None = None,
    region: str | None = None,
    search: str | None = None,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    rows = await kernel.account_store.list_accounts(plugin_id=plugin_id, region=region)
    rows = await kernel.account_aliases.overlay_accounts(rows)

    items = [_account_dto(a, kernel) for a in rows]
    if search:
        q = search.strip().lower()
        items = [
            it
            for it in items
            if q in (it["alias"] or "").lower()
            or q in (it["external_uid"] or "").lower()
            or q in (it["email"] or "").lower()
            or q in it["id"].lower()
        ]
    healthy = sum(
        1
        for it in items
        if it["enabled"]
        and not it["manual_disabled"]
        and not it["reauth_required"]
        and it["cooldown_remaining"] == 0
    )
    reauth = sum(1 for it in items if it["reauth_required"])
    cooling = sum(1 for it in items if it["cooldown_remaining"] > 0)
    disabled = sum(1 for it in items if not it["enabled"] or it["manual_disabled"])
    return {
        "accounts": items,
        "summary": {
            "total": len(items),
            "healthy": healthy,
            "reauth_required": reauth,
            "cooling": cooling,
            "disabled": disabled,
        },
    }


@router.get("/aliases/orphans")
async def list_orphan_aliases(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    live_ids = {acc.id for acc in await kernel.account_store.list_accounts()}
    orphans = await kernel.account_aliases.list_orphans(live_ids)
    return {"orphans": orphans, "total": len(orphans)}


@router.post("/aliases/orphans/cleanup")
async def cleanup_orphan_aliases(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    live_ids = {acc.id for acc in await kernel.account_store.list_accounts()}
    removed = await kernel.account_aliases.delete_orphans(live_ids)
    return {"ok": True, "removed": removed}


@router.get("/{account_id}")
async def get_account_detail(account_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    acc = await kernel.account_store.get(account_id)
    if acc is None:
        raise HTTPException(status_code=404, detail="Account not found")
    acc = await kernel.account_aliases.overlay_account(acc)
    dto = _account_dto(acc, kernel)
    sections = []
    rt = kernel.registry.get(acc.plugin_id)
    if rt is not None and rt.status == "active":
        ctx = await kernel.pool.load_account_context(account_id)
        if ctx is not None:
            try:
                raw_sections = await rt.instance.get_account_detail_sections(ctx)
                sections = [s.model_dump(mode="json") for s in raw_sections]
            except Exception as exc:
                sections = [{"id": "error", "title": "详情加载失败", "kind": "alert", "data": {"message": str(exc)}}]
    return {"account": dto, "detail_sections": sections}


@router.patch("/{account_id}")
async def patch_account(
    account_id: str,
    body: AccountPatchBody,
    request: Request,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel

    def _apply(acc: StoredAccount) -> None:
        if body.alias is not None:
            acc.alias = body.alias.strip()
        if body.enabled is not None:
            acc.enabled = body.enabled
        if body.checkin_enabled is not None:
            acc.checkin_enabled = body.checkin_enabled
        if body.concurrency_limit is not None:
            acc.concurrency_limit = max(0, body.concurrency_limit)

    acc, _ = await kernel.account_store.mutate(account_id, _apply)
    if acc is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if body.alias is not None:
        stored_alias = await kernel.account_aliases.set_alias(
            plugin_id=acc.plugin_id,
            account_id=acc.id,
            alias=body.alias,
            external_uid=acc.external_uid,
        )
        acc.alias = stored_alias
    else:
        acc = await kernel.account_aliases.overlay_account(acc)
    await kernel.concurrency.notify()
    if body.enabled is not None:
        try:
            await kernel.sync_plugin_models(acc.plugin_id, force=True, trigger="account_change")
        except Exception:
            kernel._model_cache.pop(acc.plugin_id, None)
    return {"account": _account_dto(acc, kernel)}


@router.put("/{account_id}/status")
async def set_manual_status(
    account_id: str,
    body: ManualStatusBody,
    request: Request,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    if body.action not in ("disable", "cooldown", "restore"):
        raise HTTPException(status_code=400, detail="Invalid status action")

    def _apply(acc: StoredAccount) -> None:
        if body.action == "disable":
            acc.manual_disabled = True
            acc.manual_until = None
            acc.manual_reason = body.reason or "Manual disable"
            acc.status = "disabled"
        elif body.action == "cooldown":
            acc.manual_disabled = False
            acc.manual_until = body.until or datetime.now(timezone.utc)
            acc.manual_reason = body.reason or "Manual cooldown"
        elif body.action == "restore":
            acc.manual_disabled = False
            acc.manual_until = None
            acc.manual_reason = None
            # Explicitly NEVER clears reauth_required (security invariant)
            if not acc.reauth_required:
                acc.status = "active"
                acc.last_error = None
            rt = kernel.pool.runtime_for(acc.id, acc.plugin_id, acc.region)
            rt.breaker_until = 0.0
            rt.breaker_fails = 0
            rt.soft_rate_until = 0.0
            rt.hard_credit_until = 0.0

    acc, _ = await kernel.account_store.mutate(account_id, _apply)
    if acc is None:
        raise HTTPException(status_code=404, detail="Account not found")
    await kernel.concurrency.notify()
    try:
        await kernel.sync_plugin_models(acc.plugin_id, force=True, trigger="account_change")
    except Exception:
        kernel._model_cache.pop(acc.plugin_id, None)
    return {"account": _account_dto(acc, kernel)}


@router.delete("/{account_id}")
async def delete_account(account_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    removed = await kernel.account_store.delete(account_id)
    if removed is None:
        raise HTTPException(status_code=404, detail="Account not found")
    plugin_id = removed.plugin_id
    kernel.pool.remove_runtime(account_id)
    await kernel.concurrency.notify()
    try:
        await kernel.sync_plugin_models(plugin_id, force=True, trigger="account_change")
    except Exception:
        kernel._model_cache.pop(plugin_id, None)
    return {"ok": True}


@router.post("/{account_id}/release-requests")
async def release_requests(account_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    cancelled = await kernel.concurrency.cancel_account(account_id)
    return {"account_id": account_id, "cancelled": cancelled}


# --- Generic Interactive Auth Flows ---


@router.post("/auth/{plugin_id}/{flow_id}/start")
async def start_auth_flow(
    plugin_id: str,
    flow_id: str,
    request: Request,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    rt = kernel.registry.get(plugin_id)
    if rt is None or rt.status != "active":
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not active")
    try:
        body = await request.json()
    except Exception:
        body = {}
    region = str(body.get("region") or "default")
    reauth_id = body.get("reauth_account_id")
    target_acc = await kernel.pool.load_account_context(reauth_id) if reauth_id else None
    try:
        sess = await rt.instance.start_auth_flow(
            flow_id, body, region=region, target_account=target_acc
        )
    except NotImplementedError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    kernel.oauth_hub.put(sess)
    return sess.model_dump(mode="json")


@router.get("/auth/{plugin_id}/{flow_id}/poll/{session_id}")
async def poll_auth_flow(
    plugin_id: str,
    flow_id: str,  # noqa: ARG001
    session_id: str,
    request: Request,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    rt = kernel.registry.get(plugin_id)
    if rt is None:
        raise HTTPException(status_code=404, detail="Plugin not active")
    sess = kernel.oauth_hub.get(session_id)
    if sess is None:
        return {"status": "expired", "message": "Login session not found or expired"}
    if sess.status in ("completed", "cancelled", "expired"):
        return {"status": sess.status, "message": sess.message}

    res = await rt.instance.poll_auth_flow(sess)
    if res.status == "completed" and res.account_bundle is not None:
        acc = await _upsert_account_bundle(
            kernel,
            plugin_id,
            res.account_bundle,
            reauth_account_id=res.reauth_account_id or sess.target_account_id,
        )
        kernel.oauth_hub.update_status(session_id, "completed", res.message or "Authorization complete")
        kernel._model_cache.pop(plugin_id, None)
        return {
            "status": "completed",
            "message": res.message or "Authorized",
            "account": _account_dto(acc, kernel),
        }
    if res.status in ("error", "cancelled", "expired"):
        kernel.oauth_hub.update_status(session_id, res.status, res.message)
    return {"status": res.status, "message": res.message, "error_code": res.error_code}


@router.post("/auth/{plugin_id}/{flow_id}/callback/{session_id}")
async def submit_auth_callback(
    plugin_id: str,
    flow_id: str,  # noqa: ARG001
    session_id: str,
    request: Request,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    rt = kernel.registry.get(plugin_id)
    if rt is None:
        raise HTTPException(status_code=404, detail="Plugin not active")
    sess = kernel.oauth_hub.get(session_id)
    if sess is None:
        raise HTTPException(status_code=404, detail="Session expired or not found")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")
    callback_url = str(body.get("callback_url") or "").strip()
    if not callback_url:
        raise HTTPException(status_code=400, detail="callback_url is required")
    try:
        res = await rt.instance.submit_auth_callback(sess, callback_url)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if res.status == "completed" and res.account_bundle is not None:
        acc = await _upsert_account_bundle(
            kernel,
            plugin_id,
            res.account_bundle,
            reauth_account_id=res.reauth_account_id or sess.target_account_id,
        )
        kernel.oauth_hub.update_status(session_id, "completed", res.message or "Authorized")
        kernel._model_cache.pop(plugin_id, None)
        return {"status": "completed", "message": res.message, "account": _account_dto(acc, kernel)}
    return {"status": res.status, "message": res.message, "error_code": res.error_code}


@router.post("/auth/{plugin_id}/{flow_id}/cancel/{session_id}")
async def cancel_auth_flow(
    plugin_id: str,
    flow_id: str,  # noqa: ARG001
    session_id: str,
    request: Request,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    sess = kernel.oauth_hub.remove(session_id)
    rt = kernel.registry.get(plugin_id)
    if sess and rt:
        await rt.instance.cancel_auth_flow(sess)
    return {"ok": True}


# --- Import / Export ---


@router.post("/{plugin_id}/import/{format_id}")
async def import_accounts(
    plugin_id: str,
    format_id: str,
    request: Request,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    rt = kernel.registry.get(plugin_id)
    if rt is None:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not active")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")
    try:
        bundles = await rt.instance.import_account(format_id, payload)
    except NotImplementedError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    saved = []
    for bundle in bundles:
        acc = await _upsert_account_bundle(kernel, plugin_id, bundle)
        saved.append(_account_dto(acc, kernel))
    kernel._model_cache.pop(plugin_id, None)
    return {"imported": len(saved), "accounts": saved}


@router.get("/{account_id}/export")
async def export_account(account_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    ctx = await kernel.pool.load_account_context(account_id)
    if ctx is None:
        raise HTTPException(status_code=404, detail="Account not found")
    rt = kernel.registry.get(ctx.plugin_id)
    if rt is None:
        raise HTTPException(status_code=404, detail="Plugin not active")
    try:
        exported = await rt.instance.export_account(ctx)
    except NotImplementedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=exported.content,
        media_type=exported.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{exported.filename}"',
            "Cache-Control": "no-store",
        },
    )


# --- Single & Batch Custom Plugin Actions ---


@router.post("/{account_id}/actions/{action_id}")
async def run_single_action(
    account_id: str,
    action_id: str,
    request: Request,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    ctx = await kernel.pool.load_account_context(account_id)
    if ctx is None:
        raise HTTPException(status_code=404, detail="Account not found")
    rt = kernel.registry.get(ctx.plugin_id)
    if rt is None:
        raise HTTPException(status_code=404, detail="Plugin not active")
    try:
        params = await request.json()
    except Exception:
        params = {}
    try:
        res = await rt.instance.execute_action(action_id, ctx, params)
    except NotImplementedError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if res.state_patch:
        await kernel.pool.update_state(account_id, res.state_patch)
    if res.quota and res.quota.total_remaining is not None:
        await kernel.pool.update_state(account_id, {"credits_remaining": res.quota.total_remaining})
    if res.ok and res.refresh_models:
        try:
            await kernel.sync_plugin_models(ctx.plugin_id, force=True, trigger="account_change")
        except Exception:
            kernel._model_cache.pop(ctx.plugin_id, None)
    if res.ok and res.refresh_pool:
        await kernel.concurrency.notify()
    await kernel.plugin_logs.record(
        ctx.plugin_id,
        "action.execute",
        f"执行动作「{action_id}」：{res.message or ('成功' if res.ok else '失败')}",
        level="info" if res.ok else "warning",
        status="ok" if res.ok else "error",
        account_id=account_id,
        detail={"action_id": action_id, "status": res.status},
    )
    return res.model_dump(mode="json")


@router.post("/batch/actions/{plugin_id}/{action_id}", status_code=202)
async def run_batch_action(
    plugin_id: str,
    action_id: str,
    body: BatchActionBody,
    request: Request,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    rt = kernel.registry.get(plugin_id)
    if rt is None:
        raise HTTPException(status_code=404, detail="Plugin not active")

    all_accounts = await kernel.pool.list_account_contexts(plugin_id)
    if body.account_ids:
        target_set = set(body.account_ids)
        targets = [a for a in all_accounts if a.id in target_set]
    else:
        targets = [a for a in all_accounts if a.enabled and not a.reauth_required]

    async def _runner(task_rec, emit) -> None:
        for acc in targets:
            try:
                res = await rt.instance.execute_action(action_id, acc, body.params)
                if res.state_patch:
                    await kernel.pool.update_state(acc.id, res.state_patch)
                if res.quota and res.quota.total_remaining is not None:
                    await kernel.pool.update_state(acc.id, {"credits_remaining": res.quota.total_remaining})
                if res.ok:
                    task_rec.succeeded += 1
                else:
                    task_rec.failed += 1
                task_rec.results.append(
                    {"account_id": acc.id, "alias": acc.alias or acc.external_uid, "ok": res.ok, "message": res.message}
                )
            except Exception as exc:
                task_rec.failed += 1
                task_rec.results.append(
                    {"account_id": acc.id, "alias": acc.alias or acc.external_uid, "ok": False, "message": str(exc)}
                )
            task_rec.done += 1
            await emit(task_rec.to_dict())
            await asyncio.sleep(0.2)

    rec = kernel.tasks.create(
        kind=action_id,
        plugin_id=plugin_id,
        title=f"{plugin_id}: {action_id}",
        total=len(targets),
        runner=_runner,
    )
    await kernel.plugin_logs.record(
        plugin_id,
        "action.batch",
        f"已发起批量动作「{action_id}」（目标 {len(targets)} 个账号）",
        detail={"action_id": action_id, "task_id": rec.id, "target_count": len(targets)},
    )
    return rec.to_dict()
