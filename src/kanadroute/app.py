"""FastAPI application factory, Prometheus `/metrics`, health probes, and SPA static serving."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse

from . import __version__
from .api import accounts, auth, billing, instances, logs, models, playground, plugins, system, tokens, users
from .config import Settings
from .gateway import anthropic_router, openai_router
from .gateway.middleware import (
    BodySizeLimitMiddleware,
    NormalizeJSONContentType,
    RequestIDMiddleware,
)
from .kernel.instance_proxy import InstanceProxyMiddleware
from .kernel_service import KanadrouteKernel
from .security.rbac import require_admin
from .security.redact import safe_validation_exception_handler
from .security.session import decode_session_token, extract_session_token

_RESERVED_PREFIXES = ("/api/", "/v1/", "/metrics", "/healthz", "/docs", "/redoc", "/openapi.json")


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings()
    kernel = KanadrouteKernel(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.kernel = kernel
        await kernel.start()
        try:
            yield
        finally:
            await kernel.stop()

    app = FastAPI(
        title="Kanadroute",
        version=__version__,
        description="Unified microkernel 2OAPI gateway",
        lifespan=lifespan,
    )
    app.state.kernel = kernel

    app.add_exception_handler(RequestValidationError, safe_validation_exception_handler)

    app.add_middleware(NormalizeJSONContentType)
    app.add_middleware(BodySizeLimitMiddleware, max_body_mb=cfg.max_body_mb)
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(InstanceProxyMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/healthz", tags=["infra"])
    async def healthz():
        return {
            "status": "ok",
            "service": "kanadroute",
            "version": __version__,
            "plugins_active": len(kernel.registry.active()),
        }

    @app.get("/metrics", tags=["infra"])
    async def prometheus_metrics(request: Request):
        public = bool(await kernel.get_system_setting("metrics_public", cfg.metrics_public))
        if not public:
            tok = extract_session_token(request)
            payload = decode_session_token(kernel.session_secret, tok) if tok else None
            if not payload or payload.get("role") not in ("admin", "root"):
                raise HTTPException(status_code=401, detail="Admin session required for /metrics")
        await kernel.refresh_prometheus_gauges()
        body, content_type = kernel.metrics.render()
        return Response(content=body, media_type=content_type)

    # Gateway routers
    app.include_router(openai_router.router)
    app.include_router(anthropic_router.router)

    # Console REST routers
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(tokens.router)
    app.include_router(billing.router)
    app.include_router(plugins.router)
    app.include_router(accounts.router)
    app.include_router(models.router)
    app.include_router(logs.router)
    app.include_router(playground.router)
    app.include_router(system.router)
    app.include_router(instances.router)

    # SPA catch-all serving `web/dist`
    web_dist: Path = cfg.resolved_web_dist_dir()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        req_path = f"/{full_path}"
        if any(req_path.startswith(p) for p in _RESERVED_PREFIXES):
            raise HTTPException(status_code=404, detail="Not Found")
        if not web_dist.is_dir():
            return HTMLResponse(
                "<h3>Kanadroute Web Console not built yet</h3>"
                "<p>Run <code>cd web && pnpm install && pnpm run build</code>.</p>",
                status_code=503,
            )
        candidate = (web_dist / full_path).resolve()
        if full_path and str(candidate).startswith(str(web_dist.resolve())) and candidate.is_file():
            headers = (
                {"Cache-Control": "public, max-age=31536000, immutable"}
                if full_path.startswith("assets/")
                else {"Cache-Control": "no-cache"}
            )
            return FileResponse(candidate, headers=headers)
        index_file = web_dist / "index.html"
        if index_file.is_file():
            return FileResponse(index_file, headers={"Cache-Control": "no-cache"})
        raise HTTPException(status_code=404, detail="index.html missing")

    return app
