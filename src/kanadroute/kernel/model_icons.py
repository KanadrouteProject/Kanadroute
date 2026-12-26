"""Resolve popular model families to remote icons and cache them locally."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import httpx

ICON_CACHE_DIRNAME = "model-icons"
CACHE_VERSION = "color-v2"

# Prefer full-color assets, then brand rasters, then mono SVG fallbacks.
REMOTE_ICON_URLS = (
    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-png@latest/{theme}/{key}-color.png",
    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-webp@latest/{theme}/{key}-color.webp",
    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/{key}-color.svg",
    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-png@latest/{theme}/{key}.png",
    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-webp@latest/{theme}/{key}.webp",
    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/{key}.svg",
    "https://models.dev/logos/{key}.svg",
)

# Longer / more specific needles first.
ICON_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("chatgpt", "openai", "gpt-", "gpt4", "gpt5", "o1-", "o3-", "o4-", "codex"), "openai"),
    (("claude", "anthropic"), "claude"),
    (("gemini", "gemma", "google"), "gemini"),
    (("deepseek",), "deepseek"),
    (("qwen", "tongyi", "qwq"), "qwen"),
    (("kimi",), "kimi"),
    (("moonshot",), "moonshot"),
    (("doubao", "bytedance", "seed-"), "doubao"),
    (("chatglm", "glm-", "glm4", "glm5", "zhipu", "zai-"), "zhipu"),
    (("hunyuan",), "hunyuan"),
    (("spark", "iflytek", "xinghuo"), "spark"),
    (("baichuan",), "baichuan"),
    (("minimax", "abab"), "minimax"),
    (("stepfun", "step-"), "stepfun"),
    (("internlm",), "internlm"),
    (("yi-", "01-ai", "零一"), "yi"),
    (("wenxin", "ernie", "baidu"), "wenxin"),
    (("grok", "xai"), "grok"),
    (("llama", "meta-"), "meta"),
    (("mistral", "mixtral", "codestral"), "mistral"),
    (("cohere", "command-r"), "cohere"),
    (("perplexity", "sonar"), "perplexity"),
    (("nova-", "amazon", "bedrock"), "bedrock"),
    (("azure",), "azure"),
    (("ollama",), "ollama"),
    (("openrouter",), "openrouter"),
    (("siliconflow", "siliconcloud"), "siliconcloud"),
)

_SAFE_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_NEGATIVE_CACHE: set[str] = set()
_MEDIA_BY_EXT = {
    ".png": "image/png",
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
}


def normalize_model_name(model_id: str) -> str:
    raw = (model_id or "").strip().lower()
    if "/" in raw:
        raw = raw.split("/")[-1]
    return raw


def resolve_icon_key(model_id: str) -> str | None:
    text = normalize_model_name(model_id)
    if not text:
        return None
    for needles, key in ICON_RULES:
        if any(needle in text for needle in needles):
            return key
    return None


def normalize_theme(theme: str | None) -> str:
    return "dark" if (theme or "").strip().lower() == "dark" else "light"


def cache_dir_for(data_dir: Path) -> Path:
    path = data_dir / ICON_CACHE_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def detect_image_type(body: bytes, content_type: str = "") -> tuple[str, str] | None:
    """Return `(extension, media_type)` for any common image payload."""
    raw = body.lstrip()
    ctype = (content_type or "").split(";")[0].strip().lower()
    if raw.startswith(b"\x89PNG\r\n\x1a\n") or ctype == "image/png":
        return ".png", "image/png"
    if raw.startswith(b"\xff\xd8\xff") or ctype in {"image/jpeg", "image/jpg"}:
        return ".jpg", "image/jpeg"
    if raw.startswith(b"GIF87a") or raw.startswith(b"GIF89a") or ctype == "image/gif":
        return ".gif", "image/gif"
    if raw.startswith(b"RIFF") and b"WEBP" in raw[:16] or ctype == "image/webp":
        return ".webp", "image/webp"
    if raw.startswith(b"BM") or ctype == "image/bmp":
        return ".bmp", "image/bmp"
    if raw.startswith(b"\x00\x00\x01\x00") or ctype in {"image/x-icon", "image/vnd.microsoft.icon"}:
        return ".ico", "image/x-icon"
    if b"ftypavif" in raw[:32] or ctype == "image/avif":
        return ".avif", "image/avif"
    if raw.startswith(b"<svg") or b"<svg" in raw[:400] or "svg" in ctype:
        return ".svg", "image/svg+xml"
    if ctype.startswith("image/"):
        ext = {
            "image/png": ".png",
            "image/webp": ".webp",
            "image/jpeg": ".jpg",
            "image/gif": ".gif",
            "image/svg+xml": ".svg",
            "image/bmp": ".bmp",
            "image/avif": ".avif",
            "image/x-icon": ".ico",
        }.get(ctype)
        if ext:
            return ext, _MEDIA_BY_EXT[ext]
    return None


def _cache_stem(key: str, theme: str) -> str:
    digest = hashlib.sha256(f"{CACHE_VERSION}:{theme}:{key}".encode("utf-8")).hexdigest()[:16]
    return f"{CACHE_VERSION}-{theme}-{key}-{digest}"


def _miss_path(cache_dir: Path, key: str, theme: str) -> Path:
    return cache_dir / f"{_cache_stem(key, theme)}.miss"


def read_cached_icon(cache_dir: Path, key: str, theme: str) -> tuple[bytes, str] | None:
    stem = _cache_stem(key, theme)
    miss_path = _miss_path(cache_dir, key, theme)
    for ext, media in _MEDIA_BY_EXT.items():
        path = cache_dir / f"{stem}{ext}"
        if path.is_file() and path.stat().st_size > 0:
            return path.read_bytes(), media
    if miss_path.is_file() or f"{theme}:{key}" in _NEGATIVE_CACHE:
        return None
    return None


def candidate_icon_urls(key: str, theme: str) -> list[str]:
    theme = normalize_theme(theme)
    urls: list[str] = []
    for template in REMOTE_ICON_URLS:
        urls.append(template.format(key=key, theme=theme))
        if "{theme}" in template and theme == "dark":
            urls.append(template.format(key=key, theme="light"))
    # Keep order while dropping duplicates.
    seen: set[str] = set()
    out: list[str] = []
    for url in urls:
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


async def fetch_remote_icon(key: str, theme: str = "light") -> tuple[bytes, str, str] | None:
    if not _SAFE_KEY.match(key):
        return None
    timeout = httpx.Timeout(8.0, connect=4.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        for url in candidate_icon_urls(key, theme):
            try:
                resp = await client.get(url, headers={"Accept": "image/avif,image/webp,image/png,image/svg+xml,image/*;q=0.8"})
            except Exception:
                continue
            if resp.status_code != 200 or not resp.content:
                continue
            detected = detect_image_type(resp.content, resp.headers.get("content-type") or "")
            if detected is None:
                continue
            ext, media = detected
            return resp.content, media, ext
    return None


async def get_or_fetch_icon(
    data_dir: Path,
    model_id: str,
    theme: str = "light",
) -> tuple[bytes, str] | None:
    key = resolve_icon_key(model_id)
    if not key:
        return None
    theme = normalize_theme(theme)
    cache_dir = cache_dir_for(data_dir)
    cached = read_cached_icon(cache_dir, key, theme)
    if cached:
        return cached
    miss_path = _miss_path(cache_dir, key, theme)
    neg_key = f"{theme}:{key}"
    if miss_path.is_file() or neg_key in _NEGATIVE_CACHE:
        return None
    fetched = await fetch_remote_icon(key, theme)
    if not fetched:
        _NEGATIVE_CACHE.add(neg_key)
        try:
            miss_path.write_bytes(b"")
        except OSError:
            pass
        return None
    body, media, ext = fetched
    try:
        (cache_dir / f"{_cache_stem(key, theme)}{ext}").write_bytes(body)
        if miss_path.exists():
            miss_path.unlink()
    except OSError:
        pass
    return body, media
