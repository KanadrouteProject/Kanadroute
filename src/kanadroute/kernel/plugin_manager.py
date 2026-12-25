"""Plugin lifecycle manager: discover, hot-load, drain, reload, upgrade, rollback, uninstall."""

from __future__ import annotations

import asyncio
import importlib
import logging
import shutil
import sys
from pathlib import Path
from typing import Any

from kanadroute_sdk import PluginManifest, ProviderPlugin
from pydantic import BaseModel
from sqlalchemy import delete, select

from ..db.engine import Database
from ..db.models import ModelRoute, PluginConfig, PluginRecord
from ..security.redact import SecretRedactor
from .account_store import JsonAccountStore
from .alerts import AlertService
from .context_impl import ScopedKernelContext
from .http_factory import create_http_client
from .plugin_installer import (
    InstalledPackage,
    PluginInstallError,
    find_missing_dependencies,
    install_missing_dependencies,
    install_zip_archive,
)
from .plugin_registry import PluginRegistry, PluginRuntime
from .pool import AccountPool
from .scheduler import KernelScheduler
from .wal_journal import FileWalJournal

logger = logging.getLogger(__name__)


class PluginManager:
    """Coordinates discovery, DB records, isolated module loading, and zero-downtime hot swaps."""

    def __init__(
        self,
        *,
        db: Database,
        registry: PluginRegistry,
        pool: AccountPool,
        account_store: JsonAccountStore,
        scheduler: KernelScheduler,
        redactor: SecretRedactor,
        alerts: AlertService,
        builtin_dir: Path,
        data_dir: Path,
        extra_plugins_dir: Path | None = None,
        drain_timeout: float = 15.0,
        pool_change_hook=None,
        plugin_logs=None,
        on_plugin_changed=None,
    ) -> None:
        self._db = db
        self.registry = registry
        self._pool = pool
        self._account_store = account_store
        self._scheduler = scheduler
        self._redactor = redactor
        self._alerts = alerts
        self.builtin_dir = builtin_dir
        self.extra_plugins_dir = extra_plugins_dir
        self.data_dir = data_dir
        self.plugins_data_dir = data_dir / "plugins"
        self.plugins_data_dir.mkdir(parents=True, exist_ok=True)
        self.drain_timeout = drain_timeout
        self._pool_change_hook = pool_change_hook
        self._plugin_logs = plugin_logs
        self._on_plugin_changed = on_plugin_changed
        self._lifecycle_lock = asyncio.Lock()

    async def _notify_plugin_changed(self, plugin_id: str, event: str) -> None:
        if self._on_plugin_changed is None:
            return
        try:
            await self._on_plugin_changed(plugin_id, event)
        except Exception as exc:
            logger.warning("on_plugin_changed(%s, %s) failed: %s", plugin_id, event, exc)

    async def _log(
        self,
        plugin_id: str,
        action: str,
        message: str,
        *,
        level: str = "info",
        status: str = "ok",
        detail: dict[str, Any] | None = None,
    ) -> None:
        if self._plugin_logs is not None:
            await self._plugin_logs.record(
                plugin_id, action, message, level=level, status=status, detail=detail
            )

    async def refresh_builtin_plugins(self) -> None:
        """Rescan `plugins/` so newly dropped builtin plugins appear even before a restart."""
        await self._sync_builtin_records()
        async with self._db.session() as session:
            records = (await session.execute(select(PluginRecord))).scalars().all()
        for rec in records:
            if rec.source != "builtin" or not rec.enabled or self.registry.get(rec.id) is not None:
                continue
            try:
                await self.load_plugin(rec.id)
            except Exception as exc:
                logger.warning("Failed to load builtin plugin '%s' during refresh: %s", rec.id, exc)
                await self._set_record_status(rec.id, "error", str(exc))

    async def bootstrap(self) -> None:
        """Discover built-in plugins and load all enabled built-in + uploaded plugins."""
        await self._sync_builtin_records()
        async with self._db.session() as session:
            records = (await session.execute(select(PluginRecord))).scalars().all()
        for rec in records:
            if rec.enabled:
                try:
                    await self.load_plugin(rec.id)
                except Exception as exc:
                    logger.warning("Failed to load plugin '%s' on bootstrap: %s", rec.id, exc)
                    await self._set_record_status(rec.id, "error", str(exc))
                    await self._log(
                        rec.id,
                        "lifecycle.load",
                        f"启动加载插件失败：{exc}",
                        level="error",
                        status="error",
                        detail={"version": rec.version, "source": rec.source},
                    )

    def _deps_target_dir(self, plugin_id: str, install_dir: Path, source: str) -> Path:
        if source == "uploaded":
            return install_dir / ".deps"
        return self.plugins_data_dir / plugin_id / ".deps"

    def _deps_search_dirs(self, plugin_id: str, install_dir: Path, source: str) -> list[Path]:
        primary = self._deps_target_dir(plugin_id, install_dir, source)
        fallback = install_dir / ".deps"
        if primary == fallback:
            return [primary]
        return [primary, fallback]

    async def _sync_builtin_records(self) -> None:
        if self.builtin_dir.is_dir():
            for plugin_id in ("qodercn", "codearts", "traecn", "workbuddy", "apiconnector"):
                plugin_dir = self.builtin_dir / plugin_id
                if not (plugin_dir / "plugin.toml").is_file():
                    logger.warning(
                        "Builtin plugin '%s' is missing from %s. Run: git submodule update --init --recursive",
                        plugin_id,
                        plugin_dir,
                    )
        scan_dirs = [d for d in (self.builtin_dir, self.extra_plugins_dir) if d is not None and d.is_dir()]
        for scan_dir in scan_dirs:
            for child in sorted(scan_dir.iterdir()):
                manifest_file = child / "plugin.toml"
                if not child.is_dir() or not manifest_file.is_file():
                    continue
                try:
                    manifest = PluginManifest.from_toml_file(manifest_file)
                except Exception as exc:
                    logger.warning("Skipping invalid builtin plugin %s: %s", child.name, exc)
                    continue
                async with self._db.session() as session:
                    existing = await session.get(PluginRecord, manifest.id)
                    if existing is None:
                        session.add(
                            PluginRecord(
                                id=manifest.id,
                                name=manifest.name,
                                version=manifest.version,
                                source="builtin",
                                install_path=str(child.resolve()),
                                enabled=True,
                                status="active",
                                manifest_json=manifest.model_dump(mode="json"),
                            )
                        )
                    elif existing.source == "builtin":
                        existing.name = manifest.name
                        existing.version = manifest.version
                        existing.install_path = str(child.resolve())
                        existing.manifest_json = manifest.model_dump(mode="json")
                    await session.commit()

    async def _set_record_status(
        self, plugin_id: str, status: str, error_message: str | None = None
    ) -> None:
        async with self._db.session() as session:
            rec = await session.get(PluginRecord, plugin_id)
            if rec is not None:
                rec.status = status
                rec.error_message = error_message
                await session.commit()

    def _import_plugin_instance(
        self, plugin_id: str, install_dir: Path, manifest: PluginManifest, source: str
    ) -> tuple[ProviderPlugin, list[str], list[str], Path | None]:
        pkg_dir = (install_dir / manifest.python_package_dir).resolve()
        added_paths: list[str] = []
        primary_deps_dir: Path | None = None

        for deps_dir in self._deps_search_dirs(plugin_id, install_dir, source):
            if deps_dir.is_dir():
                if primary_deps_dir is None:
                    primary_deps_dir = deps_dir
                dp = str(deps_dir.resolve())
                if dp not in sys.path:
                    sys.path.insert(0, dp)
                    added_paths.append(dp)
        pp = str(pkg_dir)
        if pp not in sys.path:
            sys.path.insert(0, pp)
            added_paths.append(pp)

        mod_name, cls_name = manifest.entry_point.split(":", 1)
        top_pkg = mod_name.split(".", 1)[0]
        before_modules = set(sys.modules.keys())

        # Ensure clean fresh import for reloads
        for m in [k for k in list(sys.modules.keys()) if k == top_pkg or k.startswith(f"{top_pkg}.")]:
            sys.modules.pop(m, None)
        importlib.invalidate_caches()

        mod = importlib.import_module(mod_name)
        cls = getattr(mod, cls_name)
        if not isinstance(cls, type) or not issubclass(cls, ProviderPlugin):
            raise TypeError(f"{manifest.entry_point} does not subclass ProviderPlugin")
        instance = cls(manifest)

        loaded_modules = sorted(
            (set(sys.modules.keys()) - before_modules)
            | {k for k in sys.modules if k == top_pkg or k.startswith(f"{top_pkg}.")}
        )
        return instance, loaded_modules, added_paths, primary_deps_dir

    async def _load_config_for(self, plugin_id: str, config_model: type[BaseModel]) -> BaseModel:
        async with self._db.session() as session:
            row = await session.get(PluginConfig, plugin_id)
            raw = dict(row.config_json) if row and isinstance(row.config_json, dict) else {}
        try:
            return config_model.model_validate(raw)
        except Exception:
            return config_model()

    async def load_plugin(self, plugin_id: str) -> PluginRuntime:
        async with self._lifecycle_lock:
            rt = await self._load_plugin_locked(plugin_id)
        await self._notify_plugin_changed(plugin_id, "loaded")
        return rt

    async def _load_plugin_locked(self, plugin_id: str) -> PluginRuntime:
        async with self._db.session() as session:
            rec = await session.get(PluginRecord, plugin_id)
        if rec is None:
            raise PluginInstallError(f"Plugin '{plugin_id}' not found")
        install_dir = Path(rec.install_path)
        manifest = PluginManifest.from_toml_file(install_dir / "plugin.toml")
        missing = find_missing_dependencies(
            manifest.dependencies,
            extra_paths=self._deps_search_dirs(plugin_id, install_dir, rec.source),
        )
        if missing:
            raise PluginInstallError(
                "缺少依赖：" + "、".join(missing) + "。请在插件中心安装依赖后再加载。"
            )

        if self.registry.get(plugin_id) is not None:
            await self._unload_plugin_locked(plugin_id)

        instance, mod_names, added_paths, deps_dir = self._import_plugin_instance(
            plugin_id, install_dir, manifest, rec.source
        )
        cfg = await self._load_config_for(plugin_id, instance.get_config_model())
        http_client = create_http_client(instance.get_http_profile())

        plugin_data_dir = self.plugins_data_dir / plugin_id / "state"
        plugin_data_dir.mkdir(parents=True, exist_ok=True)
        accounts_dir = self._account_store.plugin_accounts_dir(plugin_id)
        accounts_dir.mkdir(parents=True, exist_ok=True)

        runtime = PluginRuntime(
            manifest=manifest,
            instance=instance,
            config=cfg,
            http_client=http_client,
            install_dir=install_dir,
            source=rec.source,
            module_names=mod_names,
            added_sys_paths=added_paths,
            deps_dir=deps_dir,
        )
        ctx = ScopedKernelContext(
            plugin_id=plugin_id,
            data_dir=plugin_data_dir,
            accounts_dir=accounts_dir,
            http_client=http_client,
            config_getter=lambda rt=runtime: rt.config,
            pool=self._pool,
            wal_journal=FileWalJournal(self.plugins_data_dir, plugin_id),
            redactor=self._redactor,
            alerts=self._alerts,
            pool_change_hook=self._pool_change_hook,
            plugin_logs=self._plugin_logs,
        )
        await instance.on_load(ctx)

        # Register existing account secrets for redaction
        try:
            accounts = await self._pool.list_account_contexts(plugin_id)
            secret_vals = _collect_secret_strings(accounts)
            if secret_vals:
                self._redactor.register(secret_vals)
        except Exception:
            pass

        self.registry.set(runtime)
        self._scheduler.register_plugin_jobs(
            plugin_id,
            instance.get_scheduled_jobs(),
            instance.run_scheduled_job,
        )
        await self._set_record_status(plugin_id, "active", None)
        await self._log(
            plugin_id,
            "lifecycle.load",
            f"已加载插件 v{manifest.version}（{'内置' if rec.source == 'builtin' else '上传'}）",
            detail={"version": manifest.version, "source": rec.source},
        )
        logger.info("Loaded plugin '%s' v%s (%s)", plugin_id, manifest.version, rec.source)
        return runtime

    async def unload_plugin(self, plugin_id: str) -> None:
        async with self._lifecycle_lock:
            await self._unload_plugin_locked(plugin_id)
        await self._notify_plugin_changed(plugin_id, "unloaded")

    async def _unload_plugin_locked(self, plugin_id: str) -> None:
        rt = self.registry.get(plugin_id)
        if rt is None:
            return
        rt.draining = True
        try:
            await asyncio.wait_for(rt.drain_event.wait(), timeout=self.drain_timeout)
        except TimeoutError:
            logger.warning("Drain timed out for plugin '%s' (%d in flight)", plugin_id, rt.in_flight)

        self._scheduler.remove_plugin_jobs(plugin_id)
        try:
            await rt.instance.on_unload()
        except Exception as exc:
            logger.warning("Error during on_unload for '%s': %s", plugin_id, exc)
        try:
            await rt.http_client.aclose()
        except Exception:
            pass
        self.registry.pop(plugin_id)

        for mod_name in rt.module_names:
            sys.modules.pop(mod_name, None)
        for p in rt.added_sys_paths:
            try:
                sys.path.remove(p)
            except ValueError:
                pass
        importlib.invalidate_caches()

    async def reload_plugin(self, plugin_id: str) -> PluginRuntime:
        async with self._lifecycle_lock:
            await self._unload_plugin_locked(plugin_id)
            rt = await self._load_plugin_locked(plugin_id)
            await self._log(
                plugin_id,
                "lifecycle.reload",
                f"已完成插件热重载 v{rt.manifest.version}",
                detail={"version": rt.manifest.version},
            )
        await self._notify_plugin_changed(plugin_id, "loaded")
        return rt

    async def set_enabled(self, plugin_id: str, enabled: bool) -> dict[str, Any]:
        async with self._db.session() as session:
            rec = await session.get(PluginRecord, plugin_id)
            if rec is None:
                raise PluginInstallError(f"Plugin '{plugin_id}' not found")
            rec.enabled = enabled
            if not enabled:
                rec.status = "disabled"
                rec.error_message = None
            await session.commit()
        if enabled:
            rt = await self.load_plugin(plugin_id)
            await self._log(
                plugin_id,
                "lifecycle.enable",
                f"已启用插件 v{rt.manifest.version}",
                detail={"version": rt.manifest.version},
            )
            return {"id": plugin_id, "enabled": True, "status": rt.status}
        await self.unload_plugin(plugin_id)
        await self._log(plugin_id, "lifecycle.disable", "已停用并卸载运行时")
        return {"id": plugin_id, "enabled": False, "status": "disabled"}

    async def update_plugin_config(self, plugin_id: str, new_raw: dict[str, Any]) -> BaseModel:
        rt = self.registry.get(plugin_id)
        if rt is None:
            raise PluginInstallError(f"Plugin '{plugin_id}' is not loaded")
        old_cfg = rt.config
        cfg_model = rt.instance.get_config_model()
        new_cfg = cfg_model.model_validate(new_raw)

        async with self._db.session() as session:
            row = await session.get(PluginConfig, plugin_id)
            if row is None:
                session.add(PluginConfig(plugin_id=plugin_id, config_json=new_cfg.model_dump(mode="json")))
            else:
                row.config_json = new_cfg.model_dump(mode="json")
            await session.commit()

        rt.config = new_cfg
        await rt.instance.on_config_updated(old_cfg, new_cfg)
        self._scheduler.register_plugin_jobs(
            plugin_id,
            rt.instance.get_scheduled_jobs(),
            rt.instance.run_scheduled_job,
        )
        await self._log(
            plugin_id,
            "config.update",
            "插件配置已热更新",
            detail={"keys": sorted(new_raw.keys())},
        )
        return new_cfg

    async def install_uploaded_zip(
        self, archive_bytes: bytes, *, allow_uv_install: bool = True
    ) -> dict[str, Any]:
        pkg: InstalledPackage = await asyncio.to_thread(
            install_zip_archive,
            archive_bytes,
            plugins_data_dir=self.plugins_data_dir,
            allow_uv_install=allow_uv_install,
        )
        manifest = pkg.manifest
        restart_required = False

        async with self._lifecycle_lock:
            existing_rt = self.registry.get(manifest.id)
            if existing_rt is not None and (existing_rt.has_native_extensions or pkg.has_native_extensions):
                restart_required = True

            async with self._db.session() as session:
                rec = await session.get(PluginRecord, manifest.id)
                if rec is None:
                    rec = PluginRecord(
                        id=manifest.id,
                        name=manifest.name,
                        version=manifest.version,
                        source="uploaded",
                        install_path=str(pkg.install_dir.resolve()),
                        sha256=pkg.sha256,
                        enabled=True,
                        status="restart_required" if restart_required else "active",
                        manifest_json=manifest.model_dump(mode="json"),
                    )
                    session.add(rec)
                else:
                    rec.prev_version = rec.version
                    rec.prev_install_path = rec.install_path
                    rec.name = manifest.name
                    rec.version = manifest.version
                    rec.source = "uploaded"
                    rec.install_path = str(pkg.install_dir.resolve())
                    rec.sha256 = pkg.sha256
                    rec.enabled = True
                    rec.status = "restart_required" if restart_required else "active"
                    rec.error_message = None
                    rec.manifest_json = manifest.model_dump(mode="json")
                await session.commit()

            if not restart_required:
                try:
                    rt = await self._load_plugin_locked(manifest.id)
                    rt.has_native_extensions = pkg.has_native_extensions
                except Exception as exc:
                    await self._set_record_status(manifest.id, "error", str(exc))
                    await self._log(
                        manifest.id,
                        "lifecycle.upload",
                        f"上传插件热加载失败：{exc}",
                        level="error",
                        status="error",
                        detail={"version": manifest.version, "sha256": pkg.sha256},
                    )
                    raise PluginInstallError(f"Installed but failed to hot-load: {exc}", log=pkg.preflight_log) from exc

        await self._log(
            manifest.id,
            "lifecycle.upload",
            f"已上传安装插件 v{manifest.version}",
            detail={
                "version": manifest.version,
                "sha256": pkg.sha256,
                "restart_required": restart_required,
            },
        )
        if not restart_required:
            await self._notify_plugin_changed(manifest.id, "loaded")
        return {
            "id": manifest.id,
            "name": manifest.name,
            "version": manifest.version,
            "sha256": pkg.sha256,
            "installed_deps": pkg.installed_deps,
            "has_native_extensions": pkg.has_native_extensions,
            "restart_required": restart_required,
            "preflight_log": pkg.preflight_log,
        }

    async def rollback_plugin(self, plugin_id: str) -> dict[str, Any]:
        async with self._lifecycle_lock:
            async with self._db.session() as session:
                rec = await session.get(PluginRecord, plugin_id)
                if rec is None:
                    raise PluginInstallError(f"Plugin '{plugin_id}' not found")
                if not rec.prev_install_path or not rec.prev_version:
                    raise PluginInstallError(f"Plugin '{plugin_id}' has no previous version to roll back to")
                prev_dir = Path(rec.prev_install_path)
                if not prev_dir.is_dir():
                    raise PluginInstallError(f"Previous version directory missing: {prev_dir}")

                cur_ver, cur_path = rec.version, rec.install_path
                rec.version = rec.prev_version
                rec.install_path = rec.prev_install_path
                rec.prev_version = cur_ver
                rec.prev_install_path = cur_path
                rec.manifest_json = PluginManifest.from_toml_file(prev_dir / "plugin.toml").model_dump(
                    mode="json"
                )
                rec.status = "active"
                rec.error_message = None
                await session.commit()

            rt = await self._load_plugin_locked(plugin_id)
            await self._log(
                plugin_id,
                "lifecycle.rollback",
                f"已回滚插件至 v{rt.manifest.version}",
                detail={"version": rt.manifest.version},
            )
            result = {"id": plugin_id, "version": rt.manifest.version, "status": rt.status}
        await self._notify_plugin_changed(plugin_id, "loaded")
        return result

    async def uninstall_plugin(self, plugin_id: str, *, delete_accounts: bool = False) -> None:
        async with self._lifecycle_lock:
            async with self._db.session() as session:
                rec = await session.get(PluginRecord, plugin_id)
                if rec is None:
                    raise PluginInstallError(f"Plugin '{plugin_id}' not found")
                if rec.source == "builtin":
                    raise PluginInstallError("Built-in plugins cannot be uninstalled; disable instead")

            await self._unload_plugin_locked(plugin_id)

            async with self._db.session() as session:
                await session.execute(delete(ModelRoute).where(ModelRoute.plugin_id == plugin_id))
                await session.execute(delete(PluginRecord).where(PluginRecord.id == plugin_id))
                await session.commit()

            plugin_dir = self.plugins_data_dir / plugin_id
            if delete_accounts:
                await self._account_store.delete_plugin_accounts(plugin_id)
                if plugin_dir.is_dir():
                    shutil.rmtree(plugin_dir, ignore_errors=True)
            else:
                versions_dir = plugin_dir / "versions"
                if versions_dir.is_dir():
                    shutil.rmtree(versions_dir, ignore_errors=True)
            await self._log(
                plugin_id,
                "lifecycle.uninstall",
                "已卸载插件" + ("（同步删除账号）" if delete_accounts else "（保留账号）"),
                level="warning",
                detail={"delete_accounts": delete_accounts},
            )
        await self._notify_plugin_changed(plugin_id, "unloaded")

    def inspect_plugin_files(self, rec: PluginRecord) -> dict[str, Any]:
        install_dir = Path(rec.install_path)
        homepage = ""
        dependencies: list[str] = []
        missing: list[str] = []
        if isinstance(rec.manifest_json, dict):
            homepage = str(rec.manifest_json.get("homepage") or "")
            raw_deps = rec.manifest_json.get("dependencies") or []
            if isinstance(raw_deps, list):
                dependencies = [str(x) for x in raw_deps]
        manifest_path = install_dir / "plugin.toml"
        if manifest_path.is_file():
            try:
                manifest = PluginManifest.from_toml_file(manifest_path)
                homepage = manifest.homepage or homepage
                dependencies = list(manifest.dependencies)
            except Exception:
                pass
        try:
            missing = find_missing_dependencies(
                dependencies,
                extra_paths=self._deps_search_dirs(rec.id, install_dir, rec.source),
            )
        except PluginInstallError:
            missing = list(dependencies)
        readme_path = next(
            (p for p in (install_dir / "README.md", install_dir / "readme.md") if p.is_file()),
            None,
        )
        return {
            "homepage": homepage,
            "dependencies": dependencies,
            "missing_deps": missing,
            "needs_deps_install": bool(missing),
            "has_readme": readme_path is not None,
        }

    def read_plugin_readme(self, rec: PluginRecord) -> str:
        install_dir = Path(rec.install_path)
        for name in ("README.md", "readme.md"):
            path = install_dir / name
            if path.is_file():
                return path.read_text(encoding="utf-8")
        raise PluginInstallError(f"Plugin '{rec.id}' has no README.md")

    async def install_plugin_dependencies(self, plugin_id: str, *, allow_uv_install: bool = True) -> dict[str, Any]:
        async with self._db.session() as session:
            rec = await session.get(PluginRecord, plugin_id)
        if rec is None:
            raise PluginInstallError(f"Plugin '{plugin_id}' not found")
        if not allow_uv_install:
            raise PluginInstallError("当前已禁用 uv 自动安装依赖")
        install_dir = Path(rec.install_path)
        manifest = PluginManifest.from_toml_file(install_dir / "plugin.toml")
        installed = await asyncio.to_thread(
            install_missing_dependencies,
            manifest.dependencies,
            self._deps_target_dir(plugin_id, install_dir, rec.source),
        )
        loaded = False
        if rec.enabled:
            await self.load_plugin(plugin_id)
            loaded = True
        await self._log(
            plugin_id,
            "lifecycle.deps",
            "已安装插件依赖" + (f"：{', '.join(installed)}" if installed else "（无需新增）"),
            detail={"installed": installed, "loaded": loaded},
        )
        return {"id": plugin_id, "installed": installed, "loaded": loaded}

    async def shutdown_all(self) -> None:
        for rt in list(self.registry.all()):
            try:
                await self.unload_plugin(rt.manifest.id)
            except Exception:
                pass


def _collect_secret_strings(accounts: list[Any]) -> list[str]:
    vals: list[str] = []
    for acc in accounts:
        for k, v in (acc.secrets or {}).items():
            if isinstance(v, str) and len(v) >= 8 and k.lower() not in ("region", "kind", "domain", "email"):
                vals.append(v)
    return vals
