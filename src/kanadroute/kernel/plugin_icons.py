"""Resolve plugin-provided display icons from a plugin install directory."""

from __future__ import annotations

from pathlib import Path

IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".jfif",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".bmp",
    ".avif",
    ".apng",
    ".tif",
    ".tiff",
}

MEDIA_TYPES = {
    ".png": "image/png",
    ".apng": "image/apng",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jfif": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".bmp": "image/bmp",
    ".avif": "image/avif",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}

CONVENTIONAL_ICON_NAMES = (
    "icon.png",
    "icon.svg",
    "icon.webp",
    "icon.jpg",
    "icon.jpeg",
    "icon.gif",
    "icon.ico",
    "icon.bmp",
    "icon.avif",
    "icon.apng",
    "icon.tif",
    "icon.tiff",
    "icon.jfif",
)


def looks_like_icon_path(value: str | None) -> bool:
    raw = (value or "").strip()
    if not raw:
        return False
    suffix = Path(raw).suffix.lower()
    return suffix in IMAGE_EXTENSIONS or "/" in raw.replace("\\", "/")


def _is_within(root: Path, candidate: Path) -> bool:
    try:
        candidate.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _safe_icon_file(root: Path, relative: str) -> Path | None:
    rel = relative.strip().replace("\\", "/")
    if not rel or rel.startswith("/") or Path(rel).is_absolute():
        return None
    parts = [part for part in rel.split("/") if part and part != "."]
    if not parts or ".." in parts:
        return None
    if ":" in parts[0]:
        return None
    candidate = root.joinpath(*parts).resolve()
    if not _is_within(root, candidate) or not candidate.is_file():
        return None
    if candidate.suffix.lower() not in IMAGE_EXTENSIONS:
        return None
    return candidate


def resolve_plugin_icon_file(install_dir: Path, icon_value: str | None) -> Path | None:
    """Return a plugin icon image path if the plugin provides one.

    Resolution order:
    1. `plugin.toml` `icon` when it points at a relative image file
    2. Conventional files such as `icon.png` / `icon.svg` in the plugin root
    """
    root = install_dir.resolve()
    if not root.is_dir():
        return None
    raw = (icon_value or "").strip()
    if looks_like_icon_path(raw):
        found = _safe_icon_file(root, raw)
        if found is not None:
            return found
    for name in CONVENTIONAL_ICON_NAMES:
        candidate = (root / name).resolve()
        if candidate.is_file() and candidate.suffix.lower() in IMAGE_EXTENSIONS and _is_within(root, candidate):
            return candidate
    return None


def icon_media_type(path: Path) -> str:
    return MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")


def plugin_icon_url(plugin_id: str, version: str, has_image: bool) -> str | None:
    if not has_image:
        return None
    safe_version = version or "0"
    return f"/api/plugins/{plugin_id}/icon?v={safe_version}"


def plugin_icon_fields(
    *,
    plugin_id: str,
    version: str,
    install_path: str | Path,
    icon_value: str | None,
) -> dict[str, str | bool | None]:
    icon_file = resolve_plugin_icon_file(Path(install_path), icon_value)
    return {
        "icon": (icon_value or "plug").strip() or "plug",
        "icon_url": plugin_icon_url(plugin_id, version, icon_file is not None),
        "has_icon_image": icon_file is not None,
    }
