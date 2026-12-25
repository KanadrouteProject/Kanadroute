"""Plugin-provided image icons: discovery, serving, path safety, and sidebar defaults."""

from __future__ import annotations

import shutil
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.kernel.plugin_icons import resolve_plugin_icon_file
from kanadroute.kernel.plugin_installer import pack_plugin_directory
from kanadroute_sdk import PluginManifest

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGINS_ROOT = REPO_ROOT / "plugins"
TEMPLATE_DIR = REPO_ROOT / "tests" / "fixtures" / "my-provider"

# 1x1 PNG
_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=PLUGINS_ROOT,
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )


def test_builtin_plugins_provide_image_icons() -> None:
    expected = {
        "qodercn": "icon.png",
        "traecn": "icon.png",
        "codearts": "icon.svg",
        "workbuddy": "icon.svg",
        "apiconnector": "icon.svg",
    }
    for plugin_id, filename in expected.items():
        plugin_dir = PLUGINS_ROOT / plugin_id
        manifest = PluginManifest.from_toml_file(plugin_dir / "plugin.toml")
        assert manifest.icon == filename
        icon_file = resolve_plugin_icon_file(plugin_dir, manifest.icon)
        assert icon_file is not None
        assert icon_file.name == filename
        assert icon_file.is_file()
        assert icon_file.stat().st_size > 0


def test_resolve_plugin_icon_rejects_path_escape(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "plug"
    plugin_dir.mkdir()
    outside = tmp_path / "secret.png"
    outside.write_bytes(_PNG_1X1)
    (plugin_dir / "icon.png").write_bytes(_PNG_1X1)
    assert resolve_plugin_icon_file(plugin_dir, "../secret.png") == (plugin_dir / "icon.png").resolve()
    assert resolve_plugin_icon_file(plugin_dir, "icon.png") == (plugin_dir / "icon.png").resolve()


def test_pack_includes_plugin_icon(tmp_path: Path) -> None:
    out = tmp_path / "qodercn.zip"
    pack_plugin_directory(PLUGINS_ROOT / "qodercn", out)
    import zipfile

    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
    assert "icon.png" in names


async def test_plugin_icon_http_and_sidebar_defaults(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})

            listed = (await client.get("/api/plugins")).json()["plugins"]
            by_id = {item["id"]: item for item in listed}
            for plugin_id in ("qodercn", "traecn", "codearts", "workbuddy", "apiconnector"):
                assert by_id[plugin_id]["has_icon_image"] is True
                assert by_id[plugin_id]["icon_url"]
                icon_resp = await client.get(f"/api/plugins/{plugin_id}/icon")
                assert icon_resp.status_code == 200, icon_resp.text
                assert icon_resp.headers["content-type"].startswith("image/")
                assert len(icon_resp.content) > 0

            nav = (await client.get("/api/plugins/navigation")).json()["items"]
            for item in nav:
                if item["plugin_id"] in {"qodercn", "traecn", "codearts", "workbuddy"}:
                    assert item["has_icon_image"] is True
                    assert item["icon_url"]
                    assert item["icon_url"].startswith(f"/api/plugins/{item['plugin_id']}/icon")

            tpl_dir = tmp_path / "tpl"
            shutil.copytree(TEMPLATE_DIR, tpl_dir)
            z = tmp_path / "tpl.zip"
            pack_plugin_directory(tpl_dir, z)
            up = await client.post(
                "/api/plugins/upload",
                files={"file": ("tpl.zip", z.read_bytes(), "application/zip")},
            )
            assert up.status_code == 200, up.text
            tpl_icon = await client.get("/api/plugins/my-provider/icon")
            assert tpl_icon.status_code == 200
            assert tpl_icon.headers["content-type"].startswith("image/")

            nav_after = (await client.get("/api/plugins/navigation")).json()["items"]
            mp = next(it for it in nav_after if it["plugin_id"] == "my-provider")
            assert mp["has_icon_image"] is True
            assert mp["icon_url"]
