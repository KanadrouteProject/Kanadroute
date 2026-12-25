"""Scaffold a plugin from a local template directory."""

from __future__ import annotations

from pathlib import Path

from kanadroute.__main__ import main
from kanadroute_sdk import PluginManifest

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "my-provider"


def test_plugin_new_from_local_template(tmp_path: Path) -> None:
    dest = tmp_path / "awesome-api"
    rc = main(["plugin", "new", "awesome-api", "-o", str(dest), "--template", str(FIXTURE)])
    assert rc == 0
    manifest = PluginManifest.from_toml_file(dest / "plugin.toml")
    assert manifest.id == "awesome-api"
    assert (dest / "src" / "awesome_api_plugin" / "plugin.py").is_file()
    assert not (dest / ".git").exists()
