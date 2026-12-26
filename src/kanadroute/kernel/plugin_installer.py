"""Secure `.zip` plugin package validator, optional uv dependency installer, and subprocess preflight."""

from __future__ import annotations

import hashlib
import importlib.metadata
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

from kanadroute_sdk import PluginManifest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import Version

MAX_ARCHIVE_BYTES = 50 * 1024 * 1024  # 50 MiB
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024  # 200 MiB
MAX_COMPRESSION_RATIO = 100
_FORBIDDEN_DEP_MARKERS = ("git+", "hg+", "svn+", "bzr+", "http://", "https://", "file:", " @ ")
_NATIVE_EXTS = (".pyd", ".so", ".dylib", ".dll")
_WINDOWS_ABS_RE = re.compile(r"^[A-Za-z]:")


class PluginInstallError(ValueError):
    """Raised when a plugin archive fails safety, manifest, dependency, or preflight checks."""

    def __init__(self, message: str, *, log: str = "") -> None:
        super().__init__(message)
        self.log = log


@dataclass
class InstalledPackage:
    manifest: PluginManifest
    install_dir: Path
    sha256: str
    has_native_extensions: bool
    installed_deps: list[str]
    preflight_log: str


def check_plugin_compatibility(manifest: PluginManifest) -> None:
    """Validate that a plugin manifest is compatible with the current SDK and kernel versions."""
    import kanadroute
    import kanadroute_sdk

    sdk_ver_str = getattr(kanadroute_sdk, "__version__", "1.0.0")
    kernel_ver_str = getattr(kanadroute, "__version__", "1.0.0")
    try:
        sdk_ver = Version(sdk_ver_str)
        kernel_ver = Version(kernel_ver_str)
    except Exception as exc:
        raise PluginInstallError(f"Invalid runtime version metadata: {exc}") from exc

    try:
        sdk_spec = SpecifierSet(manifest.sdk_version)
    except Exception as exc:
        raise PluginInstallError(
            f"Invalid sdk_version specifier '{manifest.sdk_version}' in plugin '{manifest.id}': {exc}"
        ) from exc
    if sdk_ver not in sdk_spec:
        raise PluginInstallError(
            f"Plugin '{manifest.id}' requires kanadroute-sdk {manifest.sdk_version}, "
            f"but current runtime has {sdk_ver_str}"
        )

    try:
        min_kernel = Version(manifest.min_kernel_version)
    except Exception as exc:
        raise PluginInstallError(
            f"Invalid min_kernel_version '{manifest.min_kernel_version}' in plugin '{manifest.id}': {exc}"
        ) from exc
    if kernel_ver < min_kernel:
        raise PluginInstallError(
            f"Plugin '{manifest.id}' requires kernel >={manifest.min_kernel_version}, "
            f"but current runtime has {kernel_ver_str}"
        )


def _validate_zip_members(zf: zipfile.ZipFile) -> None:
    total_size = 0
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or _WINDOWS_ABS_RE.match(name):
            raise PluginInstallError(f"Forbidden absolute path in plugin archive: {info.filename}")
        parts = [p for p in name.split("/") if p]
        if ".." in parts:
            raise PluginInstallError(f"Path traversal detected in plugin archive: {info.filename}")
        # Check Unix symlink mode bits
        mode = (info.external_attr >> 16) & 0xFFFF
        if mode and stat.S_ISLNK(mode):
            raise PluginInstallError(f"Symlinks are not permitted in plugin archive: {info.filename}")
        total_size += info.file_size
        if total_size > MAX_UNCOMPRESSED_BYTES:
            raise PluginInstallError("Plugin archive uncompressed size exceeds 200 MiB limit")
        if info.compress_size > 0 and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO:
            raise PluginInstallError(f"Suspicious compression ratio for entry: {info.filename}")


def _find_plugin_root(staging_dir: Path) -> Path:
    if (staging_dir / "plugin.toml").is_file():
        return staging_dir
    children = [p for p in staging_dir.iterdir() if p.is_dir() and not p.name.startswith("__")]
    if len(children) == 1 and (children[0] / "plugin.toml").is_file():
        return children[0]
    raise PluginInstallError("plugin.toml not found at archive root or single top-level directory")


def _normalize_dist_name(name: str) -> str:
    return name.lower().replace("_", "-")


def _requirement_satisfied(req: Requirement, *, search_paths: list[str] | None = None) -> bool:
    try:
        if search_paths:
            wanted = _normalize_dist_name(req.name)
            installed_ver = None
            for dist in importlib.metadata.distributions(path=search_paths):
                dist_name = _normalize_dist_name(dist.metadata.get("Name") or "")
                if dist_name == wanted:
                    installed_ver = dist.version
                    break
        else:
            installed_ver = importlib.metadata.version(req.name)
        if installed_ver and (not req.specifier or Version(installed_ver) in req.specifier):
            return True
    except importlib.metadata.PackageNotFoundError:
        return False
    except Exception:
        return False
    return False


