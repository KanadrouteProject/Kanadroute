"""Gateway middleware: JSON Content-Type normalization, request ID, and body limit."""

from __future__ import annotations

import uuid

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class NormalizeJSONContentType:
    """Rewrites non-JSON Content-Type to application/json when body starts with `{` or `[`."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") not in ("POST", "PUT", "PATCH", "DELETE"):
            await self.app(scope, receive, send)
            return

        headers = list(scope.get("headers", []))
        ct = ""
        for k, v in headers:
            if k.lower() == b"content-type":
                ct = v.decode("latin1").lower()
                break
        if "application/json" in ct or "multipart/form-data" in ct:
            await self.app(scope, receive, send)
            return

        chunks: list[bytes] = []
        more = True
        while more:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            body_part = msg.get("body", b"")
            if body_part:
                chunks.append(body_part)
            more = msg.get("more_body", False)
        full_body = b"".join(chunks)
        stripped = full_body.lstrip()
        if stripped.startswith((b"{", b"[")):
            new_headers = [(k, v) for k, v in headers if k.lower() != b"content-type"]
            new_headers.append((b"content-type", b"application/json"))
            scope = dict(scope)
            scope["headers"] = new_headers

        sent = False

        async def _replay_receive() -> Message:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": full_body, "more_body": False}
            return await receive()

        await self.app(scope, _replay_receive, send)


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Attaches a stable `X-Request-ID` header and basic security headers."""

    async def dispatch(self, request: Request, call_next) -> Response:
        req_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers.setdefault("X-Request-ID", req_id)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    """Rejects oversized payloads on `/v1/*` and `/api/*` (exempting plugin zip upload)."""

    def __init__(self, app: ASGIApp, max_body_mb: int = 16) -> None:
        super().__init__(app)
        self.max_bytes = max(1, max_body_mb) * 1024 * 1024

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.url.path == "/api/plugins/upload":
            return await call_next(request)
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > self.max_bytes:
            return JSONResponse(
                status_code=413,
                content={
                    "error": {
                        "message": f"Request body exceeds {self.max_bytes // (1024 * 1024)} MiB limit",
                        "type": "invalid_request_error",
                        "code": "payload_too_large",
                    }
                },
            )
        return await call_next(request)
