"""Contract test for the starter template plugin (including builtin sidebar pages)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = str((ROOT / "src").resolve())
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from kanadroute_sdk import BuiltinPagePayload, PluginManifest  # noqa: E402
from kanadroute_sdk.testing import verify_plugin_contract  # noqa: E402
from my_provider_plugin import MyProviderPlugin  # noqa: E402


async def test_template_plugin_contract(tmp_path: Path) -> None:
    manifest = PluginManifest.from_toml_file(ROOT / "plugin.toml")
    plugin = MyProviderPlugin(manifest)
    await verify_plugin_contract(plugin, tmp_path)

    ui = plugin.get_ui_schema()
    assert any(p.id == "accounts" and p.show_in_sidebar for p in ui.builtin_pages)
    payload = await plugin.get_builtin_page_data("accounts", [])
    assert isinstance(payload, BuiltinPagePayload)
    assert len(payload.stats) >= 1
    assert len(payload.sections) >= 1
