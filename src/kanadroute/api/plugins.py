"""Plugin management API: list, hot-upload `.zip`, enable/disable/reload/rollback/uninstall, config, registries."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from kanadroute_sdk import BuiltinPagePayload, PluginManifest
from pydantic import BaseModel
from sqlalchemy import func, select

from ..db.models import AuditLog, PluginConfig, PluginRecord, PluginRegistrySource, User
from ..kernel.plugin_icons import icon_media_type, plugin_icon_fields, resolve_plugin_icon_file
from ..kernel.plugin_installer import PluginInstallError
from ..security.rbac import require_admin, require_root
from .accounts import _account_dto

router = APIRouter(prefix="/api/plugins", tags=["plugins"])


class RegistrySourceBody(BaseModel):
    name: str
    index_url: str
    enabled: bool = True


@router.get("")
async def list_plugins(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    await kernel.plugin_manager.refresh_builtin_plugins()
    async with kernel.db.session() as session:
        records = (
            await session.execute(select(PluginRecord).order_by(PluginRecord.source.asc(), PluginRecord.id.asc()))
        ).scalars().all()
    counts_map = await kernel.account_store.counts_by_plugin()
    counts = {pid: info["total"] for pid, info in counts_map.items()}

    items: list[dict[str, Any]] = []
    for rec in records:
        rt = kernel.registry.get(rec.id)
        ui_schema = rt.get_ui_schema_json() if rt else None
        config_schema = rt.get_config_schema_json() if rt else None
        if rt is not None:
            if rt.icon_fields_cache is None:
                rt.icon_fields_cache = plugin_icon_fields(
                    plugin_id=rec.id,
                    version=rt.manifest.version,
                    install_path=rt.install_dir,
                    icon_value=rt.manifest.icon,
                )
            icon_fields = rt.icon_fields_cache
        else:
            manifest_icon = (
                rec.manifest_json.get("icon") if isinstance(rec.manifest_json, dict) else None
            )
            icon_fields = plugin_icon_fields(
                plugin_id=rec.id,
                version=rec.version,
                install_path=rec.install_path,
                icon_value=str(manifest_icon) if manifest_icon else None,
            )
        file_fields = kernel.plugin_manager.inspect_plugin_files(rec)
        items.append(
            {
                "id": rec.id,
                "name": rec.name,
                "version": rec.version,
                "source": rec.source,
                "prev_version": rec.prev_version,
                "has_rollback": bool(rec.prev_install_path and rec.prev_version),
                "sha256": rec.sha256,
                "enabled": rec.enabled,
                "status": rt.status if rt else rec.status,
                "error_message": rec.error_message,
                "in_flight": rt.in_flight if rt else 0,
                "manifest": rec.manifest_json,
                "ui_schema": ui_schema,
                "config_schema": config_schema,
                "account_count": counts.get(rec.id, 0),
                "jobs": kernel.scheduler.list_jobs(rec.id),
                "updated_at": rec.updated_at.isoformat() if rec.updated_at else None,
                **icon_fields,
                **file_fields,
            }
        )
    return {"plugins": items}


@router.get("/navigation")
async def get_plugin_navigation(request: Request, _: User = Depends(require_admin)):
    """Return sidebar navigation entries declared by active plugins via `builtin_pages`."""
    kernel = request.app.state.kernel
    counts_map = await kernel.account_store.counts_by_plugin()
    counts = {pid: info["total"] for pid, info in counts_map.items()}
    reauth_counts = {pid: info["reauth_required"] for pid, info in counts_map.items()}

    items: list[dict[str, Any]] = []
    for rt in kernel.registry.active():
        pid = rt.manifest.id
        ui_schema = rt.get_ui_schema()
        if rt.icon_fields_cache is None:
            rt.icon_fields_cache = plugin_icon_fields(
                plugin_id=pid,
                version=rt.manifest.version,
                install_path=rt.install_dir,
                icon_value=rt.manifest.icon,
            )
        icon_fields = rt.icon_fields_cache
        for page in ui_schema.builtin_pages:
            if not page.show_in_sidebar:
                continue
            items.append(
                {
                    "plugin_id": pid,
                    "plugin_name": rt.manifest.name,
                    "page_id": page.id,
                    "label": page.label,
                    "title": page.title or page.label,
                    "description": page.description,
                    "icon": icon_fields["icon"] or page.icon,
                    "page_icon": page.icon,
                    "icon_url": icon_fields["icon_url"],
                    "has_icon_image": icon_fields["has_icon_image"],
                    "kind": page.kind,
                    "path": f"/admin/p/{pid}/{page.id}",
                    "sidebar_order": page.sidebar_order,
                    "account_count": counts.get(pid, 0),
                    "reauth_count": reauth_counts.get(pid, 0),
                }
            )
    items.sort(key=lambda it: (it["sidebar_order"], it["plugin_id"], it["page_id"]))
    return {"items": items}


@router.get("/{plugin_id}/readme")
async def get_plugin_readme(plugin_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        rec = await session.get(PluginRecord, plugin_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")
    try:
        markdown = kernel.plugin_manager.read_plugin_readme(rec)
    except PluginInstallError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"id": plugin_id, "name": rec.name, "markdown": markdown}


@router.post("/{plugin_id}/install-deps")
async def install_plugin_deps(plugin_id: str, request: Request, actor: User = Depends(require_root)):
    kernel = request.app.state.kernel
    allow_uv = bool(await kernel.get_system_setting("allow_uv_install", kernel.settings.allow_uv_install))
    try:
        result = await kernel.plugin_manager.install_plugin_dependencies(
            plugin_id, allow_uv_install=allow_uv
        )
    except PluginInstallError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc), "preflight_log": exc.log}) from exc
    async with kernel.db.session() as session:
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="plugin.install_deps",
                target_type="plugin",
                target_id=plugin_id,
                detail_json={"installed": result.get("installed", [])},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return result


@router.get("/{plugin_id}/icon")
async def get_plugin_icon(plugin_id: str, request: Request, _: User = Depends(require_admin)):
    """Serve a plugin-provided image icon from the plugin install directory."""
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        rec = await session.get(PluginRecord, plugin_id)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not found")

    install_dir = Path(rec.install_path)
    icon_value = None
    if isinstance(rec.manifest_json, dict):
        icon_value = rec.manifest_json.get("icon")
    manifest_path = install_dir / "plugin.toml"
    if manifest_path.is_file():
        try:
            icon_value = PluginManifest.from_toml_file(manifest_path).icon
        except Exception:
            pass
    icon_file = resolve_plugin_icon_file(install_dir, str(icon_value) if icon_value else None)
    if icon_file is None:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' has no image icon")
    return FileResponse(
        icon_file,
        media_type=icon_media_type(icon_file),
        headers={
            "Cache-Control": "private, max-age=60",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{plugin_id}/pages/{page_id}")
async def get_plugin_builtin_page(
    plugin_id: str,
    page_id: str,
    request: Request,
    region: str | None = None,
    search: str | None = None,
    _: User = Depends(require_admin),
):
    """Serve schema, dynamic plugin payload, and account list for a plugin's builtin page."""
    kernel = request.app.state.kernel
    rt = kernel.registry.get(plugin_id)
    if rt is None or rt.status != "active":
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not active")

    ui_schema = rt.get_ui_schema()
    page_spec = next((p for p in ui_schema.builtin_pages if p.id == page_id), None)
    if page_spec is None:
        raise HTTPException(status_code=404, detail=f"Builtin page '{page_id}' not found on plugin '{plugin_id}'")

    rows = await kernel.account_store.list_accounts(plugin_id=plugin_id)
    rows = await kernel.account_aliases.overlay_accounts(rows)
    contexts = [r.to_context() for r in rows]
    try:
        payload = await rt.instance.get_builtin_page_data(page_id, contexts)
        if not isinstance(payload, BuiltinPagePayload):
            payload = BuiltinPagePayload()
    except Exception as exc:
        payload = BuiltinPagePayload(
            alerts=[
                {
                    "title": "动态面板加载失败",
                    "message": str(exc),
                    "variant": "destructive",
                }
            ]
        )

    dtos: list[dict[str, Any]] = []
    for acc in rows:
        dto = _account_dto(acc, kernel)
        dto["extras"] = dict(payload.row_extras.get(acc.id, {}))
        dtos.append(dto)

    filtered = dtos
    if region and region != "all":
        filtered = [it for it in filtered if it["region"] == region]
    if search and search.strip():
        q = search.strip().lower()
        filtered = [
            it
            for it in filtered
            if q in (it["alias"] or "").lower()
            or q in (it["external_uid"] or "").lower()
            or q in (it["email"] or "").lower()
            or q in (it["device_id"] or "").lower()
            or q in it["id"].lower()
        ]

    healthy = sum(
        1
        for it in dtos
        if it["enabled"]
        and not it["manual_disabled"]
        and not it["reauth_required"]
        and it["cooldown_remaining"] == 0
    )
    reauth = sum(1 for it in dtos if it["reauth_required"])
    cooling = sum(1 for it in dtos if it["cooldown_remaining"] > 0)
    disabled = sum(1 for it in dtos if not it["enabled"] or it["manual_disabled"])

    if rt.icon_fields_cache is None:
        rt.icon_fields_cache = plugin_icon_fields(
            plugin_id=plugin_id,
            version=rt.manifest.version,
            install_path=rt.install_dir,
            icon_value=rt.manifest.icon,
        )
    icon_fields = rt.icon_fields_cache
    return {
        "plugin": {
            "id": rt.manifest.id,
            "name": rt.manifest.name,
            "version": rt.manifest.version,
            "source": rt.source,
            "status": rt.status,
            "manifest": rt.manifest.model_dump(mode="json"),
            "ui_schema": rt.get_ui_schema_json(),
            "jobs": kernel.scheduler.list_jobs(plugin_id),
            **icon_fields,
        },
        "page": page_spec.model_dump(mode="json"),
        "payload": payload.model_dump(mode="json"),
        "accounts": filtered,
        "summary": {
            "total": len(dtos),
            "healthy": healthy,
            "reauth_required": reauth,
            "cooling": cooling,
            "disabled": disabled,
        },
    }


