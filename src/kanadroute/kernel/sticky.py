"""Sticky session router using FNV-1a 32-bit hashing with TTL eviction."""

from __future__ import annotations

import threading
import time
from typing import Any


def fnv1a_32(text: str) -> int:
    h = 0x811C9DC5
    for b in text.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def extract_session_key(body: dict[str, Any], headers: dict[str, str]) -> str | None:
    for hk in ("x-session-affinity", "x-opencode-session", "x-session-id", "x-opencode-session-id"):
        val = headers.get(hk)
        if val and val.strip():
            return val.strip()[:128]
    meta = body.get("metadata")
    if isinstance(meta, dict):
        for mk in ("conversation_id", "conversationId", "user_id"):
            val = meta.get(mk)
            if isinstance(val, str) and val.strip():
                return val.strip()[:128]
    for bk in ("prompt_cache_key", "conversation_id", "conversationId"):
        val = body.get(bk)
        if isinstance(val, str) and val.strip():
            return val.strip()[:128]
    return None


class StickyRouter:
    """Maps conversation session keys to preferred account IDs."""

    def __init__(self, ttl_seconds: float = 1800.0) -> None:
        self.ttl_seconds = ttl_seconds
        self._bindings: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def get(self, key: str | None) -> str | None:
        if not key:
            return None
        with self._lock:
            entry = self._bindings.get(key)
            if not entry:
                return None
            account_id, last_active = entry
            if time.monotonic() - last_active > self.ttl_seconds:
                self._bindings.pop(key, None)
                return None
            return account_id

    def bind(self, key: str | None, account_id: str) -> None:
        if not key:
            return
        with self._lock:
            self._bindings[key] = (account_id, time.monotonic())

    def unbind(self, key: str | None, account_id: str | None = None) -> None:
        if not key:
            return
        with self._lock:
            if account_id is None:
                self._bindings.pop(key, None)
            else:
                cur = self._bindings.get(key)
                if cur and cur[0] == account_id:
                    self._bindings.pop(key, None)

    def count(self) -> int:
        with self._lock:
            now = time.monotonic()
            expired = [k for k, (_, ts) in self._bindings.items() if now - ts > self.ttl_seconds]
            for k in expired:
                self._bindings.pop(k, None)
            return len(self._bindings)
