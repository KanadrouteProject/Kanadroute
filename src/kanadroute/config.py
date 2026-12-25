"""Environment-backed runtime settings for Kanadroute."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Top-level microkernel configuration."""

    model_config = SettingsConfigDict(
        env_prefix="KANADROUTE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "0.0.0.0"
    port: int = 8000
    data_dir: Path = Field(default_factory=lambda: Path("./data"))
    builtin_plugins_dir: Path | None = None
    extra_plugins_dir: Path | None = None
    web_dist_dir: Path | None = None
    database_url: str | None = None
    master_key: str | None = None
    session_secret: str | None = None
    root_username: str | None = None
    root_password: str | None = None
    allow_uv_install: bool = True
    plugin_drain_timeout: float = 15.0
    max_body_mb: int = 16
    metrics_public: bool = False
    log_level: str = "INFO"

    def resolved_data_dir(self) -> Path:
        path = self.data_dir.expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        db_path = (self.resolved_data_dir() / "kanadroute.db").as_posix()
        return f"sqlite+aiosqlite:///{db_path}"

    def resolved_builtin_plugins_dir(self) -> Path:
        if self.builtin_plugins_dir:
            return self.builtin_plugins_dir.expanduser().resolve()
        # Default: <repo_root>/plugins relative to src/kanadroute/config.py
        return Path(__file__).resolve().parents[2] / "plugins"

    def resolved_extra_plugins_dir(self) -> Path | None:
        if self.extra_plugins_dir:
            return self.extra_plugins_dir.expanduser().resolve()
        return None

    def resolved_web_dist_dir(self) -> Path:
        if self.web_dist_dir:
            return self.web_dist_dir.expanduser().resolve()
        return Path(__file__).resolve().parents[2] / "web" / "dist"
