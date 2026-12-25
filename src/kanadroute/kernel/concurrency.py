"""Dynamic multi-level concurrency manager with FIFO queueing and operator cancellation."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

import anyio


@dataclass
class ConcurrencyTicket:
    """Tracks a request's held global/plugin/account concurrency slots and cancel scope."""

    ticket_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    global_held: bool = False
    plugin_id: str | None = None
    plugin_held: bool = False
    account_id: str | None = None
    account_held: bool = False
    cancel_scope: anyio.CancelScope | None = None
    cancelled_by_operator: bool = False


class ConcurrencyManager:
    """Dynamic two-tier concurrency control (global + plugin + per-account) with FIFO queue.

    Unlike static `asyncio.Semaphore`, limits are evaluated dynamically on every
    acquire so runtime config/account edits take effect immediately.
    """

    def __init__(self, max_waiters: int = 128, wait_timeout: float = 60.0) -> None:
        self.max_waiters = max_waiters
        self.wait_timeout = wait_timeout
        self._global_active = 0
        self._plugin_active: dict[str, int] = {}
        self._account_active: dict[str, int] = {}
        self._account_tickets: dict[str, dict[str, ConcurrencyTicket]] = {}
        self._waiters: deque[asyncio.Event] = deque()
        self._lock = asyncio.Lock()

    def snapshot(self) -> dict[str, object]:
        return {
            "global_active": self._global_active,
            "plugin_active": dict(self._plugin_active),
            "account_active": dict(self._account_active),
            "queued": len(self._waiters),
        }

    def active_for_account(self, account_id: str) -> int:
        return self._account_active.get(account_id, 0)

    def active_for_plugin(self, plugin_id: str) -> int:
        return self._plugin_active.get(plugin_id, 0)

    def _can_take_global(self, limit: int) -> bool:
        return limit <= 0 or self._global_active < limit

    def _can_take_plugin(self, plugin_id: str, limit: int) -> bool:
        return limit <= 0 or self._plugin_active.get(plugin_id, 0) < limit

    def _can_take_account(self, account_id: str, limit: int) -> bool:
        return limit <= 0 or self._account_active.get(account_id, 0) < limit

    def _wake_waiters(self) -> None:
        if self._waiters:
            self._waiters[0].set()

    async def notify(self) -> None:
        async with self._lock:
            self._wake_waiters()

    async def try_admit_global(self, ticket: ConcurrencyTicket, global_limit: int) -> bool:
        async with self._lock:
            if ticket.global_held:
                return True
            if not self._can_take_global(global_limit):
                return False
            self._global_active += 1
            ticket.global_held = True
            return True

    async def try_bind_account(
        self,
        ticket: ConcurrencyTicket,
        plugin_id: str,
        plugin_limit: int,
        account_id: str,
        account_limit: int,
    ) -> bool:
        async with self._lock:
            if ticket.account_held and ticket.account_id == account_id:
                return True
            if ticket.account_held:
                self._unbind_locked(ticket)
            if not self._can_take_plugin(plugin_id, plugin_limit):
                return False
            if not self._can_take_account(account_id, account_limit):
                return False
            self._plugin_active[plugin_id] = self._plugin_active.get(plugin_id, 0) + 1
            self._account_active[account_id] = self._account_active.get(account_id, 0) + 1
            ticket.plugin_id = plugin_id
            ticket.plugin_held = True
            ticket.account_id = account_id
            ticket.account_held = True
            self._account_tickets.setdefault(account_id, {})[ticket.ticket_id] = ticket
            return True

    async def unbind_account(self, ticket: ConcurrencyTicket) -> None:
        async with self._lock:
            self._unbind_locked(ticket)
            self._wake_waiters()

    def _unbind_locked(self, ticket: ConcurrencyTicket) -> None:
        if ticket.plugin_held and ticket.plugin_id:
            cur = self._plugin_active.get(ticket.plugin_id, 0) - 1
            if cur <= 0:
                self._plugin_active.pop(ticket.plugin_id, None)
            else:
                self._plugin_active[ticket.plugin_id] = cur
            ticket.plugin_held = False
        if ticket.account_held and ticket.account_id:
            cur = self._account_active.get(ticket.account_id, 0) - 1
            if cur <= 0:
                self._account_active.pop(ticket.account_id, None)
            else:
                self._account_active[ticket.account_id] = cur
            bucket = self._account_tickets.get(ticket.account_id)
            if bucket:
                bucket.pop(ticket.ticket_id, None)
                if not bucket:
                    self._account_tickets.pop(ticket.account_id, None)
            ticket.account_held = False
            ticket.account_id = None

    async def release(self, ticket: ConcurrencyTicket) -> None:
        async with self._lock:
            self._unbind_locked(ticket)
            if ticket.global_held:
                self._global_active = max(0, self._global_active - 1)
                ticket.global_held = False
            self._wake_waiters()

    async def wait_for_slot(
        self,
        *,
        timeout: float | None = None,
        is_disconnected=None,
    ) -> bool:
        """Park in FIFO queue until woken, timed out, or client disconnects."""
        wait_limit = self.wait_timeout if timeout is None else timeout
        ev = asyncio.Event()
        async with self._lock:
            if len(self._waiters) >= self.max_waiters:
                return False
            self._waiters.append(ev)
        deadline = time.monotonic() + wait_limit
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                if is_disconnected is not None and await is_disconnected():
                    return False
                try:
                    await asyncio.wait_for(ev.wait(), timeout=min(remaining, 0.25))
                    return True
                except TimeoutError:
                    continue
        finally:
            async with self._lock:
                try:
                    self._waiters.remove(ev)
                except ValueError:
                    pass
                self._wake_waiters()

    async def cancel_account(self, account_id: str) -> int:
        """Operator cancel of all active requests bound to an account."""
        async with self._lock:
            tickets = list(self._account_tickets.get(account_id, {}).values())
        cancelled = 0
        for ticket in tickets:
            ticket.cancelled_by_operator = True
            if ticket.cancel_scope is not None:
                ticket.cancel_scope.cancel()
                cancelled += 1
        return cancelled
