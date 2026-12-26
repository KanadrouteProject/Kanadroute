# syntax=docker/dockerfile:1.7

ARG UV_VERSION=0.11
ARG PNPM_VERSION=11

# Stage 0: Official uv binary (multi-arch)
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv-bin

# Stage 1: Build strict shadcn/ui React frontend
FROM node:24-slim AS web-builder
ARG PNPM_VERSION=11
WORKDIR /web
ENV PNPM_HOME=/pnpm \
    PATH="/pnpm:$PATH"
RUN npm install -g "pnpm@${PNPM_VERSION}"
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml ./
RUN --mount=type=cache,id=pnpm,target=/pnpm/store \
    pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm run build

# Stage 2: Python 3.12 + uv runtime
FROM python:3.12-slim-bookworm AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_CACHE_DIR=/app/data/.cache/uv \
    KANADROUTE_HOST=0.0.0.0 \
    KANADROUTE_PORT=8000 \
    KANADROUTE_DATA_DIR=/app/data \
    KANADROUTE_BUILTIN_PLUGINS_DIR=/app/plugins \
    KANADROUTE_WEB_DIST_DIR=/app/web/dist

COPY --from=uv-bin /uv /uvx /usr/local/bin/

# Layer 1: third-party Python dependencies (cached unless pyproject.toml or uv.lock changes)
COPY pyproject.toml uv.lock LICENSE ./
COPY packages/kanadroute-sdk/pyproject.toml packages/kanadroute-sdk/README.md packages/kanadroute-sdk/LICENSE ./packages/kanadroute-sdk/
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_CACHE_DIR=/root/.cache/uv uv sync --frozen --no-dev --no-install-workspace

# Layer 2: workspace packages, built-in plugins, and prebuilt web console
COPY packages/ ./packages/
COPY src/ ./src/
COPY plugins/ ./plugins/
COPY --from=web-builder /web/dist ./web/dist
RUN --mount=type=cache,target=/root/.cache/uv \
    UV_CACHE_DIR=/root/.cache/uv uv sync --frozen --no-dev \
    && mkdir -p /app/data /app/custom-plugins

# Runtime default PyPI mirror for plugin dependency installs (build layers above keep using default PyPI)
ENV UV_DEFAULT_INDEX="https://mirrors.ustc.edu.cn/pypi/simple"

VOLUME ["/app/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"KANADROUTE_PORT\", \"8000\")}/healthz', timeout=3)"]

ENTRYPOINT ["kanadroute"]
CMD ["serve"]
