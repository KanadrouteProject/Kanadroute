# Kanadroute 插件开发指南

Kanadroute 采用微内核 + 声明式插件架构。无论是官方内置插件还是第三方远程上传插件，均遵循同一套 `kanadroute-sdk` 契约。框架特性见 [plugin-framework.md](plugin-framework.md)。

官方启动模板已独立发布：[plugin-template.md](plugin-template.md)。

## 1. 创建插件

```powershell
uv run kanadroute plugin new my-provider -o my-provider
Set-Location my-provider
```

标准目录结构：

```text
my-provider/
├── plugin.toml              # 必选：插件清单、能力声明与 PyPI 依赖
├── icon.svg                 # 可选：插件展示图标，支持 png/svg/webp/jpg/gif/ico 等常见图片格式
├── pyproject.toml           # 可选：本地开发调试用
├── src/
│   └── my_provider_plugin/
│       ├── __init__.py
│       ├── config.py        # Pydantic 配置模型
│       └── plugin.py        # 继承 ProviderPlugin 的主实现
└── tests/
    └── test_plugin_contract.py
```

## 2. 最小清单 `plugin.toml`

```toml
[plugin]
id = "my-provider"
name = "My Provider"
version = "1.0.0"
sdk_version = ">=1.0,<2.0"
entry_point = "my_provider_plugin.plugin:MyProviderPlugin"
python_package_dir = "src"
capabilities = ["chat", "streaming", "tools", "reasoning", "oauth", "quota", "checkin"]
dependencies = []   # 仅允许 PyPI 标准 PEP 508 包名，禁止 URL/git/本地路径
regions = ["default"]
icon = "icon.svg"   # 也可写 Lucide 名称；放置 icon.png 等文件后侧边栏会默认显示该图片
```

## 3. 声明式 UI 扩展与侧边栏 Builtin 页面

实现 `get_ui_schema() -> PluginUISchema` 即可**无需重编前端**获得原生界面：

- `auth_flows`：支持 `device_poll`、`loopback_callback`（含手动粘贴回调 URL）、`form`、`file_upload`。
- `import_formats`（`CredentialImportFormat`）：支持上传单个/多个凭据文件或直接粘贴 JSON 内容，也可声明 `supports_reauth=True` 用于单账号凭据替换重登；插件内可通过 `extract_import_json_documents(payload)` 统一解包（仍兼容旧版 `AuthFlowSpec`）。控制台在账号池、插件工作台、授权向导与账号详情抽屉提供统一导入入口。
- `settings_sections`：自动在「插件中心 → 配置」抽屉中生成表单。
- `account_actions`：自动在账号详情与批量工具栏生成按钮（如签到、探额、刷新）。
- `builtin_pages`（**侧边栏专属工作台**）：声明 `BuiltinPageSpec` 并实现 `get_builtin_page_data(page_id, accounts) -> BuiltinPagePayload`，即可在左侧侧边栏 **`插件工作区`** 注册插件专属菜单（`/admin/p/{plugin_id}/{page_id}`），同时保留统一的「上游账号池」门户（`/admin/accounts`）。侧边栏默认显示插件自己的图标。
- `get_account_detail_sections()`：支持 `kv_grid`、`progress_bars`、`badge_list`、`table`、`alert` 面板。

更完整的页面字段说明见模板仓库中的 `docs/builtin-pages.md`。

## 4. 数据隔离约定（无数据库入口点）

- 插件账号以**每个账号独立 JSON 文件**保存在各自插件目录：`data/plugins/<plugin_id>/accounts/<account_id>.json`（凭证经 AES-256-GCM 加密存储于 `secrets_encrypted`）。
- 签到写前日志（Fail-Closed WAL）保存在：`data/plugins/<plugin_id>/wal/<account_id>/<biz_date>.json`。
- `kanadroute-sdk` 不暴露任何数据库入口点，插件请统一通过 `ctx.accounts_dir`、`ctx.data_dir`、`ctx.get_accounts()`、`ctx.save_account_secrets()`、`ctx.wal_journal` 访问。

## 5. 验证、打包与热安装

```powershell
uv run pytest tests -v
uv run kanadroute plugin validate .
uv run kanadroute plugin pack . -o dist/my-provider-1.0.0.zip
```

登录控制台（Root 角色）→「插件中心」→「上传插件包」，拖入 `.zip` 即可免重启热加载。
