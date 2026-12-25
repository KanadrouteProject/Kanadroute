"""Async batch task manager with live SSE event streaming."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TaskRecord:
    id: str
    kind: str
    plugin_id: str
    title: str
    status: str = "running"  # running | completed | failed
    total: int = 0
    done: int = 0
    succeeded: int = 0
    failed: int = 0
    results: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "plugin_id": self.plugin_id,
            "title": self.title,
            "status": self.status,
            "total": self.total,
            "done": self.done,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "results": list(self.results),
            "error": self.error,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
        }


class TaskManager:
    """In-memory ring-buffered background batch task runner."""

    def __init__(self, max_keep: int = 100) -> None:
        self.max_keep = max_keep
        self._tasks: dict[str, TaskRecord] = {}
        self._order: deque[str] = deque()
        self._bg_handles: set[asyncio.Task[Any]] = set()
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}

    def create(
        self,
        *,
        kind: str,
        plugin_id: str,
        title: str,
        total: int,
        runner: Callable[[TaskRecord, Callable[[dict[str, Any]], Awaitable[None]]], Awaitable[None]],
    ) -> TaskRecord:
        tid = uuid.uuid4().hex[:16]
        rec = TaskRecord(id=tid, kind=kind, plugin_id=plugin_id, title=title, total=total)
        self._tasks[tid] = rec
        self._order.append(tid)
        while len(self._order) > self.max_keep:
            old_id = self._order.popleft()
            if old_id in self._tasks and self._tasks[old_id].status != "running":
                self._tasks.pop(old_id, None)

        async def _emit(event: dict[str, Any]) -> None:
            for q in list(self._subscribers.get(tid, ())):
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:
                    pass

        async def _run() -> None:
            try:
                await runner(rec, _emit)
                rec.status = "completed"
            except asyncio.CancelledError:
                rec.status = "failed"
                rec.error = "Task cancelled"
            except Exception as exc:
                rec.status = "failed"
                rec.error = str(exc)
            finally:
                rec.finished_at = time.time()
                await _emit(rec.to_dict())

        handle = asyncio.create_task(_run())
        self._bg_handles.add(handle)
        handle.add_done_callback(self._bg_handles.discard)
        return rec

    def get(self, task_id: str) -> TaskRecord | None:
        return self._tasks.get(task_id)

    def list_recent(self, limit: int = 30) -> list[dict[str, Any]]:
        ids = list(reversed(self._order))[:limit]
        return [self._tasks[i].to_dict() for i in ids if i in self._tasks]

    async def subscribe(self, task_id: str) -> AsyncIterator[dict[str, Any]]:
        rec = self._tasks.get(task_id)
        if not rec:
            return
        yield rec.to_dict()
        if rec.status != "running":
            return
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
        self._subscribers.setdefault(task_id, set()).add(q)
        try:
            while True:
                item = await q.get()
                yield item
                if item.get("status") != "running":
                    break
        finally:
            subs = self._subscribers.get(task_id)
            if subs:
                subs.discard(q)
                if not subs:
                    self._subscribers.pop(task_id, None)

    async def shutdown(self) -> None:
        for h in list(self._bg_handles):
            h.cancel()
        if self._bg_handles:
            await asyncio.gather(*self._bg_handles, return_exceptions=True)
