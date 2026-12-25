# 插件构建规范框架特性

Kanadroute 采用微内核 + 声明式插件架构。官方内置插件与第三方上传插件共享同一套 `kanadroute-sdk` 契约。插件启动模板见独立仓库 [kanadroute-plugin-template](https://github.com/KanadrouteProject/kanadroute-plugin-template)。

## 统一契约

- `plugin.toml` 声明插件 ID、版本、入口、能力、区域、依赖和图标。
- 插件类继承 `ProviderPlugin`，至少实现 `fetch_models`、`prepare_request`、`stream_chat`。
- 内置插件与上传插件使用同一套加载、配置、调度和卸载流程。

## 热插拔

Root 可在插件中心上传 `.zip`，完成免重启热加载、热升级、回滚、启用、停用、重载和卸载。插件中心会显示官方插件的远程仓库链接，并提供「简介」查看 `README.md`（Markdown 渲染）。已放入 `plugins/` 但依赖未齐的插件仍会列出，Root 可安装缺失依赖到该插件的 `.deps/`。安装过程包含：

- Zip-Slip、符号链接与压缩炸弹防护
- 仅允许 PyPI PEP 508 依赖
- 可选 `uv` 安装缺失依赖
- 隔离子进程导入预检
- 原子切换安装目录，并保留上一版本

## 协议兼容

插件只需输出归一化流式事件，即可同时服务：

- OpenAI Chat Completions
- OpenAI Responses API
- Anthropic Messages API
- 单账号直连 `/v1/a/{plugin_id}/{account_id}/*`

## 声明式 UI

`get_ui_schema()` 可声明认证向导、配置表单、账号动作、导入导出和详情面板。控制台按 Schema 渲染原生界面，插件无需编写前端。

## 插件工作区

`builtin_pages` 可在左侧侧边栏注册插件专属页面，展示统计卡片、自定义列、行动作和定时任务。侧边栏默认显示插件自己的图标。统一「上游账号池」入口仍然保留。

## 账号池与调度

微内核提供多账号、多区域、额度冷却、故障转移、单号亲和、免费模型豁免，以及启动和热加载后的实时模型同步。`fetch_models()` 必须动态拉取上游模型，无账号时返回空列表。

## 运行时能力

插件可通过 `KernelContext` 使用共享 HTTP 客户端、加密凭证存储、日志脱敏、Fail-Closed WAL、定时任务和 Webhook 告警。错误分类会驱动刷新、冷却、切号或直接返回客户端。

## 开发工具

```powershell
uv run kanadroute plugin new my-provider
uv run kanadroute plugin validate <dir>
uv run kanadroute plugin pack <dir> -o dist/my-provider-1.0.0.zip
```

`plugin new` 默认克隆官方模板仓库。契约测试可使用 `kanadroute_sdk.testing.verify_plugin_contract`。