def find_missing_dependencies(deps: list[str], *, extra_paths: list[Path] | None = None) -> list[str]:
    if not deps:
        return []
    missing: list[str] = []
    search_paths = [str(p.resolve()) for p in extra_paths or [] if p.is_dir()]
    extra_versions: dict[str, str] | None = None
    for raw in deps:
        spec = raw.strip()
        if not spec:
            continue
        low = spec.lower()
        if any(m in low for m in _FORBIDDEN_DEP_MARKERS) or spec.startswith(("./", "../", "/")):
            raise PluginInstallError(
                f"Disallowed dependency specifier '{spec}': only standard PyPI PEP 508 specs are allowed"
            )
        try:
            req = Requirement(spec)
        except Exception as exc:
            raise PluginInstallError(f"Invalid dependency specifier '{spec}': {exc}") from exc
        if req.url:
            raise PluginInstallError(f"Direct URL dependencies are forbidden: '{spec}'")
        if _requirement_satisfied(req):
            continue
        if search_paths:
            if extra_versions is None:
                extra_versions = {}
                try:
                    for dist in importlib.metadata.distributions(path=search_paths):
                        dist_name = _normalize_dist_name(dist.metadata.get("Name") or "")
                        if dist_name and dist_name not in extra_versions and dist.version:
                            extra_versions[dist_name] = dist.version
                except Exception:
                    pass
            installed_ver = extra_versions.get(_normalize_dist_name(req.name))
            try:
                if installed_ver and (not req.specifier or Version(installed_ver) in req.specifier):
                    continue
            except Exception:
                pass
        missing.append(spec)
    return missing


def _validate_and_find_missing_deps(deps: list[str]) -> list[str]:
    return find_missing_dependencies(deps)


def install_missing_dependencies(deps: list[str], target_dir: Path) -> list[str]:
    """Install missing PyPI deps into `target_dir` via uv and return the installed specs."""
    missing = find_missing_dependencies(deps, extra_paths=[target_dir])
    if not missing:
        return []
    target_dir.mkdir(parents=True, exist_ok=True)
    uv_bin = shutil.which("uv")
    if not uv_bin:
        raise PluginInstallError("uv executable not found in PATH; cannot install plugin deps")
    cmd = [
        uv_bin,
        "pip",
        "install",
        "--target",
        str(target_dir),
        "--python",
        sys.executable,
        *missing,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        raise PluginInstallError(
            f"uv pip install failed for {', '.join(missing)}",
            log=(res.stdout + "\n" + res.stderr).strip(),
        )
    return missing


def _has_native_files(root: Path) -> bool:
    for p in root.rglob("*"):
        if p.is_file() and p.suffix.lower() in _NATIVE_EXTS:
            return True
    return False


def _run_subprocess_preflight(plugin_root: Path, manifest: PluginManifest, deps_dir: Path | None) -> str:
    """Import and validate the plugin in an isolated Python subprocess before touching main runtime."""
    sdk_dir = Path(__file__).resolve().parents[3] / "packages" / "kanadroute-sdk" / "src"
    pkg_dir = str((plugin_root / manifest.python_package_dir).resolve())
    extra_paths = [pkg_dir]
    if sdk_dir.is_dir():
        extra_paths.append(str(sdk_dir))
    if deps_dir and deps_dir.is_dir():
        extra_paths.insert(0, str(deps_dir.resolve()))

    script = (
        "import importlib, json, sys\n"
        f"for p in {extra_paths!r}:\n"
        "    if p not in sys.path: sys.path.insert(0, p)\n"
        "from pathlib import Path\n"
        "from pydantic import BaseModel\n"
        "from kanadroute_sdk import PluginManifest, ProviderPlugin\n"
        f"manifest = PluginManifest.from_toml_file(Path({str(plugin_root / 'plugin.toml')!r}))\n"
        "mod_name, cls_name = manifest.entry_point.split(':', 1)\n"
        "mod = importlib.import_module(mod_name)\n"
        "cls = getattr(mod, cls_name)\n"
        "if not isinstance(cls, type) or not issubclass(cls, ProviderPlugin):\n"
        "    raise TypeError(f'{manifest.entry_point} must subclass ProviderPlugin')\n"
        "inst = cls(manifest)\n"
        "cfg_cls = inst.get_config_model()\n"
        "if not isinstance(cfg_cls, type) or not issubclass(cfg_cls, BaseModel):\n"
        "    raise TypeError('get_config_model() must return a Pydantic BaseModel subclass')\n"
        "cfg_cls.model_json_schema()\n"
        "inst.get_ui_schema().model_dump_json()\n"
        "inst.get_http_profile().model_dump()\n"
        "print(json.dumps({'ok': True, 'id': manifest.id, 'version': manifest.version}))\n"
    )
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )
    combined = (proc.stdout + "\n" + proc.stderr).strip()
    if proc.returncode != 0:
        raise PluginInstallError(
            f"Plugin preflight import check failed (exit {proc.returncode})", log=combined
        )
    return combined


