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
- **内置五大官方插件（Git submodule 链接独立示例仓库）**：
  - `codearts`（华为云码道 `SDK-HMAC-SHA256`、PKCE `SHA-256` + ES256 DPoP、自定义工具桥接、会话上限退避、二阶段签到）
  - `qodercn`（QoderCN `COSY` 加密签名、严格单次刷新锁防令牌族吊销、多桶配额、每日 10:00 签到一次）
  - `traecn`（TRAECN `User-Agent: node` 抗风控、桌面 `tc` 密文导入、ECDSA P-256 `DeviceProof`、Fail-Closed WAL 幂等签到）
  - `apiconnector`（标准 OpenAI Chat / OpenAI Responses / Anthropic Messages 转发，回传缓存读写用量）
  - `workbuddy`（CN/Global 双区域、两阶段 OAuth、防 10085 计费头、Prompt Guard、6004 模型冷却、猫咪旅行）
- **New-API 企业级多用户体系**：Root / Admin / User 三级 RBAC、多 `sk-kr-...` 令牌、微单位配额与兑换码、高密度消费日志、跨模型降级链、Webhook 告警（飞书/企微/Telegram/通用 HMAC）、远程 JSON 插件索引源、Prometheus `/metrics`。
- **多实例连接**：独立的 `kr-inst-...` 实例 API 密钥（哈希存储、仅创建时展示一次）用于实例间认证；顶栏右侧可切换远程实例，账号池与分组请求由本机后端代理，浏览器不跳转到对方地址。人类登录仍走会话 Cookie，便于后续叠加 SSO / Passkey。

## 官方插件 Submodule

主仓库 `plugins/` 下的五个官方 builtin 插件以 Git submodule 挂载，源码分别保存在独立仓库。主仓库只记录对应提交指针，不改动根目录 `pyproject.toml`。

| 主仓库路径 | 独立仓库 |
| --- | --- |
| `plugins/qodercn` | [KanadrouteProject/kanadroute-plugin-qoder](https://github.com/KanadrouteProject/kanadroute-plugin-qoder) |
| `plugins/codearts` | [KanadrouteProject/kanadroute-plugin-codearts](https://github.com/KanadrouteProject/kanadroute-plugin-codearts) |
| `plugins/traecn` | [KanadrouteProject/kanadroute-plugin-trae](https://github.com/KanadrouteProject/kanadroute-plugin-trae) |
| `plugins/workbuddy` | [KanadrouteProject/kanadroute-plugin-workbuddy](https://github.com/KanadrouteProject/kanadroute-plugin-workbuddy) |
| `plugins/apiconnector` | [KanadrouteProject/kanadroute-plugin-apiconnector](https://github.com/KanadrouteProject/kanadroute-plugin-apiconnector) |

首次克隆请带上 submodule：

```powershell
git clone --recurse-submodules https://github.com/KanadrouteProject/Kanadroute.git
```

若已经克隆主仓库，再执行：

```powershell
git submodule update --init --recursive
```

更新某个官方插件到其远程最新提交：

```powershell
git submodule update --remote plugins/qodercn
```

更多说明见 [plugins/README.md](plugins/README.md) 与 [docs/example-plugins.md](docs/example-plugins.md)。

## 快速启动

```powershell
# 0. 拉取官方 builtin 插件 submodule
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

更多说明见 [docs/README.md](docs/README.md)。

