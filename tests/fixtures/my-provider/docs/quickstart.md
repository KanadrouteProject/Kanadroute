# 快速开始（Quickstart）

本指南带你从模板出发，在 5 分钟内完成一个支持热加载、动态模型拉取和**侧边栏专属管理页面**的 Kanadroute 插件。

## 1. 创建插件脚手架

```powershell
uv run kanadroute plugin new awesome-api -o awesome-api
Set-Location awesome-api
```

命令会自动复制本模板（包含 `AGENT.md` 与 `docs/`）并替换包名与标识符。

## 2. 修改清单 `plugin.toml`

设置 `id`、`name`、`version`、中文 `description`、`regions` 以及必要的 PyPI 依赖（仅允许 PEP 508 规范，禁止 git/URL/本地路径）。

## 3. 实现核心能力

1. 在 `src/*_plugin/config.py` 中定义 Pydantic v2 配置模型。
2. 在 `src/*_plugin/plugin.py` 中实现：
   - `fetch_models()`：动态拉取上游模型列表；**无账号时必须返回 `[]`**。
   - `prepare_request()` 与 `stream_chat()`：协议转换与 SSE 流输出。
   - `get_ui_schema()`：声明 `auth_flows`、`account_actions`、`settings_sections` 以及侧边栏 **`builtin_pages`**（参见 [builtin-pages.md](builtin-pages.md)）。
   - `get_builtin_page_data()`：返回统计卡片、告警、扩展面板和行级 `row_extras`。

## 4. 契约测试与打包

```powershell
uv run pytest tests -v
uv run kanadroute plugin validate .
uv run kanadroute plugin pack . -o dist/awesome-api-1.0.0.zip
```

## 5. 热上传安装

以 `Root` 角色登录 Kanadroute 控制台 → **「插件中心」** → **「上传插件包 (.zip)」**，上传后无需重启服务：
- 插件模型将在配置账号后自动热载入；
- 左侧侧边栏 **`插件工作区`** 将自动出现你的插件专属页面；
- 原有的「上游账号池」统一门户仍会保留并汇总该插件账号。
