"""Reference ProviderPlugin implementation with mock streaming, OAuth demo, quota, and check-in."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

from kanadroute_sdk import (
    AccountActionSpec,
    AccountContext,
    ActionResult,
    AuthFlowPollResult,
    AuthFlowSession,
    AuthFlowSpec,
    BuiltinColumnSpec,
    BuiltinPagePayload,
    BuiltinPageSpec,
    BuiltinStatSpec,
    CanonicalChatRequest,
    DetailSection,
    FieldHint,
    ImportedAccountBundle,
    ModelDescriptor,
    PluginManifest,
    PluginUISchema,
    PreparedRequest,
    ProviderPlugin,
    QuotaBucket,
    QuotaSnapshot,
    ScheduledJobSpec,
    SettingsSectionSpec,
    StreamEvent,
    StreamEventKind,
    UsageData,
)
from pydantic import BaseModel

from .config import MyProviderConfig


class MyProviderPlugin(ProviderPlugin):
    """Minimal yet complete reference plugin compatible with Kanadroute hot-upload."""

    def __init__(self, manifest: PluginManifest) -> None:
        super().__init__(manifest)
        self._sessions: dict[str, float] = {}

    def get_config_model(self) -> type[BaseModel]:
        return MyProviderConfig

    def get_ui_schema(self) -> PluginUISchema:
        return PluginUISchema(
            auth_flows=[
                AuthFlowSpec(
                    id="api_key",
                    label="API Token 添加",
                    description="填入任意示例令牌快速创建账号",
                    kind="form",
                    fields=[
                        FieldHint(name="alias", label="账号备注", placeholder="演示账号"),
                        FieldHint(name="token", label="访问令牌", input_type="password", required=True),
                    ],
                ),
                AuthFlowSpec(
                    id="device_demo",
                    label="模拟 OAuth 授权",
                    description="演示异步 Device Polling 授权流程",
                    kind="device_poll",
                ),
            ],
            account_actions=[
                AccountActionSpec(
                    id="checkin",
                    label="每日签到",
                    supports_single=True,
                    supports_batch=True,
                    icon="calendar-check",
                ),
                AccountActionSpec(
                    id="quota",
                    label="刷新额度",
                    supports_single=True,
                    supports_batch=True,
                    icon="coins",
                ),
            ],
            settings_sections=[
                SettingsSectionSpec(
                    id="general",
                    title="基础配置",
                    description="插件运行时参数与签到调度设置",
                    fields=[
                        FieldHint(name="api_base", label="API Base URL", input_type="text"),
                        FieldHint(name="reply_prefix", label="演示回复前缀", input_type="text"),
                        FieldHint(name="auto_checkin", label="每日自动签到", input_type="boolean"),
                        FieldHint(name="checkin_cron", label="签到 Cron", input_type="cron"),
                    ],
                )
            ],
            builtin_pages=[
                BuiltinPageSpec(
                    id="accounts",
                    label="My Provider 账号",
                    title="My Provider 账号工作台",
                    description="通过微内核 BuiltinPageSpec 零前端编译快速生成的插件专属侧边栏页面示例",
                    icon="sparkles",
                    kind="accounts",
                    show_in_sidebar=True,
                    sidebar_order=50,
                    show_health_card=True,
                    show_region_filter=False,
                    show_jobs_card=True,
                    columns=[
                        BuiltinColumnSpec(key="kind", label="凭证类型", format="badge"),
                        BuiltinColumnSpec(key="credits_remaining", label="剩余积分", format="number", align="right"),
                        BuiltinColumnSpec(key="last_checkin", label="每日签到", format="badge"),
                        BuiltinColumnSpec(key="extras.tier", label="示例等级", format="badge"),
                    ],
                    inline_actions=["checkin", "quota"],
                    toolbar_actions=["checkin", "quota"],
                    banner="此页面完全由 My Provider 插件通过 BuiltinPageSpec + get_builtin_page_data() 声明生成，无需编写前端代码。",
                )
            ],
        )

    async def get_builtin_page_data(
        self,
        page_id: str,  # noqa: ARG002
        accounts: list[AccountContext],
    ) -> BuiltinPagePayload:
        cfg = self.ctx.get_config() if self.ctx else MyProviderConfig()
        enabled_cnt = sum(1 for a in accounts if a.enabled and not a.reauth_required)
        total_credits = sum(float(a.state.get("credits_remaining") or 0) for a in accounts)
        row_extras: dict[str, dict[str, Any]] = {}
        for a in accounts:
            rem = float(a.state.get("credits_remaining") or 0)
            row_extras[a.id] = {"tier": "演示 Pro" if rem >= 1000 else "标准"}
        return BuiltinPagePayload(
            stats=[
                BuiltinStatSpec(id="total", label="账号总数", value=str(len(accounts)), description="已绑定示例账号"),
                BuiltinStatSpec(id="enabled", label="可用账号", value=str(enabled_cnt), description="启用且无需重登"),
                BuiltinStatSpec(id="credits", label="累计演示积分", value=f"{total_credits:,.0f}", description="通过「刷新额度 / 每日签到」更新"),
                BuiltinStatSpec(
                    id="checkin",
                    label="自动签到调度",
                    value="已开启" if getattr(cfg, "auto_checkin", True) else "已关闭",
                    description=str(getattr(cfg, "checkin_cron", "0 9 * * *")),
                ),
            ],
            sections=[
                DetailSection(
                    id="runtime_overview",
                    title="插件运行概览",
                    kind="kv_grid",
                    data={
                        "API Base": getattr(cfg, "api_base", "https://api.example.com"),
                        "回复前缀": getattr(cfg, "reply_prefix", "[MyProvider]"),
                        "签到 Cron": getattr(cfg, "checkin_cron", "0 9 * * *"),
                        "页面模式": "BuiltinPageSpec（零前端编译）",
                    },
                )
            ],
            row_extras=row_extras,
        )

    async def fetch_models(
        self,
        account: AccountContext | None,
        *,
        region: str = "default",
        force: bool = False,  # noqa: ARG002
    ) -> list[ModelDescriptor]:
        # 正式插件应通过 self.ctx.http_client 动态拉取上游模型列表，禁止写死默认模型。
        # 此处仅在已绑定 mock://local 演示账号后返回模板演示模型。
        if account is None:
            return []
        return [
            ModelDescriptor(
                id="my-provider/demo-chat",
                display_name="Demo Chat (Template)",
                region=region,
                context_window=128000,
                max_output_tokens=8192,
                supports_tools=True,
                supports_reasoning=True,
                reasoning_efforts=["low", "medium", "high"],
                default_reasoning_effort="medium",
                is_free_model=True,
                description="由 my-provider 插件模板提供的内置流式演示模型。",
            )
        ]

    async def prepare_request(
        self,
        account: AccountContext,  # noqa: ARG002
        req: CanonicalChatRequest,
    ) -> PreparedRequest:
        return PreparedRequest(
            url="mock://local/chat",
            method="POST",
            headers={},
            body={"model": req.model, "messages": req.messages},
            model_id=req.model,
        )

    async def stream_chat(
        self,
        account: AccountContext,  # noqa: ARG002
        prepared: PreparedRequest,
    ) -> AsyncIterator[StreamEvent]:
        cfg = self.ctx.get_config() if self.ctx else MyProviderConfig()
        prefix = getattr(cfg, "reply_prefix", "[MyProvider]")
        body = prepared.body if isinstance(prepared.body, dict) else {}
        msgs = body.get("messages", [])
        last_user = next(
            (str(m.get("content", "")) for m in reversed(msgs) if m.get("role") == "user"),
            "hello",
        )
        yield StreamEvent(
            kind=StreamEventKind.DELTA,
            reasoning_content="Preparing template mock response...",
        )
        reply = f"{prefix} Echo: {last_user}"
        for chunk in (reply[: max(1, len(reply) // 2)], reply[max(1, len(reply) // 2) :]):
            await asyncio.sleep(0.01)
            yield StreamEvent(kind=StreamEventKind.DELTA, content=chunk)
        yield StreamEvent(
            kind=StreamEventKind.FINISH,
            finish_reason="stop",
            usage=UsageData(
                prompt_tokens=max(4, len(last_user) // 2),
                completion_tokens=max(4, len(reply) // 2),
                total_tokens=max(8, (len(last_user) + len(reply)) // 2),
                reasoning_tokens=6,
            ),
        )
        yield StreamEvent(kind=StreamEventKind.DONE)

    async def start_auth_flow(
        self,
        flow_id: str,
        params: dict[str, Any],
        *,
        region: str = "default",
        target_account: AccountContext | None = None,
    ) -> AuthFlowSession:
        sid = uuid.uuid4().hex
        now = time.time()
        if flow_id == "api_key":
            token = str(params.get("token") or "").strip()
            if not token:
                raise ValueError("token is required")
            return AuthFlowSession(
                session_id=sid,
                plugin_id=self.manifest.id,
                flow_id=flow_id,
                region=region,
                target_account_id=target_account.id if target_account else None,
                status="pending",
                message="Submitting token...",
                created_at=now,
                expires_at=now + 60,
                metadata={"token": token, "alias": str(params.get("alias") or "Demo Account")},
            )
        self._sessions[sid] = now
        return AuthFlowSession(
            session_id=sid,
            plugin_id=self.manifest.id,
            flow_id=flow_id,
            region=region,
            target_account_id=target_account.id if target_account else None,
            status="pending",
            auth_url="https://example.com/mock-oauth",
            message="Mock OAuth started; will succeed on next poll.",
            created_at=now,
            expires_at=now + 300,
        )

    async def poll_auth_flow(self, session: AuthFlowSession) -> AuthFlowPollResult:
        if session.flow_id == "api_key":
            tok = str(session.metadata.get("token") or "")
            alias = str(session.metadata.get("alias") or "Demo Account")
            return AuthFlowPollResult(
                status="completed",
                message="Account added",
                account_bundle=ImportedAccountBundle(
                    external_uid=f"demo-{uuid.uuid4().hex[:8]}",
                    region=session.region,
                    alias=alias,
                    kind="pat",
                    secrets={"access_token": tok},
                    state={"credits_remaining": 1000.0},
                ),
            )
        self._sessions.pop(session.session_id, None)
        return AuthFlowPollResult(
            status="completed",
            message="Mock OAuth completed",
            account_bundle=ImportedAccountBundle(
                external_uid=f"oauth-{uuid.uuid4().hex[:8]}",
                region=session.region,
                alias="Mock OAuth Account",
                kind="oauth",
                secrets={"access_token": f"mock-{uuid.uuid4().hex}"},
                state={"credits_remaining": 1000.0},
            ),
        )

    async def fetch_quota(self, account: AccountContext) -> QuotaSnapshot:
        rem = float(account.state.get("credits_remaining", 1000.0))
        return QuotaSnapshot(
            total_remaining=rem,
            total_used=max(0.0, 1000.0 - rem),
            hard_limit=1000.0,
            unit="credits",
            plan="Template Demo",
            buckets=[
                QuotaBucket(
                    key="general",
                    label="通用额度",
                    total=1000.0,
                    used=max(0.0, 1000.0 - rem),
                    remaining=rem,
                )
            ],
        )

    async def execute_action(
        self,
        action_id: str,
        account: AccountContext | None,
        params: dict[str, Any],  # noqa: ARG002
    ) -> ActionResult:
        if account is None:
            return ActionResult(ok=False, message="Account required")
        if action_id == "checkin":
            now_iso = datetime.now(timezone.utc).isoformat()
            rem = float(account.state.get("credits_remaining", 1000.0)) + 50.0
            return ActionResult(
                ok=True,
                message="签到成功，奖励 +50 积分",
                state_patch={
                    "credits_remaining": rem,
                    "last_checkin": "claimed",
                    "last_checkin_at": now_iso,
                },
            )
        if action_id == "quota":
            snap = await self.fetch_quota(account)
            return ActionResult(ok=True, message=f"剩余额度: {snap.total_remaining}", quota=snap)
        return ActionResult(ok=False, message=f"Unknown action: {action_id}")

    async def get_account_detail_sections(self, account: AccountContext) -> list[DetailSection]:
        snap = await self.fetch_quota(account)
        return [
            DetailSection(
                id="quota",
                title="额度概览",
                kind="progress_bars",
                data=[b.model_dump() for b in snap.buckets],
            )
        ]

    def get_scheduled_jobs(self) -> list[ScheduledJobSpec]:
        cfg = self.ctx.get_config() if self.ctx else MyProviderConfig()
        return [
            ScheduledJobSpec(
                id="daily_checkin",
                label="每日自动签到",
                trigger="cron",
                cron=getattr(cfg, "checkin_cron", "0 9 * * *"),
                timezone="Asia/Shanghai",
                enabled=bool(getattr(cfg, "auto_checkin", True)),
                handler_name="run_scheduled_job",
            )
        ]