def install_zip_archive(
    archive_bytes: bytes,
    *,
    plugins_data_dir: Path,
    allow_uv_install: bool = True,
) -> InstalledPackage:
    """Validate, stage, optionally install PyPI deps via uv, preflight, and commit a `.zip` plugin."""
    if not archive_bytes:
        raise PluginInstallError("Empty plugin archive")
    if len(archive_bytes) > MAX_ARCHIVE_BYTES:
        raise PluginInstallError("Plugin archive exceeds 50 MiB limit")

    sha256 = hashlib.sha256(archive_bytes).hexdigest()
    staging_root = plugins_data_dir / ".staging" / uuid.uuid4().hex
    staging_root.mkdir(parents=True, exist_ok=True)
    installed_deps: list[str] = []
    logs: list[str] = []

    try:
        try:
            with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as zf:
                _validate_zip_members(zf)
                zf.extractall(staging_root)
        except zipfile.BadZipFile as exc:
            raise PluginInstallError(f"Invalid .zip file: {exc}") from exc

        plugin_root = _find_plugin_root(staging_root)
        try:
            manifest = PluginManifest.from_toml_file(plugin_root / "plugin.toml")
        except Exception as exc:
            raise PluginInstallError(f"Invalid plugin.toml manifest: {exc}") from exc

        check_plugin_compatibility(manifest)

        pkg_dir = (plugin_root / manifest.python_package_dir).resolve()
        if not pkg_dir.is_dir() or not str(pkg_dir).startswith(str(plugin_root.resolve())):
            raise PluginInstallError(
                f"Configured python_package_dir '{manifest.python_package_dir}' does not exist"
            )

        missing_deps = _validate_and_find_missing_deps(manifest.dependencies)
        deps_dir: Path | None = None
        if missing_deps:
            if not allow_uv_install:
                raise PluginInstallError(
                    f"Missing required dependencies (auto uv install is disabled): {', '.join(missing_deps)}"
                )
            deps_dir = plugin_root / ".deps"
            try:
                installed_deps = install_missing_dependencies(manifest.dependencies, deps_dir)
            except PluginInstallError as exc:
                logs.append(exc.log)
                raise PluginInstallError(str(exc), log="\n".join(logs) if logs else exc.log) from exc
            logs.append(f"Installed deps: {', '.join(installed_deps)}")

        preflight_out = _run_subprocess_preflight(plugin_root, manifest, deps_dir)
        logs.append(f"Preflight OK: {preflight_out}")
        has_native = _has_native_files(deps_dir) if deps_dir else _has_native_files(plugin_root)

        # Atomic commit into data/plugins/<id>/versions/<version>-<shortsha>
        safe_ver = re.sub(r"[^A-Za-z0-9._-]", "_", manifest.version)
        dest_parent = plugins_data_dir / manifest.id / "versions"
        dest_parent.mkdir(parents=True, exist_ok=True)
        dest_dir = dest_parent / f"{safe_ver}-{sha256[:8]}"
        if dest_dir.exists():
            shutil.rmtree(dest_dir, ignore_errors=True)
        shutil.move(str(plugin_root), str(dest_dir))

        return InstalledPackage(
            manifest=manifest,
            install_dir=dest_dir,
            sha256=sha256,
            has_native_extensions=has_native,
            installed_deps=installed_deps,
            preflight_log="\n".join(logs),
        )
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root, ignore_errors=True)


def pack_plugin_directory(plugin_dir: Path, output_zip: Path) -> tuple[PluginManifest, str]:
    """Pack a plugin source directory into a clean uploadable `.zip` and return `(manifest, sha256)`."""
    plugin_dir = plugin_dir.resolve()
    manifest_path = plugin_dir / "plugin.toml"
    if not manifest_path.is_file():
        raise PluginInstallError(f"plugin.toml not found in {plugin_dir}")
    manifest = PluginManifest.from_toml_file(manifest_path)

    ignore_names = {"__pycache__", ".venv", "venv", ".pytest_cache", ".ruff_cache", ".git", "dist", ".deps"}
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(plugin_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(plugin_dir)
            if any(part in ignore_names for part in rel.parts):
                continue
            if path.suffix in (".pyc", ".pyo"):
                continue
            zf.write(path, arcname=rel.as_posix())

    digest = hashlib.sha256(output_zip.read_bytes()).hexdigest()
    return manifest, digest


def validate_plugin_directory(plugin_dir: Path) -> tuple[PluginManifest, str]:
    """Validate a local plugin directory via manifest parsing + isolated subprocess preflight."""
    plugin_dir = plugin_dir.resolve()
    manifest_path = plugin_dir / "plugin.toml"
    if not manifest_path.is_file():
        raise PluginInstallError(f"plugin.toml not found in {plugin_dir}")
    manifest = PluginManifest.from_toml_file(manifest_path)
    check_plugin_compatibility(manifest)
    out = _run_subprocess_preflight(plugin_dir, manifest, plugin_dir / ".deps")
    return manifest, out
