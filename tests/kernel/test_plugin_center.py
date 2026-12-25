"""Plugin center listing: README, homepage, and builtin plugins with missing deps."""

from __future__ import annotations

import shutil
from pathlib import Path

from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.kernel.plugin_installer import find_missing_dependencies

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGINS_ROOT = REPO_ROOT / "plugins"
TEMPLATE_DIR = REPO_ROOT / "tests" / "fixtures" / "my-provider"


def _settings(tmp_path: Path, builtin_dir: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=builtin_dir,
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )


def test_find_missing_dependencies_detects_unknown_package() -> None:
    missing = find_missing_dependencies(["kanadroute-missing-dep-xyz>=1"])
    assert missing == ["kanadroute-missing-dep-xyz>=1"]
    assert find_missing_dependencies(["pydantic>=2"]) == []


async def test_builtin_plugin_readme_and_homepage(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path, PLUGINS_ROOT))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            listed = {item["id"]: item for item in (await client.get("/api/plugins")).json()["plugins"]}
            workbuddy = listed["workbuddy"]
            assert workbuddy["has_readme"] is True
            assert workbuddy["homepage"] == "https://github.com/KanadrouteProject/kanadroute-plugin-workbuddy"
            readme = await client.get("/api/plugins/workbuddy/readme")
            assert readme.status_code == 200
            body = readme.json()
            assert "WorkBuddy" in body["markdown"] or "CodeBuddy" in body["markdown"]


async def test_builtin_plugin_with_missing_deps_is_listed(tmp_path: Path) -> None:
    builtin_dir = tmp_path / "plugins"
    plugin_dir = builtin_dir / "needs-deps"
    shutil.copytree(TEMPLATE_DIR, plugin_dir)
    toml_path = plugin_dir / "plugin.toml"
    text = toml_path.read_text(encoding="utf-8")
    text = text.replace('id = "my-provider"', 'id = "needs-deps"')
    text = text.replace("dependencies = []", 'dependencies = ["kanadroute-missing-dep-xyz>=1"]')
    toml_path.write_text(text, encoding="utf-8")
    (plugin_dir / "README.md").write_text("# Needs Deps\n\nThis plugin is waiting for dependencies.\n", encoding="utf-8")

    app = create_app(_settings(tmp_path, builtin_dir))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            listed = {item["id"]: item for item in (await client.get("/api/plugins")).json()["plugins"]}
            assert "needs-deps" in listed
            item = listed["needs-deps"]
            assert item["needs_deps_install"] is True
            assert item["missing_deps"] == ["kanadroute-missing-dep-xyz>=1"]
            assert item["has_readme"] is True
            assert item["status"] == "error"
            readme = await client.get("/api/plugins/needs-deps/readme")
            assert readme.status_code == 200
            assert "waiting for dependencies" in readme.json()["markdown"]


async def test_builtin_plugin_deps_install_persists_under_data_dir(tmp_path: Path, monkeypatch) -> None:
    builtin_dir = tmp_path / "plugins"
    plugin_dir = builtin_dir / "needs-deps"
    shutil.copytree(TEMPLATE_DIR, plugin_dir)
    toml_path = plugin_dir / "plugin.toml"
    text = toml_path.read_text(encoding="utf-8")
    text = text.replace('id = "my-provider"', 'id = "needs-deps"')
    text = text.replace("dependencies = []", 'dependencies = ["kanadroute-fake-dep>=1.0"]')
    toml_path.write_text(text, encoding="utf-8")

    captured_targets: list[Path] = []

    def fake_install(deps: list[str], target_dir: Path) -> list[str]:
        captured_targets.append(target_dir)
        dist_info = target_dir / "kanadroute_fake_dep-1.0.0.dist-info"
        dist_info.mkdir(parents=True, exist_ok=True)
        (dist_info / "METADATA").write_text(
            "Metadata-Version: 2.1\nName: kanadroute-fake-dep\nVersion: 1.0.0\n",
            encoding="utf-8",
        )
        return list(deps)

    monkeypatch.setattr("kanadroute.kernel.plugin_manager.install_missing_dependencies", fake_install)

    settings = _settings(tmp_path, builtin_dir)
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            resp = await client.post("/api/plugins/needs-deps/install-deps")
            assert resp.status_code == 200, resp.text
            expected_target = settings.resolved_data_dir() / "plugins" / "needs-deps" / ".deps"
            assert captured_targets == [expected_target]
            assert expected_target.is_dir()
            assert not (plugin_dir / ".deps").exists()

            listed = {item["id"]: item for item in (await client.get("/api/plugins")).json()["plugins"]}
            item = listed["needs-deps"]
            assert item["needs_deps_install"] is False
            assert item["missing_deps"] == []
            assert item["status"] == "active"


async def test_extra_plugins_dir_loads_alongside_builtin_plugins(tmp_path: Path) -> None:
    extra_dir = tmp_path / "extra-plugins"
    plugin_dir = extra_dir / "custom-extra"
    shutil.copytree(TEMPLATE_DIR, plugin_dir)
    toml_path = plugin_dir / "plugin.toml"
    text = toml_path.read_text(encoding="utf-8")
    text = text.replace('id = "my-provider"', 'id = "custom-extra"')
    text = text.replace('name = "My Provider"', 'name = "Custom Extra"')
    text = text.replace("my_provider_plugin", "custom_extra_plugin")
    toml_path.write_text(text, encoding="utf-8")
    (plugin_dir / "src" / "my_provider_plugin").rename(plugin_dir / "src" / "custom_extra_plugin")

    settings = Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=PLUGINS_ROOT,
        extra_plugins_dir=extra_dir,
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            listed = {item["id"]: item for item in (await client.get("/api/plugins")).json()["plugins"]}
            assert "workbuddy" in listed
            assert listed["workbuddy"]["status"] == "active"
            assert "custom-extra" in listed
            assert listed["custom-extra"]["status"] == "active"
