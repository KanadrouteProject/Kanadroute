"""Typed configuration model for My Provider."""

from __future__ import annotations

from pydantic import BaseModel, Field


class MyProviderConfig(BaseModel):
    api_base: str = Field(default="mock://local", description="上游 API 地址（mock://local 为本地演示模式）")
    auto_checkin: bool = Field(default=True, description="启用每日自动签到")
    checkin_cron: str = Field(default="0 9 * * *", description="签到 Cron 表达式（Asia/Shanghai）")
    reply_prefix: str = Field(default="[MyProvider]", description="演示模式回复前缀")
