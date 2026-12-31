"""Timezone-aware scheduler supporting cron, interval, live reschedule, and plugin lifecycle."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from kanadroute_sdk import ScheduledJobSpec

logger = logging.getLogger(__name__)


def safe_zoneinfo(tz_name: str) -> ZoneInfo | timezone:
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return timezone.utc


class KernelScheduler:
    """Unified background scheduler hosting plugin-declared cron/interval jobs."""

    def __init__(self, plugin_logs=None) -> None:
        self._scheduler: AsyncIOScheduler | None = None
        self._jobs: dict[str, dict[str, Any]] = {}
        self._started = False
        self._plugin_logs = plugin_logs

    def start(self) -> None:
        if self._started:
            return
        self._scheduler = AsyncIOScheduler()
        self._scheduler.start()
        self._started = True

    async def stop(self) -> None:
        if self._scheduler is not None and self._started:
            self._scheduler.shutdown(wait=False)
        self._scheduler = None
        self._started = False
        self._jobs.clear()

    def register_plugin_jobs(
        self,
        plugin_id: str,
        specs: list[ScheduledJobSpec],
        runner,
    ) -> None:
        """Replace all scheduled jobs belonging to `plugin_id`."""
        prefix = f"{plugin_id}:"
        prev_jobs = {k: dict(v) for k, v in self._jobs.items() if k.startswith(prefix)}
        self.remove_plugin_jobs(plugin_id)
        if not self._started or self._scheduler is None:
            return

        for spec in specs:
            full_id = f"{plugin_id}:{spec.id}"
            prev = prev_jobs.get(full_id, {})
            meta: dict[str, Any] = {
                "full_id": full_id,
                "plugin_id": plugin_id,
                "id": spec.id,
                "label": spec.label,
                "trigger": spec.trigger,
                "cron": spec.cron,
                "interval_seconds": spec.interval_seconds,
                "timezone": spec.timezone,
                "enabled": spec.enabled,
                "last_run_at": prev.get("last_run_at"),
                "last_error": prev.get("last_error"),
                "last_result": prev.get("last_result"),
            }
            self._jobs[full_id] = meta
            if not spec.enabled:
                continue

            trigger = None
            if spec.trigger == "cron" and spec.cron:
                try:
                    trigger = CronTrigger.from_crontab(
                        spec.cron, timezone=safe_zoneinfo(spec.timezone)
                    )
                except Exception as exc:
                    meta["last_error"] = f"Invalid cron '{spec.cron}': {exc}"
                    logger.warning("Failed to parse cron for %s: %s", full_id, exc)
                    continue
            elif spec.trigger == "interval" and spec.interval_seconds:
                trigger = IntervalTrigger(seconds=max(5, int(spec.interval_seconds)))
            else:
                continue

            async def _exec(
                jid: str = spec.id,
                fid: str = full_id,
                pid: str = plugin_id,
                jlabel: str = spec.label,
                run=runner,
            ) -> None:
                info = self._jobs.get(fid)
                if info is not None:
                    info["last_run_at"] = datetime.now(timezone.utc).isoformat()
                try:
                    res = await run(jid)
                    if info is not None:
                        info["last_result"] = res
                        info["last_error"] = None
                    if self._plugin_logs is not None:
                        await self._plugin_logs.record(
                            pid,
                            "job.run",
                            f"定时任务「{jlabel}」执行完成",
                            level="info",
                            status="ok",
                            detail={"job_id": jid, "result": res},
                        )
                except Exception as exc:
                    logger.warning("Scheduled job %s failed: %s", fid, exc)
                    if info is not None:
                        info["last_error"] = str(exc)
                    if self._plugin_logs is not None:
                        await self._plugin_logs.record(
                            pid,
                            "job.run",
                            f"定时任务「{jlabel}」执行失败：{exc}",
                            level="error",
                            status="error",
                            detail={"job_id": jid, "error": str(exc)},
                        )

            add_kwargs: dict[str, Any] = {
                "trigger": trigger,
                "id": full_id,
                "replace_existing": True,
                "max_instances": 1,
                "coalesce": True,
                "misfire_grace_time": 300,
            }
            if spec.run_on_startup:
                add_kwargs["next_run_time"] = datetime.now(timezone.utc)
            job = self._scheduler.add_job(_exec, **add_kwargs)
            logger.info(
                "Scheduled plugin job %s (trigger=%s, next_run_time=%s)",
                full_id,
                trigger,
                job.next_run_time.isoformat() if job.next_run_time else None,
            )

    def remove_plugin_jobs(self, plugin_id: str) -> None:
        prefix = f"{plugin_id}:"
        for full_id in [k for k in list(self._jobs.keys()) if k.startswith(prefix)]:
            self._jobs.pop(full_id, None)
            if self._scheduler is not None:
                try:
                    self._scheduler.remove_job(full_id)
                except Exception:
                    pass

    def register_system_job(
        self,
        job_id: str,
        *,
        label: str,
        interval_seconds: int,
        enabled: bool,
        runner,
        run_on_startup: bool = False,
    ) -> dict[str, Any]:
        """Register or reschedule a kernel-level periodic interval job."""
        full_id = f"system:{job_id}"
        prev = self._jobs.get(full_id, {})
        safe_interval = max(60, int(interval_seconds))
        meta: dict[str, Any] = {
            "full_id": full_id,
            "plugin_id": "system",
            "id": job_id,
            "label": label,
            "trigger": "interval",
            "cron": None,
            "interval_seconds": safe_interval,
            "timezone": "UTC",
            "enabled": bool(enabled),
            "last_run_at": prev.get("last_run_at"),
            "last_error": prev.get("last_error"),
            "last_result": prev.get("last_result"),
        }
        self._jobs[full_id] = meta
        if self._scheduler is not None:
            try:
                self._scheduler.remove_job(full_id)
            except Exception:
                pass
        if not enabled or not self._started or self._scheduler is None:
            return dict(meta)

        async def _exec(
            fid: str = full_id,
            run=runner,
        ) -> None:
            info = self._jobs.get(fid)
            if info is not None:
                info["last_run_at"] = datetime.now(timezone.utc).isoformat()
            try:
                res = await run()
                if info is not None:
                    info["last_result"] = res
                    info["last_error"] = None
            except Exception as exc:
                logger.warning("System scheduled job %s failed: %s", fid, exc)
                if info is not None:
                    info["last_error"] = str(exc)

        add_kwargs: dict[str, Any] = {
            "trigger": IntervalTrigger(seconds=safe_interval),
            "id": full_id,
            "replace_existing": True,
            "max_instances": 1,
            "coalesce": True,
            "misfire_grace_time": 300,
        }
        if run_on_startup:
            add_kwargs["next_run_time"] = datetime.now(timezone.utc)
        self._scheduler.add_job(_exec, **add_kwargs)
        return dict(meta)

    def remove_system_job(self, job_id: str) -> None:
        full_id = f"system:{job_id}"
        self._jobs.pop(full_id, None)
        if self._scheduler is not None:
            try:
                self._scheduler.remove_job(full_id)
            except Exception:
                pass

    def list_jobs(self, plugin_id: str | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for full_id, meta in self._jobs.items():
            if plugin_id and meta["plugin_id"] != plugin_id:
                continue
            item = dict(meta)
            if self._scheduler is not None:
                job = self._scheduler.get_job(full_id)
                if job and job.next_run_time:
                    item["next_run_at"] = job.next_run_time.isoformat()
                else:
                    item["next_run_at"] = None
            out.append(item)
        return out
