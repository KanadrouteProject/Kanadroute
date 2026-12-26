"""Per-plugin httpx AsyncClient factory with shared SSLContext cache and NO_PROXY IPv6 workaround."""

from __future__ import annotations

import os
import re
import ssl
import threading
from pathlib import Path

import httpx
from kanadroute_sdk import HttpClientProfile

_IPV6_BRACKET_RE = re.compile(r"\[([0-9a-fA-F:]+)\]")
_SSL_CACHE_LOCK = threading.Lock()
_CA_TEXT_CACHE: dict[tuple[str, int, int], str] = {}
_SSL_CONTEXT_CACHE: dict[tuple[bool, bool, str | None, str | None], ssl.SSLContext] = {}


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


def _read_pem_text_cached(path_str: str) -> str | None:
    """Read and cache PEM bundle text keyed by `(resolved_path, mtime_ns, size)`."""
    try:
        path = Path(path_str).resolve()
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        cached = _CA_TEXT_CACHE.get(key)
        if cached is not None:
            return cached
        text = path.read_text(encoding="ascii")
        _CA_TEXT_CACHE[key] = text
        return text
    except (OSError, UnicodeDecodeError):
        return None


def get_shared_ssl_context(*, http2: bool = False, trust_env: bool = True) -> ssl.SSLContext:
    """Return a cached `ssl.SSLContext` avoiding repeated `cafile` parsing on Windows.

    Keeps `http2=False` and `http2=True` contexts distinct because `httpcore` mutates
    `ssl_context.set_alpn_protocols(...)` per connection.
    """
    cert_file = os.environ.get("SSL_CERT_FILE") if trust_env else None
    cert_dir = os.environ.get("SSL_CERT_DIR") if trust_env else None
    key = (bool(http2), bool(trust_env), cert_file, cert_dir)

    with _SSL_CACHE_LOCK:
        cached = _SSL_CONTEXT_CACHE.get(key)
        if cached is not None:
            return cached

        if cert_file:
            text = _read_pem_text_cached(cert_file)
            ctx = (
                ssl.create_default_context(cadata=text)
                if text is not None
                else ssl.create_default_context(cafile=cert_file)
            )
        elif cert_dir:
            ctx = ssl.create_default_context(capath=cert_dir)
        else:
            import certifi

            ca_path = certifi.where()
            text = _read_pem_text_cached(ca_path)
            ctx = (
                ssl.create_default_context(cadata=text)
                if text is not None
                else ssl.create_default_context(cafile=ca_path)
            )

        try:
            ctx.set_alpn_protocols(["http/1.1", "h2"] if http2 else ["http/1.1"])
        except NotImplementedError:
            pass

        _SSL_CONTEXT_CACHE[key] = ctx
        return ctx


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
        verify=get_shared_ssl_context(http2=profile.http2, trust_env=True),
        timeout=timeout,
        headers=dict(profile.default_headers),
        follow_redirects=profile.follow_redirects,
        limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
    )
