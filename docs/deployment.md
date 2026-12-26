# Docker Compose 与 GHCR 部署指南

Kanadroute 提供多架构（`linux/amd64`、`linux/arm64`）官方容器镜像，由 GitHub Actions 自动构建并发布至 GitHub Container Registry（GHCR）：

```text
ghcr.io/kanadrouteproject/kanadroute:latest
```

## 快速启动

```bash
# 1. 下载 docker-compose.yml（或在仓库根目录直接执行）
# 可选：复制 .env.example 为 .env 并按需修改端口 / 镜像源 / Root 初始凭证

# 2. 拉取最新镜像并启动
docker compose pull
docker compose up -d

# 3. 查看状态与日志
docker compose ps
docker compose logs -f kanadroute
```

服务就绪后访问 `http://<服务器IP>:8000` 完成首次 Root 初始化。

## 日常升级

```bash
docker compose pull
docker compose up -d
```

容器配置了 `stop_grace_period: 30s` 与 `init: true`，更新重启时会优雅等待进行中的 SSE 流式请求收尾（默认插件排空超时 15 秒）并清理子进程。

## 本地源码构建

如需基于本地代码构建镜像，可叠加 `docker-compose.build.yml`：

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

---

## 为什么不需要（也不应）映射 `.venv` 和 `pyproject.toml`

Kanadroute 采用 **“不可变核心运行时 + 持久化数据卷隔离插件依赖”** 架构：

1. **上传插件的依赖完全隔离在 `/app/data` 内**：WebUI 上传 `.zip` 插件时，内核调用 `uv pip install --target /app/data/plugins/<id>/versions/<ver>-<sha>/.deps` 安装插件在 `plugin.toml` 中声明的 PyPI 依赖，从不修改 `/app/.venv` 或 `/app/pyproject.toml`。
2. **内置/扩展插件的运行时依赖同样持久化在 `/app/data`**：在插件中心为内置或 `KANADROUTE_EXTRA_PLUGINS_DIR` 插件点击安装依赖时，内核会安装到 `/app/data/plugins/<id>/.deps`，升级镜像不会丢失，也不会写入只读挂载目录。
3. **挂载 `.venv` 或 `pyproject.toml` 会破坏升级与跨平台兼容性**：
   - 宿主机旧 `.venv` 会覆盖新镜像内升级后的核心库，拉取新 `latest` 后极易出现 `ImportError` 或版本不匹配。
   - Windows/macOS 的 `.venv` 无法在 Linux 容器中运行，即使同为 Linux，Python 小版本或 glibc 差异也会导致原生轮子崩溃。
   - `pyproject.toml` 属于核心镜像的构建期清单，插件只需在各自 `plugin.toml` 中声明 `dependencies = [...]`。

### `./data` 持久化目录结构

只需映射一个卷 `- ./data:/app/data`，即可完整保存所有运行状态：

```text
data/
├── kanadroute.db                    # SQLite 主库（用户、分组、令牌、路由、插件注册表、审计日志）
├── master.key                       # AES-256-GCM 主密钥（0600，请务必离线备份）
├── session.key                      # 会话签名密钥
├── wallpapers/                      # 自定义登录壁纸
├── .cache/uv/                       # uv 下载缓存（跨容器升级复用，加速插件依赖安装）
└── plugins/
    └── <plugin_id>/
        ├── .deps/                   # 内置/扩展插件运行时依赖（独立隔离）
        ├── versions/
        │   └── <ver>-<sha8>/        # WebUI 上传插件源码与各自 .deps/
        ├── accounts/
        │   └── <account_id>.json    # 插件独立账号 JSON（敏感字段 AES-256-GCM 加密）
        ├── wal/                     # Fail-Closed 签到等幂等 WAL 日志
        └── state/                   # 插件私有运行时状态目录
```

---

## 外部自定义插件目录（默认开启）

除了通过 WebUI 上传 `.zip` 插件包外，`docker-compose.yml` 默认已开启宿主机外部插件目录挂载与扫描，可直接通过目录管理未打包的插件源码：

