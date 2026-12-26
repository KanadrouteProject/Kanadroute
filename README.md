# Kanadroute

统一微内核、多用户、热插拔插件化 **2OAPI** AI 网关平台（Python 3.12 + `uv` + FastAPI + React 19 + Tailwind v4 + 严格 shadcn/ui）。

## 核心特性

- **微内核 + 真热插拔插件体系**：通过独立轻量 `kanadroute-sdk` 契约，支持 Root 在 WebUI **上传 `.zip` 插件包免重启热加载 / 热升级 / 一键回滚 / 热卸载**，内置 Zip-Slip 安全校验、可选 PyPI `uv` 依赖安装与隔离子进程导入预检。
- **三大统一协议入口（全插件自动兼容）**：
  - OpenAI Chat Completions (`/v1/chat/completions`, `/v1/models`)
  - OpenAI Responses API (`/v1/responses`)
  - Anthropic Messages API (`/v1/messages`, `/v1/messages/count_tokens`)
  - 单账号直连 (`/v1/a/{plugin_id}/{account_id}/*`)
- **插件可自带展示图标**：支持 png / svg / webp / jpg / gif / ico 等常见图片格式；插件工作区侧边栏默认显示该插件图标。
- **独立插件模板仓库**：[kanadroute-plugin-template](https://github.com/KanadrouteProject/kanadroute-plugin-template)。文档见 [docs/](docs/README.md)。
- **New-API 企业级多用户体系**：Root / Admin / User 三级 RBAC、多 `sk-kr-...` 令牌、微单位配额与兑换码、高密度消费日志、跨模型降级链、Webhook 告警（飞书/企微/Telegram/通用 HMAC）、远程 JSON 插件索引源、Prometheus `/metrics`。
- **多实例连接**：独立的 `kr-inst-...` 实例 API 密钥（哈希存储、仅创建时展示一次）用于实例间认证；顶栏右侧可切换远程实例，账号池与分组请求由本机后端代理，浏览器不跳转到对方地址。人类登录仍走会话 Cookie，便于后续叠加 SSO / Passkey。

## Submodules（SDK 与官方插件）

主仓库通过 Git submodule 挂载独立契约 SDK（`packages/kanadroute-sdk`）与官方插件仓库（`plugins/*`），源码与开源协议由对应仓库独立维护。

| 主仓库路径 | 独立仓库 | 开源协议 |
| --- | --- | --- |
| `packages/kanadroute-sdk` | [KanadrouteProject/kanadroute-sdk](https://github.com/KanadrouteProject/kanadroute-sdk) | AGPL-3.0 |
| `plugins/qodercn` | [KanadrouteProject/kanadroute-plugin-qoder](https://github.com/KanadrouteProject/kanadroute-plugin-qoder) | MIT |
| `plugins/codearts` | [KanadrouteProject/kanadroute-plugin-codearts](https://github.com/KanadrouteProject/kanadroute-plugin-codearts) | MIT |
| `plugins/traecn` | [KanadrouteProject/kanadroute-plugin-trae](https://github.com/KanadrouteProject/kanadroute-plugin-trae) | MIT |
| `plugins/workbuddy` | [KanadrouteProject/kanadroute-plugin-workbuddy](https://github.com/KanadrouteProject/kanadroute-plugin-workbuddy) | MIT |
| `plugins/apiconnector` | [KanadrouteProject/kanadroute-plugin-apiconnector](https://github.com/KanadrouteProject/kanadroute-plugin-apiconnector) | AGPL-3.0 |

首次克隆请带上 `--recurse-submodules`（否则无法加载 `kanadroute-sdk` 与内置插件）：

```powershell
git clone --recurse-submodules https://github.com/KanadrouteProject/Kanadroute.git
```

若已经克隆主仓库，再执行：

```powershell
git submodule update --init --recursive
```

更新某个插件到其远程最新提交：

```powershell
git submodule update --remote plugins/qodercn
```

更多说明见 [plugins/README.md](plugins/README.md) 与 [docs/example-plugins.md](docs/example-plugins.md)。

## 快速启动

```powershell
# 0. 拉取插件 submodule
git submodule update --init --recursive

# 1. 安装后端依赖
uv sync --all-groups

# 2. 构建前端
cd web
pnpm install
pnpm run build
cd ..

# 3. 启动服务
uv run kanadroute serve --port 8000
```

访问 `http://127.0.0.1:8000` 完成首次 Root 初始化即可开始使用。

## Docker Compose 部署（GHCR）

默认 [docker-compose.yml](docker-compose.yml) 直接指向 GHCR 多架构镜像 `ghcr.io/kanadrouteproject/kanadroute:latest`（无需映射 `.venv` 或 `pyproject.toml`，所有状态与插件隔离依赖 `.deps` 均持久化在 `./data`）：

```bash
docker compose pull
docker compose up -d
```

本地源码构建可叠加 [docker-compose.build.yml](docker-compose.build.yml)：

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

详细说明、目录结构、Nginx SSE 反代与生产加固建议见 [docs/deployment.md](docs/deployment.md)。

## 常用 CLI

```powershell
uv run kanadroute plugin new my-api          # 从独立模板仓库创建新插件
uv run kanadroute plugin validate <dir>      # 清单校验 + 隔离子进程导入预检
uv run kanadroute plugin pack <dir>          # 打包为可上传的 .zip 并输出 SHA-256
```

更多说明见 [docs/](docs/README.md)。


## 开源协议

- Kanadroute 主仓库（含 `kanadroute-sdk` 与前端控制台）及 `APIConnector` 插件使用 **GNU Affero General Public License v3.0 (AGPL-3.0)**，详见 [LICENSE](LICENSE)。
- 其余示例插件（`codearts`、`qodercn`、`traecn`、`workbuddy`）均使用 **MIT License**，详见各插件仓库根目录的 `LICENSE`。
