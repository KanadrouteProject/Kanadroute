# My Provider 插件开发与 AI 协作指南（AGENT.md）

本目录是 **Kanadroute** 官方插件启动模板（由 `kanadroute plugin new <name>` 克隆生成），供开发者与 AI Agent 快速构建**即插即用、免重启热加载、带侧边栏专属管理页面**的上游 Provider 插件。

> 核心文档索引：
> - [docs/quickstart.md](docs/quickstart.md) — 从创建到热上传的 5 分钟上手指南
> - [docs/builtin-pages.md](docs/builtin-pages.md) — **微内核 Builtin 页面快速开发完整手册**（侧边栏专属账号工作台、自定义列、统计卡片、行内/批量动作与扩展面板）

---

## 1. 目录结构

```text
my-provider/
├── plugin.toml                     # 必选：插件清单、能力声明、区域与 PyPI 依赖
├── icon.svg                        # 可选：插件展示图标（png/svg/webp/jpg/gif/ico 等常见格式）
├── pyproject.toml                  # 可选：本地开发调试配置
├── README.md                       # 入口说明
├── AGENT.md                        # 本文件：开发规范与 AI Agent 协作约定
├── docs/
│   ├── quickstart.md               # 快速开始指南
│   └── builtin-pages.md            # Builtin 侧边栏页面开发参考
├── src/
│   └── my_provider_plugin/
│       ├── __init__.py             # 导出 MyProviderPlugin
│       ├── config.py               # Pydantic v2 配置模型（驱动热更新配置表单）
│       └── plugin.py               # 核心 ProviderPlugin 实现
└── tests/
    └── test_plugin_contract.py     # 基于 kanadroute_sdk.testing 的契约测试
```

---

## 2. 插件核心工程红线

1. **零默认写死模型**：
   - `fetch_models(self, account, *, region="default", force=False)` 必须通过 `self.ctx.http_client` **动态从上游拉取实时模型列表**。
   - 当 `account is None` 或上游无返回时**必须返回 `[]`**，禁止写死静态回退模型清单。
   - （模板仅在绑定 `mock://local` 演示账号后返回 `my-provider/demo-chat` 用于本地联调。）
2. **数据隔离、安全与脱敏（无数据库入口点）**：
   - 插件账号**不存储在微内核数据库中**，而是每个账号一个独立 JSON 文件位于 `data/plugins/<plugin_id>/accounts/<account_id>.json`（敏感字段经 AES-256-GCM 加密写入 `secrets_encrypted`）；签到 WAL 位于 `data/plugins/<plugin_id>/wal/<account_id>/<biz_date>.json`。
   - `kanadroute-sdk` **不提供任何数据库访问入口**，插件一律通过 `ctx.accounts_dir`、`ctx.data_dir`、`ctx.get_accounts()`、`ctx.save_account_secrets()`、`ctx.wal_journal` 读写数据。
   - 任何新获取的 Token / Key / AK / SK 应通过 `ctx.save_account_secrets(..., increment_generation=True)` 加密保存，并调用 `ctx.register_secrets_for_redaction([...])` 注册脱敏。
   - 标记重登锁定时**必须**传入 `expected_generation=account.cred_generation`，防止并发刷新竞态误锁新凭证。
   - 禁止在聊天热路径创建独立 `httpx.AsyncClient`，统一复用 `self.ctx.http_client`。
3. **依赖限制**：
   - `plugin.toml` 的 `dependencies` 仅允许标准 PyPI PEP 508 包名，严禁 `git+`、`http(s)://` 或本地路径。
4. **副作用操作幂等**：
   - 每日签到、领奖等有副作用操作应结合 `ctx.wal_journal`（Fail-Closed 写前日志）实现 at-most-once 保护。
5. **中文文案规范**：
   - `plugin.toml` 的 `description`，以及所有 `FieldHint`、`AuthFlowSpec`、`AccountActionSpec`、`BuiltinPageSpec`、`BuiltinStatSpec`、`DetailSection`、`ScheduledJobSpec` 和面向用户的错误提示**必须使用清晰简明的中文**。

---

## 3. 微内核 Builtin 侧边栏页面（零前端编译）

Kanadroute 微内核同时保留：
- **统一门户**：`运营控制台 → 上游账号池`（`/admin/accounts`）——跨插件汇总管理全部账号。
- **插件专属侧边栏工作区**：`插件工作区 → <你的插件>`（`/admin/p/{plugin_id}/{page_id}`）——体现插件独有字段、区域筛选、统计指标、风险告警、行内按钮与批量操作。

**只需在插件 Python 代码中做两件事即可自动出现在左侧侧边栏：**

1. 在 `get_ui_schema()` 返回的 `PluginUISchema` 中声明 `builtin_pages=[BuiltinPageSpec(...)]`：
   - 设置 `id`、`label`、`title`、`description`、`icon`、`sidebar_order`、`show_region_filter`
   - 用 `columns=[BuiltinColumnSpec(...)]` 定义该插件独有列（支持点路径读取账号字段、`extras.*`、`state.*`）
   - 用 `inline_actions` 与 `toolbar_actions` 复用 `account_actions` 中声明的按钮 ID
2. 覆盖 `async def get_builtin_page_data(self, page_id: str, accounts: list[AccountContext]) -> BuiltinPagePayload`：
   - 返回动态 KPI 卡片 `stats`（`BuiltinStatSpec`）
   - 返回顶部提示/告警 `alerts`
   - 返回任意扩展面板 `sections`（`DetailSection`：`kv_grid` / `progress_bars` / `badge_list` / `table` / `alert`）
   - 返回每行自定义计算字段 `row_extras[account.id]`（在列中用 `extras.<key>` 引用）

详细字段说明与完整示例代码见 [docs/builtin-pages.md](docs/builtin-pages.md)。

---

## 4. 校验、打包与发布流程

> Windows PowerShell 5.1 请使用 `;` 串联命令，不要使用 `&&` 或 `||`。

```powershell
# 1. 运行契约测试（自动校验 builtin_pages 动作引用与 get_builtin_page_data）
uv run pytest tests -v

# 2. 运行 Kanadroute 官方清单校验与隔离子进程导入预检
uv run kanadroute plugin validate .

# 3. 打包为可上传安装的 .zip 插件包（输出 SHA-256 摘要）
uv run kanadroute plugin pack . -o dist/my-provider-1.0.0.zip
```

打包完成后，以 `Root` 身份登录 Kanadroute 控制台 →「插件中心」→「上传插件包 (.zip)」，免重启热加载成功后：
- 左侧侧边栏 **`插件工作区`** 将自动出现该插件的专属菜单项（含实时账号数徽标），并默认显示插件根目录提供的图片图标。
- 统一入口「上游账号池」仍可同时查看和操作该插件的账号。
