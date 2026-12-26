"""Async SQLAlchemy engine, SQLite WAL setup, and idempotent seeding."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from ..config import Settings
from ..security.password import hash_password
from .models import Base, SystemSetting, User, UserGroup

DEFAULT_SYSTEM_SETTINGS: dict[str, object] = {
    "site_name": "Kanadroute",
    "site_subtitle": "统一微内核 2OAPI 网关",
    "allow_registration": False,
    "initial_user_quota_micro": 1_000_000,  # $1.00
    "allow_uv_install": True,
    "metrics_public": False,
    "pool_low_health_threshold": 0.3,
    "global_concurrency_limit": 0,
    "free_models_global": [],
    "model_sync_enabled": True,
    "model_sync_interval_minutes": 30,
    "model_sync_on_startup": True,
    "model_sync_prune_stale": True,
    "instance_id": "",
    "auth_wallpapers": {
        "items": [
            {
                "id": "default",
                "url": "/wallpapers/default-auth.jpg",
                "label": "默认壁纸",
                "builtin": True,
            }
        ],
        "rotation_enabled": True,
        "interval_seconds": 8,
        "order": "sequential",
        "blur_strength": 24,
    },
}


class Database:
    """Owns the async SQLAlchemy engine and session factory."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        is_sqlite = database_url.startswith("sqlite")
        connect_args = {"timeout": 15} if is_sqlite else {}
        self.engine: AsyncEngine = create_async_engine(
            database_url,
            echo=False,
            future=True,
            connect_args=connect_args,
        )
        if is_sqlite:

            @event.listens_for(self.engine.sync_engine, "connect")
            def _set_sqlite_pragmas(dbapi_conn, _connection_record) -> None:
                cursor = dbapi_conn.cursor()
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.close()

        self.session_factory = async_sessionmaker(
            bind=self.engine, class_=AsyncSession, expire_on_commit=False
        )

    async def init(self, settings: Settings | None = None) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.run_sync(_ensure_request_log_columns)
        await self.seed_defaults(settings)

    async def seed_defaults(self, settings: Settings | None = None) -> None:
        async with self.session_factory() as session:
            # Default user groups
            existing_groups = {
                g.name: g for g in (await session.execute(select(UserGroup))).scalars().all()
            }
            if "default" not in existing_groups:
                session.add(
                    UserGroup(
                        name="default",
                        description="默认用户分组",
                        multiplier=1.0,
                        is_default=True,
                    )
                )
            if "vip" not in existing_groups:
                session.add(
                    UserGroup(
                        name="vip",
                        description="VIP 优惠分组",
                        multiplier=0.8,
                        is_default=False,
                    )
                )
            if "free" not in existing_groups:
                session.add(
                    UserGroup(
                        name="free",
                        description="免费模型体验分组",
                        multiplier=0.0,
                        is_default=False,
                    )
                )
            await session.flush()

            # Default system settings
            for key, default_val in DEFAULT_SYSTEM_SETTINGS.items():
                row = await session.get(SystemSetting, key)
                if row is None:
                    val = default_val
                    if settings is not None:
                        if key == "allow_uv_install":
                            val = settings.allow_uv_install
                        elif key == "metrics_public":
                            val = settings.metrics_public
                    if key == "instance_id" and not val:
                        from .models import new_id

                        val = new_id()
                    session.add(SystemSetting(key=key, value_json=val))
                elif key == "instance_id" and not row.value_json:
                    from .models import new_id

                    row.value_json = new_id()

            # Optional env-seeded root account when DB has 0 users
            if settings and settings.root_username and settings.root_password:
                user_count = (await session.execute(select(func.count(User.id)))).scalar() or 0
                if user_count == 0:
                    default_group = (
                        await session.execute(
                            select(UserGroup).where(UserGroup.name == "default")
                        )
                    ).scalar_one_or_none()
                    session.add(
                        User(
                            username=settings.root_username.strip(),
                            password_hash=hash_password(settings.root_password),
                            role="root",
                            status="active",
                            group_id=default_group.id if default_group else None,
                            quota_micro=1_000_000_000,  # $1000
                        )
                    )
            await session.commit()

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.session_factory() as s:
            yield s

    async def close(self) -> None:
        await self.engine.dispose()


def _ensure_request_log_columns(sync_conn) -> None:
    """Add newly introduced request log columns on existing SQLite databases."""
    try:
        rows = sync_conn.exec_driver_sql("PRAGMA table_info(request_logs)").fetchall()
    except Exception:
        return
    cols = {row[1] for row in rows}
    if rows and "cache_creation_tokens" not in cols:
        sync_conn.exec_driver_sql(
            "ALTER TABLE request_logs ADD COLUMN cache_creation_tokens INTEGER DEFAULT 0"
        )
