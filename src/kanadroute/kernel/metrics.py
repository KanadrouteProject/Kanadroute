"""Prometheus metrics registry for Kanadroute."""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)


class MetricsRegistry:
    """Dedicated Prometheus CollectorRegistry (safe for repeated app instantiation in tests)."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.requests_total = Counter(
            "kanadroute_requests_total",
            "Total gateway inference requests",
            ["plugin", "model", "protocol", "status"],
            registry=self.registry,
        )
        self.request_duration = Histogram(
            "kanadroute_request_duration_seconds",
            "Total request duration in seconds",
            ["plugin", "protocol"],
            buckets=(0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0),
            registry=self.registry,
        )
        self.ttft_seconds = Histogram(
            "kanadroute_ttft_seconds",
            "Time to first token in seconds",
            ["plugin", "model"],
            buckets=(0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0),
            registry=self.registry,
        )
        self.tokens_total = Counter(
            "kanadroute_tokens_total",
            "Total processed tokens",
            ["plugin", "model", "type"],
            registry=self.registry,
        )
        self.accounts_healthy = Gauge(
            "kanadroute_accounts_healthy",
            "Number of currently healthy/eligible upstream accounts",
            ["plugin", "region"],
            registry=self.registry,
        )
        self.concurrency_active = Gauge(
            "kanadroute_concurrency_active",
            "Currently active upstream inference requests per plugin",
            ["plugin"],
            registry=self.registry,
        )
        self.concurrency_queued = Gauge(
            "kanadroute_concurrency_queued",
            "Requests waiting in the global concurrency FIFO queue",
            registry=self.registry,
        )

    def record_request(
        self,
        *,
        plugin: str,
        model: str,
        protocol: str,
        status_code: int,
        total_ms: int,
        ttft_ms: int | None,
        prompt_tokens: int,
        cached_tokens: int,
        completion_tokens: int,
        reasoning_tokens: int,
    ) -> None:
        self.requests_total.labels(
            plugin=plugin or "unknown",
            model=model or "unknown",
            protocol=protocol,
            status=str(status_code),
        ).inc()
        self.request_duration.labels(
            plugin=plugin or "unknown",
            protocol=protocol,
        ).observe(max(0.0, total_ms / 1000.0))
        if ttft_ms is not None and ttft_ms >= 0:
            self.ttft_seconds.labels(
                plugin=plugin or "unknown",
                model=model or "unknown",
            ).observe(ttft_ms / 1000.0)
        if prompt_tokens > 0:
            self.tokens_total.labels(plugin=plugin, model=model, type="prompt").inc(prompt_tokens)
        if cached_tokens > 0:
            self.tokens_total.labels(plugin=plugin, model=model, type="cached").inc(cached_tokens)
        if completion_tokens > 0:
            self.tokens_total.labels(plugin=plugin, model=model, type="completion").inc(
                completion_tokens
            )
        if reasoning_tokens > 0:
            self.tokens_total.labels(plugin=plugin, model=model, type="reasoning").inc(
                reasoning_tokens
            )

    def render(self) -> tuple[bytes, str]:
        return generate_latest(self.registry), CONTENT_TYPE_LATEST
