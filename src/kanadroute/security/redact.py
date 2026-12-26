"""Dynamic secret redaction filter and safe 422 validation error handler."""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

_SENSITIVE_KV_RE = re.compile(
    r'("(?:access_token|refresh_token|security_token|api_key|password|secret|ak|sk|pat|'
    r'private_key_pem|private_jwk|client_secret|authorization|x-cloudide-token|d)"'
    r'\s*:\s*")([^"]+)(")',
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/=]{12,}", re.IGNORECASE)
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{6,}")

_SENSITIVE_PATH_FRAGMENTS = (
    "/api/auth/",
    "/api/accounts/auth/",
    "/api/accounts/",
    "/api/tokens",
    "/api/alerts",
    "/api/instance",
)


class SecretRedactor:
    """Thread-safe registry of exact secret values and regex patterns to scrub."""

    def __init__(self) -> None:
        self._secrets: set[str] = set()
        self._pattern: re.Pattern[str] | None = None
        self._lock = threading.Lock()

    def register(self, values: list[str]) -> None:
        with self._lock:
            changed = False
            for val in values:
                if val and isinstance(val, str) and len(val) >= 8 and val not in self._secrets:
                    self._secrets.add(val)
                    changed = True
            if changed:
                ordered = sorted(self._secrets, key=len, reverse=True)
                self._pattern = re.compile("|".join(re.escape(s) for s in ordered))

    def redact(self, text: str) -> str:
        if not text:
            return text
        out = _SENSITIVE_KV_RE.sub(r"\1***\3", text)
        out = _BEARER_RE.sub(r"\1***", out)
        out = _JWT_RE.sub("eyJ***", out)
        with self._lock:
            pattern = self._pattern
        if pattern is not None:
            out = pattern.sub("***", out)
        return out


class SecretRedactFilter(logging.Filter):
    """Logging filter scrubbing registered secrets from messages and args."""

    def __init__(self, redactor: SecretRedactor) -> None:
        super().__init__()
        self._redactor = redactor

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            scrubbed = self._redactor.redact(rendered)
            if scrubbed != rendered:
                record.msg = scrubbed
                record.args = ()
        except Exception:
            pass
        return True


def _strip_validation_input(errors: list[dict[str, Any]], strip_all: bool) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for err in errors:
        item = {k: v for k, v in err.items() if k != "ctx"}
        if strip_all or "input" in item:
            item.pop("input", None)
        sanitized.append(item)
    return sanitized


async def safe_validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Prevent 422 responses from echoing secrets, tokens, or OAuth callback URLs."""
    path = request.url.path
    sensitive = any(frag in path for frag in _SENSITIVE_PATH_FRAGMENTS)
    cleaned = _strip_validation_input(list(exc.errors()), strip_all=sensitive)
    return JSONResponse(
        status_code=422,
        content={
            "detail": cleaned,
            "error": {
                "message": "Invalid request payload",
                "type": "invalid_request_error",
                "code": "validation_error",
            },
        },
    )
