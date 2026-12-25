"""Per-plugin httpx AsyncClient factory with NO_PROXY IPv6 bracket workaround."""

from __future__ import annotations

import os
import re

import httpx
from kanadroute_sdk import HttpClientProfile

_IPV6_BRACKET_RE = re.compile(r"\[([0-9a-fA-F:]+)\]")


def _sanitize_no_proxy() -> None:
    """Work around httpx 0.29 choking on bracketed IPv6 entries like `[::1]` in NO_PROXY."""
    for env_key in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(env_key)
        if not raw or "[" not in raw:
            continue
        cleaned_parts: list[str] = []
        for part in raw.split(","):
            item = part.strip()
            if not item:
                continue
            item = _IPV6_BRACKET_RE.sub(r"\1", item)
            cleaned_parts.append(item)
        os.environ[env_key] = ",".join(cleaned_parts)


def create_http_client(profile: HttpClientProfile) -> httpx.AsyncClient:
    """Create a tuned `httpx.AsyncClient` matching the plugin's declared profile."""
    _sanitize_no_proxy()
    timeout = httpx.Timeout(
        connect=profile.connect_timeout,
        read=profile.read_timeout,
        write=profile.write_timeout,
        pool=profile.pool_timeout,
    )
    return httpx.AsyncClient(
        http2=profile.http2,
        timeout=timeout,
        headers=dict(profile.default_headers),
        follow_redirects=profile.follow_redirects,
        limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
    )