@router.get("/logs")
async def list_plugin_logs(
    request: Request,
    plugin_id: str | None = None,
    action: str | None = None,
    level: str | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 50,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    return await kernel.plugin_logs.query(
        plugin_id=plugin_id,
        action=action,
        level=level,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.get("/{plugin_id}/logs")
async def get_single_plugin_logs(
    plugin_id: str,
    request: Request,
    action: str | None = None,
    level: str | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 50,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    return await kernel.plugin_logs.query(
        plugin_id=plugin_id,
        action=action,
        level=level,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.post("/upload")
async def upload_plugin(
    request: Request,
    file: UploadFile = File(...),
    actor: User = Depends(require_root),
):
    kernel = request.app.state.kernel
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip plugin packages are accepted")
    archive = await file.read()
    allow_uv = bool(await kernel.get_system_setting("allow_uv_install", kernel.settings.allow_uv_install))
    try:
        result = await kernel.plugin_manager.install_uploaded_zip(
            archive, allow_uv_install=allow_uv
        )
    except PluginInstallError as exc:
        raise HTTPException(
            status_code=400,
            detail={"message": str(exc), "preflight_log": exc.log},
        ) from exc

    async with kernel.db.session() as session:
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="plugin.upload",
                target_type="plugin",
                target_id=result["id"],
                detail_json={"version": result["version"], "sha256": result["sha256"]},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return result


@router.post("/{plugin_id}/enable")
async def enable_plugin(plugin_id: str, request: Request, _: User = Depends(require_root)):
    kernel = request.app.state.kernel
    try:
        return await kernel.plugin_manager.set_enabled(plugin_id, True)
    except PluginInstallError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{plugin_id}/disable")
async def disable_plugin(plugin_id: str, request: Request, _: User = Depends(require_root)):
    kernel = request.app.state.kernel
    try:
        return await kernel.plugin_manager.set_enabled(plugin_id, False)
    except PluginInstallError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{plugin_id}/reload")
async def reload_plugin(plugin_id: str, request: Request, _: User = Depends(require_root)):
    kernel = request.app.state.kernel
    try:
        rt = await kernel.plugin_manager.reload_plugin(plugin_id)
        return {"id": plugin_id, "version": rt.manifest.version, "status": rt.status}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{plugin_id}/rollback")
async def rollback_plugin(plugin_id: str, request: Request, _: User = Depends(require_root)):
    kernel = request.app.state.kernel
    try:
        return await kernel.plugin_manager.rollback_plugin(plugin_id)
    except PluginInstallError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{plugin_id}")
async def uninstall_plugin(
    plugin_id: str,
    request: Request,
    delete_accounts: bool = False,
    actor: User = Depends(require_root),
):
    kernel = request.app.state.kernel
    try:
        await kernel.plugin_manager.uninstall_plugin(plugin_id, delete_accounts=delete_accounts)
    except PluginInstallError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    async with kernel.db.session() as session:
        session.add(
            AuditLog(
                actor_user_id=actor.id,
                action="plugin.uninstall",
                target_type="plugin",
                target_id=plugin_id,
                detail_json={"delete_accounts": delete_accounts},
                client_ip=request.client.host if request.client else "",
            )
        )
        await session.commit()
    return {"ok": True}


@router.get("/{plugin_id}/config")
async def get_plugin_config(plugin_id: str, request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    rt = kernel.registry.get(plugin_id)
    if rt is None:
        async with kernel.db.session() as session:
            row = await session.get(PluginConfig, plugin_id)
        return {"plugin_id": plugin_id, "config": row.config_json if row else {}, "schema": {}}
    return {
        "plugin_id": plugin_id,
        "config": rt.config.model_dump(mode="json"),
        "schema": rt.get_config_schema_json(),
        "ui_schema": rt.get_ui_schema_json(),
    }


@router.put("/{plugin_id}/config")
async def put_plugin_config(
    plugin_id: str,
    request: Request,
    _: User = Depends(require_admin),
):
    kernel = request.app.state.kernel
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")
    payload = body.get("config") if isinstance(body, dict) and "config" in body else body
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Config payload must be a JSON object")
    try:
        updated = await kernel.plugin_manager.update_plugin_config(plugin_id, payload)
        return {"ok": True, "config": updated.model_dump(mode="json")}
    except PluginInstallError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Remote Plugin Registry JSON Sources ---


@router.get("/registries")
async def list_registries(request: Request, _: User = Depends(require_admin)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        sources = (await session.execute(select(PluginRegistrySource))).scalars().all()
    plugins = await kernel.registry_client.list_annotated_plugins()
    return {
        "sources": [
            {
                "id": s.id,
                "name": s.name,
                "index_url": s.index_url,
                "enabled": s.enabled,
                "last_synced_at": s.last_synced_at.isoformat() if s.last_synced_at else None,
                "last_error": s.last_error,
            }
            for s in sources
        ],
        "marketplace": plugins,
    }


@router.post("/registries")
async def add_registry(
    body: RegistrySourceBody, request: Request, _: User = Depends(require_root)
):
    if not body.index_url.startswith(("https://", "http://")):
        raise HTTPException(status_code=400, detail="Registry URL must start with http:// or https://")
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        src = PluginRegistrySource(
            name=body.name.strip(), index_url=body.index_url.strip(), enabled=body.enabled
        )
        session.add(src)
        await session.commit()
        await session.refresh(src)
    return {"id": src.id, "name": src.name, "index_url": src.index_url}


@router.delete("/registries/{source_id}")
async def delete_registry(source_id: str, request: Request, _: User = Depends(require_root)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        src = await session.get(PluginRegistrySource, source_id)
        if src:
            await session.delete(src)
            await session.commit()
    return {"ok": True}


@router.post("/registries/{source_id}/sync")
async def sync_registry(source_id: str, request: Request, _: User = Depends(require_root)):
    kernel = request.app.state.kernel
    try:
        data = await kernel.registry_client.sync_source(source_id)
        return {"ok": True, "count": len(data.get("plugins", []))}
    except PluginInstallError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/registries/{source_id}/install/{plugin_id}")
async def install_from_registry(
    source_id: str,
    plugin_id: str,
    request: Request,
    _: User = Depends(require_root),
):
    kernel = request.app.state.kernel
    allow_uv = bool(await kernel.get_system_setting("allow_uv_install", kernel.settings.allow_uv_install))
    try:
        return await kernel.registry_client.install_from_source(
            source_id, plugin_id, allow_uv_install=allow_uv
        )
    except PluginInstallError as exc:
        raise HTTPException(status_code=400, detail={"message": str(exc), "preflight_log": exc.log}) from exc


@router.api_route("/{plugin_id}/custom/{subpath:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def plugin_custom_route_proxy(
    plugin_id: str, subpath: str, request: Request, _: User = Depends(require_admin)
):
    """Dynamic proxy for optional plugin custom routers without mutating FastAPI app.routes."""
    kernel = request.app.state.kernel
    rt = kernel.registry.get(plugin_id)
    if rt is None:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' not active")
    sub_router = rt.instance.get_custom_router()
    if sub_router is None:
        raise HTTPException(status_code=404, detail=f"Plugin '{plugin_id}' has no custom routes")
    target_path = f"/{subpath}"
    for route in sub_router.routes:
        if getattr(route, "path", None) == target_path and request.method in getattr(route, "methods", set()):
            endpoint = getattr(route, "endpoint", None)
            if endpoint is not None:
                return await endpoint(request)
    raise HTTPException(status_code=404, detail=f"Custom route '{target_path}' not found")