```yaml
environment:
  KANADROUTE_EXTRA_PLUGINS_DIR: "${KANADROUTE_EXTRA_PLUGINS_DIR:-/app/custom-plugins}"
volumes:
  - ./data:/app/data
  - ./custom-plugins:/app/custom-plugins:ro
```

- 宿主机目录可保持只读（`:ro`）；
- 插件所需第三方依赖仍会自动安装并持久化到 `./data/plugins/<id>/.deps`；
- 放置或修改插件后重启容器，或在插件中心重新加载即可生效。

---

## GHCR 手动构建流程说明

工作流文件位于 [`.github/workflows/docker-publish.yml`](../.github/workflows/docker-publish.yml)：

- **触发方式**：仅支持手动触发（`workflow_dispatch`），推送代码、创建标签或 Pull Request 不会再自动构建镜像。
- **手动输入参数**：
  - `version`（必填）：待发布的语义化版本号（如 `v1.1.0`、`1.1.0` 或 `v1.2.0-rc.1`）；工作流会先校验格式，然后发布 `:<vX.Y.Z>`、`:<X.Y.Z>`、`:<X.Y>`（仅正式版）和 `:sha-<short>` 标签；
  - `push_latest`（默认 `true`）：是否同时更新 `:latest` 标签；
  - `update_submodules`（默认 `false`）：是否在构建前拉取五个官方插件 submodule 的最新远程提交（不会更新 `packages/kanadroute-sdk`）。
- **验证门禁**：`verify` 任务先校验版本号并运行 `pytest` 与前端 `pnpm run build`，全部通过后才会执行 `build-and-push`，避免损坏提交覆盖 `:latest`。
- **供应链安全**：启用 BuildKit GHA 缓存、SPDX SBOM、provenance 证明与 GitHub Artifact Attestations。

### 首次启用注意事项

1. **GHCR 包可见性**：首次推送后前往 GitHub 组织/仓库的 `Packages -> kanadroute -> Package settings`：
   - 公开镜像可改为 **Public**，服务器即可免登录 `docker compose pull`；
   - 私有镜像需在服务器先执行 `docker login ghcr.io`（使用带 `read:packages` 权限的 PAT）。
2. **私有 submodule 凭证**：若未来将任一官方插件仓库设为私有，请在主仓库 Secrets 中添加 `SUBMODULES_TOKEN`（具备对应仓库只读权限）。
3. **Actions 权限**：确保仓库 `Settings -> Actions -> General -> Workflow permissions` 允许读取仓库及写入 Packages（工作流已显式声明 `permissions`）。

---

## 生产加固与反向代理建议

### 1. 国内服务器加速插件依赖下载

`docker-compose.yml` 与容器镜像运行时默认已将 `UV_DEFAULT_INDEX` 设为中科大 USTC PyPI 镜像源（`https://mirrors.ustc.edu.cn/pypi/simple`）。如需切换为其他镜像源或海外官方源，可在 `.env` 中覆盖：

```env
# 切换回 PyPI 官方源示例
UV_DEFAULT_INDEX=https://pypi.org/simple
```

### 2. Nginx 反向代理（关键：关闭 SSE 缓冲）

LLM 流式输出依赖 SSE，Nginx 必须关闭缓冲并调高读取超时：

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;

    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 600s;
    proxy_send_timeout 600s;
    chunked_transfer_encoding on;
    client_max_body_size 50m;
}
```

Caddy 默认支持流式反代，只需配置 `reverse_proxy 127.0.0.1:8000`。

### 3. 自动更新与备份

- **更新通知/自动拉取**：建议使用 **Diun** 接收 GHCR 新镜像通知，或仅对需要自动更新的容器配置 **Watchtower** 标签。
- **定期备份 `./data`**：`master.key` 与 `plugins/*/accounts/*.json` 必须配对备份；丢失 `master.key` 将导致已加密的账号凭证无法解密。
- **高并发扩展**：默认 SQLite 适合中小规模部署；若并发写入显著增长，可配置 `KANADROUTE_DATABASE_URL` 切换至 PostgreSQL（插件账号仍保留为独立 JSON 文件）。
