"""Automated microkernel boundary enforcement gates.

Prevents concrete plugin IDs, private action names, plugin imports, or
ad-hoc `hasattr` hook hacks from leaking back into the kernel, SDK, or shell UI.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.kernel.plugin_installer import pack_plugin_directory

REPO_ROOT = Path(__file__).resolve().parents[2]
KERNEL_SRC = REPO_ROOT / "src" / "kanadroute"
SDK_SRC = REPO_ROOT / "packages" / "kanadroute-sdk" / "src"
WEB_SRC = REPO_ROOT / "web" / "src"
PLUGINS_ROOT = REPO_ROOT / "plugins"
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "my-provider"

_KNOWN_LEGACY_AND_OFFICIAL_IDS = {
    "workbuddy",
    "codearts",
    "qoder",
    "qodercn",
    "trae",
    "traecn",
    "apiconnector",
    "api_connector",
}

_FORBIDDEN_HASATTR_HOOKS = (
    "get_account_concurrency_limit",
    "get_concurrency_scope",
    "reject_on_account_concurrency_limit",
    "requires_unique_device_id",
)

_ACTION_HARDCODE_PATTERNS = (
    re.compile(r"""\baction_id\s*[!=]=\s*["'][A-Za-z0-9_-]+["']"""),
    re.compile(r"""\bactionId\s*[!=]==?\s*["'][A-Za-z0-9_-]+["']"""),
    re.compile(r"""\b(?:act|action)\.id\s*[!=]==?\s*["'][A-Za-z0-9_-]+["']"""),
    re.compile(r"""/actions/[a-z][a-z0-9_-]+"""),
)


def _discover_plugin_ids() -> set[str]:
    ids = set(_KNOWN_LEGACY_AND_OFFICIAL_IDS)
    if PLUGINS_ROOT.is_dir():
        for toml_path in PLUGINS_ROOT.glob("*/plugin.toml"):
            raw = tomllib.loads(toml_path.read_text(encoding="utf-8"))
            section = raw.get("plugin") if isinstance(raw.get("plugin"), dict) else raw
            pid = section.get("id")
            if isinstance(pid, str) and pid.strip():
                ids.add(pid.strip())
            for legacy in section.get("replaces_ids") or []:
                if isinstance(legacy, str) and legacy.strip():
                    ids.add(legacy.strip())
    return ids


def _discover_plugin_packages() -> set[str]:
    pkgs: set[str] = {"plugins"}
    if PLUGINS_ROOT.is_dir():
        for toml_path in PLUGINS_ROOT.glob("*/plugin.toml"):
            raw = tomllib.loads(toml_path.read_text(encoding="utf-8"))
            section = raw.get("plugin") if isinstance(raw.get("plugin"), dict) else raw
            entry = section.get("entry_point")
            if isinstance(entry, str) and ":" in entry:
                mod = entry.split(":", 1)[0]
                top = mod.split(".", 1)[0]
                if top:
                    pkgs.add(top)
    return pkgs


def _iter_source_files(root: Path, suffixes: tuple[str, ...]) -> list[Path]:
    if not root.is_dir():
        return []
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in {"__pycache__", "node_modules", "dist"} for part in path.parts):
            continue
        if path.suffix in suffixes:
            files.append(path)
    return files


def test_kernel_sdk_and_web_have_zero_builtin_plugin_id_references() -> None:
    plugin_ids = sorted(_discover_plugin_ids())
    pattern = re.compile(
        r"(?<![A-Za-z0-9])(" + "|".join(re.escape(pid) for pid in plugin_ids) + r")(?![A-Za-z0-9])",
        re.IGNORECASE,
    )
    targets = [
        *_iter_source_files(KERNEL_SRC, (".py",)),
        *_iter_source_files(SDK_SRC, (".py",)),
        *_iter_source_files(WEB_SRC, (".ts", ".tsx")),
    ]
    violations: list[str] = []
    for file_path in targets:
        text = file_path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            match = pattern.search(line)
            if match:
                rel = file_path.relative_to(REPO_ROOT).as_posix()
                violations.append(f"{rel}:{lineno}: matched '{match.group(0)}' -> {line.strip()}")
    assert not violations, "Plugin ID references leaked into kernel/SDK/web:\n" + "\n".join(violations)


