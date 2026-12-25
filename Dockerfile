# Stage 1: Build strict shadcn/ui React frontend
FROM node:24-slim AS web-builder
WORKDIR /web
RUN corepack enable
COPY web/package.json web/pnpm-lock.yaml* web/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile || pnpm install
COPY web/ ./
RUN pnpm run build

# Stage 2: Python 3.12 + uv runtime
FROM python:3.12-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    KANADROUTE_HOST=0.0.0.0 \
    KANADROUTE_PORT=8000 \
    KANADROUTE_DATA_DIR=/app/data

RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock* ./
COPY packages/ ./packages/
COPY src/ ./src/
COPY plugins/ ./plugins/
COPY plugin-template/ ./plugin-template/
COPY --from=web-builder /web/dist ./web/dist

RUN uv sync --no-dev

VOLUME ["/app/data"]
EXPOSE 8000

CMD ["uv", "run", "--no-sync", "kanadroute", "serve"]
