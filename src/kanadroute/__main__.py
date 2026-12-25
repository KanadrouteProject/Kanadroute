"""Kanadroute CLI entrypoint: serve and plugin toolchain."""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import uvicorn

from .app import create_app
from .config import Settings
from .kernel.plugin_installer import (
    PluginInstallError,
    pack_plugin_directory,
    validate_plugin_directory,
)

DEFAULT_PLUGIN_TEMPLATE_REPO = "https://github.com/KanadrouteProject/kanadroute-plugin-template.git"


def _cmd_serve(args: argparse.Namespace) -> int:
    settings = Settings()
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level=settings.log_level.lower())
    return 0


def _cmd_plugin_validate(args: argparse.Namespace) -> int:
    target = Path(args.dir).resolve()
    try:
        manifest, output = validate_plugin_directory(target)
        print(f"VALID: {manifest.id} v{manifest.version} ({manifest.name})")
        if output:
            print(output)
        return 0
    except PluginInstallError as exc:
        print(f"INVALID: {exc}", file=sys.stderr)
        if exc.log:
            print(exc.log, file=sys.stderr)
        return 1


def _cmd_plugin_pack(args: argparse.Namespace) -> int:
    target = Path(args.dir).resolve()
    try:
        from kanadroute_sdk import PluginManifest

        manifest = PluginManifest.from_toml_file(target / "plugin.toml")
        out = (
            Path(args.output).resolve()
            if args.output
            else Path.cwd() / "dist" / f"{manifest.id}-{manifest.version}.zip"
        )
        manifest, digest = pack_plugin_directory(target, out)
        print(f"PACKED: {out}")
        print(f"PLUGIN: {manifest.id} v{manifest.version}")
        print(f"SHA256: {digest}")
        return 0
    except Exception as exc:
        print(f"PACK FAILED: {exc}", file=sys.stderr)
        return 1


def _ignore_template_copy(directory: str, names: list[str]) -> set[str]:
    ignored = {".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv", "dist"}
    return {name for name in names if name in ignored}


def _clone_plugin_template(repo_url: str, dest: Path) -> None:
    git_bin = shutil.which("git")
    if not git_bin:
        raise RuntimeError("git executable not found in PATH; cannot clone the plugin template repository")
    proc = subprocess.run(
        [git_bin, "clone", "--depth", "1", repo_url, str(dest)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"Failed to clone plugin template from {repo_url}: {detail}")


def _resolve_plugin_template(explicit: str | None) -> tuple[Path, tempfile.TemporaryDirectory[str] | None]:
    source = (explicit or os.environ.get("KANADROUTE_PLUGIN_TEMPLATE") or DEFAULT_PLUGIN_TEMPLATE_REPO).strip()
    local = Path(source).expanduser()
    if local.is_dir() and (local / "plugin.toml").is_file():
        return local.resolve(), None
    tmp = tempfile.TemporaryDirectory(prefix="kanadroute-plugin-template-")
    clone_dir = Path(tmp.name) / "template"
    _clone_plugin_template(source, clone_dir)
    if not (clone_dir / "plugin.toml").is_file():
        tmp.cleanup()
        raise RuntimeError(f"Cloned template is missing plugin.toml: {source}")
    return clone_dir, tmp


def _cmd_plugin_new(args: argparse.Namespace) -> int:
    raw_name = args.name.strip().lower().replace(" ", "_").replace("-", "_")
    dest = Path(args.output_dir or raw_name).resolve()
    if dest.exists():
        print(f"Destination already exists: {dest}", file=sys.stderr)
        return 1
    tmp: tempfile.TemporaryDirectory[str] | None = None
    try:
        template_dir, tmp = _resolve_plugin_template(args.template)
        shutil.copytree(template_dir, dest, ignore=_ignore_template_copy)
    except Exception as exc:
        print(f"Failed to load plugin template: {exc}", file=sys.stderr)
        print(
            "Clone https://github.com/KanadrouteProject/kanadroute-plugin-template "
            "or pass --template <local-dir-or-git-url>.",
            file=sys.stderr,
        )
        return 1
    finally:
        if tmp is not None:
            tmp.cleanup()

    pkg_old = dest / "src" / "my_provider_plugin"
    pkg_new = dest / "src" / f"{raw_name}_plugin"
    if pkg_old.is_dir():
        pkg_old.rename(pkg_new)
    for file_path in dest.rglob("*"):
        if file_path.is_file() and file_path.suffix in (".toml", ".py", ".md"):
            text = file_path.read_text(encoding="utf-8")
            text = (
                text.replace("my_provider_plugin", f"{raw_name}_plugin")
                .replace("my-provider", raw_name.replace("_", "-"))
                .replace("My Provider", raw_name.replace("_", " ").title())
            )
            file_path.write_text(text, encoding="utf-8")
    print(f"Created new plugin scaffold at {dest}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kanadroute", description="Kanadroute Microkernel 2OAPI Gateway")
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="Start the Kanadroute server")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.set_defaults(func=_cmd_serve)

    p_plug = sub.add_parser("plugin", help="Plugin development & packaging tools")
    plug_sub = p_plug.add_subparsers(dest="plugin_command", required=True)

    p_new = plug_sub.add_parser("new", help="Scaffold a new plugin from the official plugin template repository")
    p_new.add_argument("name")
    p_new.add_argument("-o", "--output-dir", default=None)
    p_new.add_argument(
        "--template",
        default=None,
        help="Local template directory or git URL (default: official kanadroute-plugin-template repo)",
    )
    p_new.set_defaults(func=_cmd_plugin_new)

    p_val = plug_sub.add_parser("validate", help="Validate plugin manifest and isolated import")
    p_val.add_argument("dir")
    p_val.set_defaults(func=_cmd_plugin_validate)

    p_pack = plug_sub.add_parser("pack", help="Pack a plugin directory into an uploadable .zip")
    p_pack.add_argument("dir")
    p_pack.add_argument("-o", "--output", default=None)
    p_pack.set_defaults(func=_cmd_plugin_pack)

    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        args.host = None
        args.port = None
        return _cmd_serve(args)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
