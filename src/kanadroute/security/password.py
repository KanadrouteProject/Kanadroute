"""Argon2id password hashing and IP brute-force protection."""

from __future__ import annotations

import threading
import time
from collections import defaultdict

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError, Exception):
        return False


class LoginAttemptGuard:
    """In-memory per-IP brute-force lockout (10 failures per 10 minutes)."""

    def __init__(self, max_failures: int = 10, window_seconds: float = 600.0) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def _prune(self, ip: str, now: float) -> list[float]:
        cutoff = now - self.window_seconds
        entries = [ts for ts in self._failures.get(ip, []) if ts >= cutoff]
        if entries:
            self._failures[ip] = entries
        else:
            self._failures.pop(ip, None)
        return entries

    def is_locked(self, ip: str) -> bool:
        with self._lock:
            return len(self._prune(ip, time.monotonic())) >= self.max_failures

    def record_failure(self, ip: str) -> None:
        with self._lock:
            now = time.monotonic()
            entries = self._prune(ip, now)
            entries.append(now)
            self._failures[ip] = entries

    def reset(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)
