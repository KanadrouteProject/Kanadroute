"""Unified interactive OAuth / onboarding session hub with TTL eviction."""

from __future__ import annotations

import threading
import time

from kanadroute_sdk import AuthFlowSession


class OAuthHub:
    """Tracks ephemeral interactive onboarding sessions across all plugins.

    Fixes the standalone trae2oapi leak by always stamping `_stored_at` on every
    session state transition and evicting expired terminal entries.
    """

    def __init__(self, terminal_ttl_seconds: float = 900.0, max_sessions: int = 256) -> None:
        self.terminal_ttl_seconds = terminal_ttl_seconds
        self.max_sessions = max_sessions
        self._sessions: dict[str, tuple[AuthFlowSession, float]] = {}
        self._lock = threading.Lock()

    def _prune_locked(self, now: float) -> None:
        drop: list[str] = []
        for sid, (sess, stored_at) in self._sessions.items():
            if sess.status == "pending":
                if sess.expires_at and now > sess.expires_at + 60:
                    drop.append(sid)
            elif now - stored_at > self.terminal_ttl_seconds:
                drop.append(sid)
        for sid in drop:
            self._sessions.pop(sid, None)
        while len(self._sessions) > self.max_sessions:
            oldest = min(self._sessions.items(), key=lambda item: item[1][1])[0]
            self._sessions.pop(oldest, None)

    def put(self, session: AuthFlowSession) -> None:
        with self._lock:
            now = time.time()
            if not session.created_at:
                session.created_at = now
            self._sessions[session.session_id] = (session, now)
            self._prune_locked(now)

    def get(self, session_id: str) -> AuthFlowSession | None:
        with self._lock:
            self._prune_locked(time.time())
            entry = self._sessions.get(session_id)
            return entry[0] if entry else None

    def update_status(self, session_id: str, status: str, message: str = "") -> AuthFlowSession | None:
        with self._lock:
            entry = self._sessions.get(session_id)
            if not entry:
                return None
            sess = entry[0].model_copy(update={"status": status, "message": message or entry[0].message})
            self._sessions[session_id] = (sess, time.time())
            return sess

    def remove(self, session_id: str) -> AuthFlowSession | None:
        with self._lock:
            entry = self._sessions.pop(session_id, None)
            return entry[0] if entry else None

    def list_by_plugin(self, plugin_id: str) -> list[AuthFlowSession]:
        with self._lock:
            self._prune_locked(time.time())
            return [s for s, _ in self._sessions.values() if s.plugin_id == plugin_id]
