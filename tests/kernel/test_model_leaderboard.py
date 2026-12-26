"""Model usage leaderboard aggregation and popular-model icon mapping."""

from __future__ import annotations

from pathlib import Path

from httpx import ASGITransport, AsyncClient
from kanadroute.app import create_app
from kanadroute.config import Settings
from kanadroute.db.models import RequestLog
from kanadroute.kernel.model_icons import candidate_icon_urls, detect_image_type, resolve_icon_key


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        builtin_plugins_dir=Path(__file__).resolve().parents[2] / "plugins",
        web_dist_dir=tmp_path / "noweb",
        root_username="root",
        root_password="StrongPassword123!",
        metrics_public=True,
    )


def test_resolve_icon_key_for_popular_models() -> None:
    assert resolve_icon_key("gpt-4o") == "openai"
    assert resolve_icon_key("openai/gpt-4.1") == "openai"
    assert resolve_icon_key("claude-sonnet-4") == "claude"
    assert resolve_icon_key("qwen3-max") == "qwen"
    assert resolve_icon_key("deepseek-chat") == "deepseek"
    assert resolve_icon_key("kimi-k2") == "kimi"
    assert resolve_icon_key("unknown-lab-model") is None


def test_icon_pipeline_accepts_any_common_image_and_prefers_color() -> None:
    assert detect_image_type(b"\x89PNG\r\n\x1a\nxxxx") == (".png", "image/png")
    assert detect_image_type(b"\xff\xd8\xff\xe0xxxx") == (".jpg", "image/jpeg")
    assert detect_image_type(b"RIFF\x00\x00\x00\x00WEBP") == (".webp", "image/webp")
    assert detect_image_type(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>") == (".svg", "image/svg+xml")
    urls = candidate_icon_urls("claude", "light")
    assert urls[0].endswith("/light/claude-color.png")
    assert any(url.endswith("/claude-color.svg") for url in urls)
    assert any(url.endswith("/icons/claude.svg") for url in urls)
    assert urls[-1].endswith("/logos/claude.svg")


async def test_leaderboard_aggregates_usage_credits_tokens_and_cache(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))
    async with app.router.lifespan_context(app):
        kernel = app.state.kernel
        async with kernel.db.session() as session:
            session.add_all(
                [
                    RequestLog(
                        request_id="r1",
                        public_model="gpt-4o",
                        upstream_model="gpt-4o",
                        plugin_id="apiconnector",
                        prompt_tokens=100,
                        completion_tokens=20,
                        cached_tokens=40,
                        cache_creation_tokens=5,
                        upstream_credits=1.5,
                        status_code=200,
                    ),
                    RequestLog(
                        request_id="r2",
                        public_model="gpt-4o",
                        upstream_model="gpt-4o",
                        plugin_id="apiconnector",
                        prompt_tokens=50,
                        completion_tokens=10,
                        cached_tokens=10,
                        cache_creation_tokens=0,
                        upstream_credits=0.5,
                        status_code=200,
                    ),
                    RequestLog(
                        request_id="r3",
                        public_model="claude-sonnet-4",
                        upstream_model="claude-sonnet-4",
                        plugin_id="apiconnector",
                        prompt_tokens=80,
                        completion_tokens=30,
                        cached_tokens=8,
                        cache_creation_tokens=2,
                        upstream_credits=3.0,
                        status_code=200,
                    ),
                ]
            )
            await session.commit()

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await client.post("/api/auth/login", json={"username": "root", "password": "StrongPassword123!"})
            by_requests = await client.get("/api/models/leaderboard?hours=0&sort=requests")
            assert by_requests.status_code == 200
            payload = by_requests.json()
            assert payload["totals"]["requests"] == 3
            assert payload["totals"]["cached_tokens"] == 58
            assert payload["totals"]["credits"] == 5.0
            assert payload["items"][0]["model"] == "gpt-4o"
            assert payload["items"][0]["requests"] == 2
            assert payload["items"][0]["total_tokens"] == 180
            assert payload["items"][0]["cached_tokens"] == 50
            assert payload["items"][0]["credits"] == 2.0
            assert payload["items"][0]["icon_key"] == "openai"
            assert payload["items"][0]["icon_url"].startswith("/api/models/icon?model=")

            by_credits = await client.get("/api/models/leaderboard?hours=0&sort=credits")
            assert by_credits.json()["items"][0]["model"] == "claude-sonnet-4"

            square = await client.get("/api/models")
            assert square.status_code == 200
            # Catalog may be empty without accounts; icon helper is still covered by leaderboard.
            missing = await client.get("/api/models/icon?model=unknown-lab-model")
            assert missing.status_code == 404