def test_kernel_and_web_have_zero_hardcoded_plugin_action_ids() -> None:
    targets = [
        *_iter_source_files(KERNEL_SRC, (".py",)),
        *_iter_source_files(WEB_SRC, (".ts", ".tsx")),
    ]
    violations: list[str] = []
    for file_path in targets:
        text = file_path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            for regex in _ACTION_HARDCODE_PATTERNS:
                match = regex.search(line)
                if match:
                    rel = file_path.relative_to(REPO_ROOT).as_posix()
                    violations.append(f"{rel}:{lineno}: matched '{match.group(0)}' -> {line.strip()}")
    assert not violations, "Hardcoded plugin action IDs found in kernel/web:\n" + "\n".join(violations)


def test_kernel_and_sdk_never_import_plugins() -> None:
    forbidden = _discover_plugin_packages()
    targets = [
        *_iter_source_files(KERNEL_SRC, (".py",)),
        *_iter_source_files(SDK_SRC, (".py",)),
    ]
    violations: list[str] = []
    for file_path in targets:
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top in forbidden:
                        rel = file_path.relative_to(REPO_ROOT).as_posix()
                        violations.append(f"{rel}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".", 1)[0]
                if top in forbidden:
                    rel = file_path.relative_to(REPO_ROOT).as_posix()
                    violations.append(f"{rel}:{node.lineno}: from {node.module} import ...")
    assert not violations, "Kernel/SDK must not import plugin packages:\n" + "\n".join(violations)


def test_kernel_has_no_hasattr_plugin_hook_hacks() -> None:
    targets = [
        *_iter_source_files(KERNEL_SRC / "gateway", (".py",)),
        *_iter_source_files(KERNEL_SRC / "api", (".py",)),
    ]
    regex = re.compile(
        r"""hasattr\s*\([^,]+,\s*["'](""" + "|".join(_FORBIDDEN_HASATTR_HOOKS) + r""")["']\s*\)"""
    )
    violations: list[str] = []
    for file_path in targets:
        text = file_path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            match = regex.search(line)
            if match:
                rel = file_path.relative_to(REPO_ROOT).as_posix()
                violations.append(f"{rel}:{lineno}: {line.strip()}")
    assert not violations, "Legacy hasattr plugin hook patches found:\n" + "\n".join(violations)


async def test_bare_kernel_boots_and_runs_with_zero_builtin_plugins(tmp_path: Path) -> None:
    empty_plugins = tmp_path / "empty_plugins"
    empty_plugins.mkdir()
    settings = Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=empty_plugins,
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            health = await client.get("/healthz")
            assert health.status_code == 200
            assert health.json()["plugins_active"] == 0

            login = await client.post(
                "/api/auth/login",
                json={"username": "root", "password": "StrongPassword123!"},
            )
            assert login.status_code == 200

            assert (await client.get("/api/plugins")).json()["plugins"] == []
            assert (await client.get("/api/accounts")).json()["accounts"] == []
            assert (await client.get("/api/models")).json()["models"] == []

            zip_path = tmp_path / "my-provider.zip"
            pack_plugin_directory(FIXTURE_DIR, zip_path)
            upload = await client.post(
                "/api/plugins/upload",
                files={"file": ("my-provider.zip", zip_path.read_bytes(), "application/zip")},
            )
            assert upload.status_code == 200, upload.text
            listed = (await client.get("/api/plugins")).json()["plugins"]
            assert [p["id"] for p in listed] == ["my-provider"]
            assert listed[0]["status"] == "active"
