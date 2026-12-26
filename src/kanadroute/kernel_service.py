"""Central KanadrouteKernel container wiring DB, security, plugin runtime, pool, scheduler, and gateway."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any

from kanadroute_sdk import AccountContext, ModelDescriptor
from sqlalchemy import select

from .config import Settings
from .db.engine import Database
from .db.models import AccountAlias, ModelRoute, PluginConfig, PluginLog, PluginRecord, SystemSetting
from .gateway.dispatcher import AuthContext, GatewayDispatcher
from .kernel.account_aliases import AccountAliasStore
from .kernel.account_store import JsonAccountStore
from .kernel.alerts import AlertService
from .kernel.billing import BillingService
from .kernel.concurrency import ConcurrencyManager
from .kernel.metrics import MetricsRegistry
from .kernel.oauth_hub import OAuthHub
from .kernel.plugin_logs import PluginLogStore
from .kernel.plugin_manager import PluginManager
from .kernel.plugin_registry import PluginRegistry
from .kernel.pool import AccountPool
from .kernel.registry_client import PluginRegistryClient
from .kernel.scheduler import KernelScheduler
from .kernel.sticky import StickyRouter
from .kernel.tasks import TaskManager
from .security.keystore import Keystore
from .security.password import LoginAttemptGuard
from .security.redact import SecretRedactor, SecretRedactFilter
from .security.session import load_or_create_session_secret

logger = logging.getLogger(__name__)

_MODEL_FETCH_CONCURRENCY = 8
_MODEL_FETCH_TIMEOUT = 20.0


def _select_region_accounts(
    regions: list[str], accounts: list[AccountContext]
) -> list[tuple[str, AccountContext]]:
    """Select one eligible account per matching region without calling fetch_models when logged out."""
    if not accounts:
        return []
    effective_regions = regions or ["default"]
    if len(effective_regions) == 1:
        region = effective_regions[0]
        chosen = next((a for a in accounts if a.region == region), None) or accounts[0]
        return [(region, chosen)]
    matched = [
        (r, acc)
        for r in effective_regions
        if (acc := next((a for a in accounts if a.region == r), None)) is not None
    ]
    if matched:
        return matched
    return [(effective_regions[0], accounts[0])]


class KanadrouteKernel:
    """Single lifecycle owner for the entire microkernel."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.data_dir = settings.resolved_data_dir()
        self.db = Database(settings.resolved_database_url())
        self.keystore = Keystore.from_settings(self.data_dir, settings.master_key)
        self.session_secret = load_or_create_session_secret(self.data_dir, settings.session_secret)
        self.redactor = SecretRedactor()
        self.login_guard = LoginAttemptGuard()
        self.alerts = AlertService(self.db, self.keystore)
        self.plugin_logs = PluginLogStore(self.db, self.redactor)
        self.registry = PluginRegistry()
        self.account_store = JsonAccountStore(self.data_dir / "plugins", self.keystore)
        self.account_aliases = AccountAliasStore(self.db)
        self.pool = AccountPool(self.account_store, self.alerts)
        self.pool.alias_store = self.account_aliases
        self.concurrency = ConcurrencyManager()
        self.sticky = StickyRouter()
        self.oauth_hub = OAuthHub()
        self.scheduler = KernelScheduler(plugin_logs=self.plugin_logs)
        self.tasks = TaskManager()
        self.billing = BillingService(self.db)
        self.metrics = MetricsRegistry()
        self.plugin_manager = PluginManager(
            db=self.db,
            registry=self.registry,
            pool=self.pool,
            account_store=self.account_store,
            scheduler=self.scheduler,
            redactor=self.redactor,
            alerts=self.alerts,
            builtin_dir=settings.resolved_builtin_plugins_dir(),
            extra_plugins_dir=settings.resolved_extra_plugins_dir(),
            data_dir=self.data_dir,
            drain_timeout=settings.plugin_drain_timeout,
            pool_change_hook=self.concurrency.notify,
            plugin_logs=self.plugin_logs,
            on_plugin_changed=self._on_plugin_lifecycle_change,
            concurrency=self.concurrency,
            model_sync_hook=self.sync_plugin_models,
            on_migrate_plugin_id=self.migrate_plugin_id,
        )
        self.registry_client = PluginRegistryClient(self.db, self.plugin_manager)
        self.dispatcher = GatewayDispatcher(
            db=self.db,
            registry=self.registry,
            pool=self.pool,
            concurrency=self.concurrency,
            sticky=self.sticky,
            billing=self.billing,
            metrics=self.metrics,
            catalog_lookup=self.fetch_plugin_models,
        )
        self._model_cache: dict[str, list[ModelDescriptor]] = {}
        self._model_sync_lock = asyncio.Lock()
        self._model_sync_state: dict[str, Any] = {
            "last_sync_at": None,
            "last_trigger": None,
            "total_models": 0,
            "added": 0,
            "removed": 0,
            "per_plugin": {},
        }
        self._startup_sync_task: asyncio.Task[Any] | None = None
        self._plugin_sync_tasks: dict[str, asyncio.Task[Any]] = {}

    async def start(self) -> None:
        root_logger = logging.getLogger()
        if not any(isinstance(f, SecretRedactFilter) for f in root_logger.filters):
            root_logger.addFilter(SecretRedactFilter(self.redactor))
        await self.db.init(self.settings)
        self.scheduler.start()
        await self.plugin_manager.bootstrap()
        await self.configure_model_sync_schedule()
        if bool(await self.get_system_setting("model_sync_on_startup", True)):
            self._startup_sync_task = asyncio.create_task(self._run_startup_model_sync())
        logger.info("Kanadroute kernel started (data_dir=%s)", self.data_dir)

    async def migrate_plugin_id(self, old_id: str, new_id: str) -> bool:
        """Migrate a legacy plugin id to a replacement id declared via `replaces_ids`."""
        import shutil

        if not old_id or not new_id or old_id == new_id:
            return False

        plugins_data = self.data_dir / "plugins"
        old_dir = plugins_data / old_id
        new_dir = plugins_data / new_id

        has_old_dir = old_dir.is_dir()
        if not has_old_dir:
            async with self.db.session() as session:
                has_legacy = (
                    await session.get(PluginRecord, old_id) is not None
                    or await session.get(PluginConfig, old_id) is not None
                    or (
                        await session.execute(
                            select(ModelRoute.id).where(ModelRoute.plugin_id == old_id).limit(1)
                        )
                    ).first()
                    is not None
                    or (
                        await session.execute(
                            select(PluginLog.id).where(PluginLog.plugin_id == old_id).limit(1)
                        )
                    ).first()
                    is not None
                    or (
                        await session.execute(
                            select(AccountAlias.id).where(AccountAlias.plugin_id == old_id).limit(1)
                        )
                    ).first()
                    is not None
                )
            if not has_legacy:
                return False

        if has_old_dir:
            if not new_dir.exists():
                shutil.move(str(old_dir), str(new_dir))
            else:
                old_acc_dir = old_dir / "accounts"
                if old_acc_dir.is_dir():
                    target_acc_dir = new_dir / "accounts"
                    target_acc_dir.mkdir(parents=True, exist_ok=True)
                    for path in old_acc_dir.glob("*.json"):
                        dest = target_acc_dir / path.name
                        if not dest.exists():
                            shutil.move(str(path), str(dest))
                old_wal_dir = old_dir / "wal"
                if old_wal_dir.is_dir() and not (new_dir / "wal").exists():
                    shutil.move(str(old_wal_dir), str(new_dir / "wal"))
        await self.account_aliases.remap_plugin_id(old_id, new_id)
        async with self.db.session() as session:
            rec = await session.get(PluginRecord, old_id)
            existing_new = await session.get(PluginRecord, new_id)
            if rec is not None and existing_new is None:
                session.add(
                    PluginRecord(
                        id=new_id,
                        name=rec.name,
                        version=rec.version,
                        source=rec.source,
                        install_path=rec.install_path,
                        prev_version=rec.prev_version,
                        prev_install_path=rec.prev_install_path,
                        sha256=rec.sha256,
                        enabled=rec.enabled,
                        status=rec.status,
                        error_message=rec.error_message,
                        manifest_json=dict(rec.manifest_json) if isinstance(rec.manifest_json, dict) else {},
                    )
                )
                await session.flush()
            cfg = await session.get(PluginConfig, old_id)
            cfg_new = await session.get(PluginConfig, new_id)
            if cfg is not None:
                if cfg_new is None:
                    session.add(PluginConfig(plugin_id=new_id, config_json=dict(cfg.config_json or {})))
                await session.delete(cfg)
            routes = (await session.execute(select(ModelRoute).where(ModelRoute.plugin_id == old_id))).scalars().all()
            for route in routes:
                route.plugin_id = new_id
            logs = (await session.execute(select(PluginLog).where(PluginLog.plugin_id == old_id))).scalars().all()
            for log in logs:
                log.plugin_id = new_id
            if rec is not None:
                await session.delete(rec)
            await session.commit()
        # Rewrite plugin_id inside migrated account JSON files.
        acc_dir = new_dir / "accounts"
        if acc_dir.is_dir():
            for path in acc_dir.glob("*.json"):
                try:
                    import json

                    raw = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict) and raw.get("plugin_id") == old_id:
                        raw["plugin_id"] = new_id
                        path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    continue
        return True

    async def _run_startup_model_sync(self) -> None:
        try:
            await self.sync_plugin_models(force=True, trigger="startup")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Startup model sync failed: %s", exc)

    async def _run_plugin_model_sync(self, plugin_id: str, *, trigger: str = "plugin_load") -> None:
        current = asyncio.current_task()
        try:
            await self.sync_plugin_models(plugin_id=plugin_id, force=True, trigger=trigger)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Background model sync failed for '%s': %s", plugin_id, exc)
        finally:
            if self._plugin_sync_tasks.get(plugin_id) is current:
                self._plugin_sync_tasks.pop(plugin_id, None)

    def _schedule_plugin_model_sync(self, plugin_id: str, *, trigger: str = "plugin_load") -> None:
        prev = self._plugin_sync_tasks.pop(plugin_id, None)
        if prev is not None and not prev.done():
            prev.cancel()
        task = asyncio.create_task(self._run_plugin_model_sync(plugin_id, trigger=trigger))
        self._plugin_sync_tasks[plugin_id] = task

    async def _on_plugin_lifecycle_change(self, plugin_id: str, event: str) -> None:
        if event == "unloaded":
            prev = self._plugin_sync_tasks.pop(plugin_id, None)
            if prev is not None and not prev.done():
                prev.cancel()
            self._model_cache.pop(plugin_id, None)
            self._model_sync_state.get("per_plugin", {}).pop(plugin_id, None)
            self._model_sync_state["total_models"] = sum(
                len(v) for v in self._model_cache.values()
            )
            return
        if event == "loaded":
            self._model_cache.pop(plugin_id, None)
            self._schedule_plugin_model_sync(plugin_id, trigger="plugin_load")

    async def stop(self) -> None:
        pending: list[asyncio.Task[Any]] = []
        if self._startup_sync_task is not None and not self._startup_sync_task.done():
            self._startup_sync_task.cancel()
            pending.append(self._startup_sync_task)
        for task in list(self._plugin_sync_tasks.values()):
            if not task.done():
                task.cancel()
                pending.append(task)
        self._plugin_sync_tasks.clear()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        await self.tasks.shutdown()
        await self.scheduler.stop()
        await self.plugin_manager.shutdown_all()
        await self.alerts.close()
        await self.db.close()
        logger.info("Kanadroute kernel stopped")

    async def get_system_setting(self, key: str, default: Any = None) -> Any:
        async with self.db.session() as session:
            row = await session.get(SystemSetting, key)
            return row.value_json if row is not None else default

    async def set_system_setting(self, key: str, value: Any) -> None:
        async with self.db.session() as session:
            row = await session.get(SystemSetting, key)
            if row is None:
                session.add(SystemSetting(key=key, value_json=value))
            else:
                row.value_json = value
            await session.commit()

    async def fetch_plugin_models(self, plugin_id: str, *, force: bool = False) -> list[ModelDescriptor]:
        if not force and plugin_id in self._model_cache:
            return self._model_cache[plugin_id]
        rt = self.registry.get(plugin_id)
        if rt is None or rt.status != "active":
            return []
        collected: list[ModelDescriptor] = []
        seen: set[tuple[str, str]] = set()
        accounts = [
            a
            for a in await self.pool.list_account_contexts(plugin_id, enabled_only=True)
            if not a.reauth_required
        ]
        if not accounts:
            self._model_cache[plugin_id] = []
            return []

        selected = _select_region_accounts(rt.manifest.regions, accounts)
        if not selected:
            self._model_cache[plugin_id] = []
            return []

        async def _fetch_one(region: str, reg_acc: AccountContext) -> tuple[str, list[ModelDescriptor]]:
            try:
                models = await asyncio.wait_for(
                    rt.instance.fetch_models(reg_acc, region=region, force=force),
                    timeout=_MODEL_FETCH_TIMEOUT,
                )
                return region, models
            except Exception as exc:
                logger.warning("fetch_models failed for %s/%s: %s", plugin_id, region, exc)
                return region, []

        results = await asyncio.gather(*(_fetch_one(region, reg_acc) for region, reg_acc in selected))
        for region, models in results:
            for m in models:
                key = (m.region or region, m.id)
                if key not in seen:
                    seen.add(key)
                    collected.append(m)
        self._model_cache[plugin_id] = collected
        return collected

    async def configure_model_sync_schedule(self) -> dict[str, Any]:
        enabled = bool(await self.get_system_setting("model_sync_enabled", True))
        raw_interval = await self.get_system_setting("model_sync_interval_minutes", 30)
        try:
            interval_minutes = max(1, min(1440, int(raw_interval)))
        except (TypeError, ValueError):
            interval_minutes = 30
        self.scheduler.register_system_job(
            "model_sync",
            label="定时拉取插件最新模型列表",
            interval_seconds=interval_minutes * 60,
            enabled=enabled,
            runner=lambda: self.sync_plugin_models(force=True, trigger="scheduled"),
            run_on_startup=False,
        )
        return await self.get_model_sync_status()

    async def get_model_sync_status(self) -> dict[str, Any]:
        enabled = bool(await self.get_system_setting("model_sync_enabled", True))
        raw_interval = await self.get_system_setting("model_sync_interval_minutes", 30)
        try:
            interval_minutes = max(1, min(1440, int(raw_interval)))
        except (TypeError, ValueError):
            interval_minutes = 30
        on_startup = bool(await self.get_system_setting("model_sync_on_startup", True))
        prune_stale = bool(await self.get_system_setting("model_sync_prune_stale", True))
        jobs = self.scheduler.list_jobs("system")
        job = next((j for j in jobs if j.get("id") == "model_sync"), None)
        return {
            "enabled": enabled,
            "interval_minutes": interval_minutes,
            "on_startup": on_startup,
            "prune_stale": prune_stale,
            "last_sync_at": self._model_sync_state.get("last_sync_at"),
            "last_trigger": self._model_sync_state.get("last_trigger"),
            "next_sync_at": job.get("next_run_at") if job else None,
            "total_models": sum(len(v) for v in self._model_cache.values()),
            "per_plugin": dict(self._model_sync_state.get("per_plugin", {})),
        }

    async def sync_plugin_models(
        self,
        plugin_id: str | None = None,
        *,
        force: bool = True,
        trigger: str = "manual",
    ) -> dict[str, Any]:
        prune_stale = bool(await self.get_system_setting("model_sync_prune_stale", True))
        if plugin_id is not None:
            rt = self.registry.get(plugin_id)
            targets = [rt] if (rt is not None and rt.status == "active") else []
        else:
            targets = list(self.registry.active())

        # Step A: gather eligible accounts and fetch models concurrently OUTSIDE DB session and lock
        sem = asyncio.Semaphore(_MODEL_FETCH_CONCURRENCY)
        fetch_results: dict[str, dict[str, Any]] = {}
        fetch_tasks: list[asyncio.Task[tuple[str, str, list[ModelDescriptor] | None, str | None]]] = []
        target_map = {rt.manifest.id: rt for rt in targets}
        region_pairs_by_plugin: dict[str, list[tuple[str, AccountContext]]] = {}

        for rt in targets:
            pid = rt.manifest.id
            accounts = [
                a
                for a in await self.pool.list_account_contexts(pid, enabled_only=True)
                if not a.reauth_required
            ]
            selected = _select_region_accounts(rt.manifest.regions, accounts)
            if not selected:
                fetch_results[pid] = {
                    "fetch_ok": True,
                    "status": "no_account",
                    "err_msg": None,
                    "collected": [],
                }
                continue
            region_pairs_by_plugin[pid] = selected

        async def _bounded_fetch(
            pid: str, runtime: Any, region: str, reg_acc: AccountContext
        ) -> tuple[str, str, list[ModelDescriptor] | None, str | None]:
            async with sem:
                try:
                    models = await asyncio.wait_for(
                        runtime.instance.fetch_models(reg_acc, region=region, force=force),
                        timeout=_MODEL_FETCH_TIMEOUT,
                    )
                    return pid, region, models, None
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.warning("fetch_models failed for %s/%s: %s", pid, region, exc)
                    return pid, region, None, str(exc)

        for pid, selected in region_pairs_by_plugin.items():
            rt = target_map[pid]
            for region, reg_acc in selected:
                fetch_tasks.append(asyncio.create_task(_bounded_fetch(pid, rt, region, reg_acc)))

        if fetch_tasks:
            try:
                raw_results = await asyncio.gather(*fetch_tasks)
            except BaseException:
                for t in fetch_tasks:
                    if not t.done():
                        t.cancel()
                await asyncio.gather(*fetch_tasks, return_exceptions=True)
                raise

            per_pid_seen: dict[str, set[tuple[str, str]]] = {}
            per_pid_collected: dict[str, list[ModelDescriptor]] = {}
            per_pid_any_ok: dict[str, bool] = {}
            per_pid_last_err: dict[str, str | None] = {}
            for pid, region, models, err in raw_results:
                if models is not None:
                    per_pid_any_ok[pid] = True
                    seen = per_pid_seen.setdefault(pid, set())
                    collected = per_pid_collected.setdefault(pid, [])
                    for m in models:
                        key = (m.region or region, m.id)
                        if key not in seen:
                            seen.add(key)
                            collected.append(m)
                else:
                    per_pid_last_err[pid] = err

            for pid in region_pairs_by_plugin:
                any_ok = per_pid_any_ok.get(pid, False)
                last_err = per_pid_last_err.get(pid)
                if not any_ok and last_err is not None:
                    fetch_results[pid] = {
                        "fetch_ok": False,
                        "status": "error",
                        "err_msg": last_err,
                        "collected": [],
                    }
                else:
                    fetch_results[pid] = {
                        "fetch_ok": True,
                        "status": "ok",
                        "err_msg": None,
                        "collected": per_pid_collected.get(pid, []),
                    }

        # Step B: apply cache, routes, and logs inside ONE short DB transaction under lock
        async with self._model_sync_lock:
            total_added = 0
            total_removed = 0
            now_iso = datetime.now(timezone.utc).isoformat()
            per_plugin_state = dict(self._model_sync_state.get("per_plugin", {}))
            target_pids = [rt.manifest.id for rt in targets]

            async with self.db.session() as session:
                routes_by_plugin: dict[str, list[ModelRoute]] = {}
                if target_pids:
                    all_routes = (
                        await session.execute(
                            select(ModelRoute).where(ModelRoute.plugin_id.in_(target_pids))
                        )
                    ).scalars().all()
                    for r in all_routes:
                        routes_by_plugin.setdefault(r.plugin_id, []).append(r)

                log_rows: list[PluginLog] = []
                for rt in targets:
                    pid = rt.manifest.id
                    # Re-check runtime is still active to avoid stale writes after unload
                    live_rt = self.registry.get(pid)
                    if live_rt is None or live_rt.status != "active" or live_rt is not rt:
                        continue
                    outcome = fetch_results[pid]
                    fetch_ok = outcome["fetch_ok"]
                    status = outcome["status"]
                    err_msg = outcome["err_msg"]
                    collected = outcome["collected"]

                    added = 0
                    removed = 0
                    if fetch_ok:
                        self._model_cache[pid] = collected
                        defaults = rt.instance.get_pricing_defaults()
                        plugin_routes = routes_by_plugin.get(pid, [])
                        existing_map: dict[tuple[str, str], ModelRoute] = {
                            (r.public_model_id, r.upstream_model_id): r for r in plugin_routes
                        }
                        live_ids = {m.id for m in collected}
                        for m in collected:
                            key = (m.id, m.id)
                            existing = existing_map.get(key)
                            if existing is None:
                                session.add(
                                    ModelRoute(
                                        public_model_id=m.id,
                                        plugin_id=pid,
                                        upstream_model_id=m.id,
                                        region=m.region or "default",
                                        priority=10,
                                        weight=10,
                                        enabled=True,
                                        is_free_model=m.is_free_model,
                                        pricing_json=defaults.get(m.id, {}),
                                    )
                                )
                                existing_map[key] = None  # type: ignore[assignment]
                                added += 1
                            else:
                                existing.is_free_model = m.is_free_model
                                existing.region = m.region or existing.region
                        if prune_stale:
                            for r in plugin_routes:
                                if (
                                    r.public_model_id == r.upstream_model_id
                                    and r.upstream_model_id not in live_ids
                                ):
                                    await session.delete(r)
                                    removed += 1
                        total_added += added
                        total_removed += removed
                        per_plugin_state[pid] = {
                            "count": len(collected),
                            "status": status,
                            "added": added,
                            "removed": removed,
                            "error": None,
                            "synced_at": now_iso,
                        }
                        if trigger != "startup" or added > 0 or removed > 0:
                            msg = (
                                f"模型热同步完成（{len(collected)} 个在线，新增 {added}，清理 {removed}）"
                                if status == "ok"
                                else f"无可用账号，当前在线模型 0（清理 {removed}）"
                            )
                            log_rows.append(
                                self.plugin_logs.build_record(
                                    pid,
                                    "models.sync",
                                    msg,
                                    level="info",
                                    status="ok",
                                    detail={
                                        "trigger": trigger,
                                        "status": status,
                                        "count": len(collected),
                                        "added": added,
                                        "removed": removed,
                                    },
                                )
                            )
                    else:
                        prev_count = len(self._model_cache.get(pid, []))
                        per_plugin_state[pid] = {
                            "count": prev_count,
                            "status": "error",
                            "added": 0,
                            "removed": 0,
                            "error": err_msg,
                            "synced_at": now_iso,
                        }
                        log_rows.append(
                            self.plugin_logs.build_record(
                                pid,
                                "models.sync",
                                f"模型热同步失败：{err_msg}",
                                level="warning",
                                status="error",
                                detail={"trigger": trigger, "error": err_msg},
                            )
                        )

                if log_rows:
                    session.add_all(log_rows)
                await session.commit()

            total_models = sum(len(v) for v in self._model_cache.values())
            self._model_sync_state = {
                "last_sync_at": now_iso,
                "last_trigger": trigger,
                "total_models": total_models,
                "added": total_added,
                "removed": total_removed,
                "per_plugin": per_plugin_state,
            }
            return {
                "ok": True,
                "added": total_added,
                "removed": total_removed,
                "total_models": total_models,
                "synced_at": now_iso,
                "trigger": trigger,
                "per_plugin": per_plugin_state,
            }

    async def sync_model_routes_from_plugins(self, *, force: bool = False) -> int:
        res = await self.sync_plugin_models(force=force, trigger="manual")
        return int(res["added"])

    async def list_models_for_auth(self, auth: AuthContext, *, refresh: bool = False) -> list[dict[str, Any]]:
        if refresh:
            await self.sync_plugin_models(force=True, trigger="manual")
        async with self.db.session() as session:
            routes = (
                await session.execute(select(ModelRoute).where(ModelRoute.enabled.is_(True)))
            ).scalars().all()

        result: dict[str, dict[str, Any]] = {}
        allowed_plugins = (
            set(auth.group.allowed_plugins)
            if auth.group and auth.group.allowed_plugins is not None
            else None
        )
        allowed_group_models = (
            set(auth.group.allowed_models)
            if auth.group and auth.group.allowed_models is not None
            else None
        )
        allowed_tok_models = (
            set(auth.token.allowed_models)
            if auth.token and auth.token.allowed_models is not None
            else None
        )

        for r in routes:
            if allowed_plugins is not None and r.plugin_id not in allowed_plugins:
                continue
            if allowed_group_models is not None and r.public_model_id not in allowed_group_models:
                continue
            if allowed_tok_models is not None and r.public_model_id not in allowed_tok_models:
                continue
            rt = self.registry.get(r.plugin_id)
            if rt is None or rt.status != "active":
                continue
            if r.public_model_id not in result:
                result[r.public_model_id] = {
                    "id": r.public_model_id,
                    "object": "model",
                    "created": 1735000000,
                    "owned_by": r.plugin_id,
                    "is_free_model": r.is_free_model,
                }

        # Fallback: also expose live plugin catalog models not yet mapped in DB
        if not routes:
            for rt in self.registry.active():
                if allowed_plugins is not None and rt.manifest.id not in allowed_plugins:
                    continue
                for m in await self.fetch_plugin_models(rt.manifest.id, force=refresh):
                    if allowed_group_models is not None and m.id not in allowed_group_models:
                        continue
                    if allowed_tok_models is not None and m.id not in allowed_tok_models:
                        continue
                    result.setdefault(
                        m.id,
                        {
                            "id": m.id,
                            "object": "model",
                            "created": 1735000000,
                            "owned_by": rt.manifest.id,
                            "display_name": m.display_name or m.id,
                            "context_window": m.context_window,
                            "max_output_tokens": m.max_output_tokens,
                            "supports_tools": m.supports_tools,
                            "supports_reasoning": m.supports_reasoning,
                            "supports_vision": m.supports_vision,
                            "reasoning_efforts": m.reasoning_efforts,
                            "is_free_model": m.is_free_model,
                        },
                    )
        return sorted(result.values(), key=lambda x: x["id"])

    async def refresh_prometheus_gauges(self) -> None:
        snap = self.concurrency.snapshot()
        self.metrics.concurrency_queued.set(int(snap["queued"]))
        plugin_active = snap["plugin_active"]
        for rt in self.registry.all():
            pid = rt.manifest.id
            self.metrics.concurrency_active.labels(plugin=pid).set(
                int(plugin_active.get(pid, 0)) if isinstance(plugin_active, dict) else 0
            )
            accounts = await self.pool.list_account_contexts(pid, enabled_only=True)
            counts: dict[str, int] = {}
            for r in rt.manifest.regions:
                counts[r] = 0
            for acc in accounts:
                if not acc.reauth_required:
                    counts[acc.region] = counts.get(acc.region, 0) + 1
            for region, cnt in counts.items():
                self.metrics.accounts_healthy.labels(plugin=pid, region=region).set(cnt)
