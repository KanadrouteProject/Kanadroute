# Kanadroute 插件开发模板（Starter Template）

本模板演示如何构建一个**免重启热加载、零前端编译、自带左侧侧边栏专属工作台**的 Kanadroute 插件。

## 文档导航

- **[AGENT.md](AGENT.md)** — AI Agent 与开发者协作规范、安全红线与工程约定
- **[docs/quickstart.md](docs/quickstart.md)** — 5 分钟从创建到热上传安装
- **[docs/builtin-pages.md](docs/builtin-pages.md)** — 微内核 `BuiltinPageSpec` 侧边栏专属页面快速开发完整参考

## 常用命令

1. 运行插件契约测试（包含 `builtin_pages` 动作引用与返回契约校验）：
   ```powershell
   uv run pytest plugin-template/tests -v
   ```
2. 验证插件清单与隔离子进程导入：
   ```powershell
   uv run kanadroute plugin validate plugin-template
   ```
3. 打包为可上传安装的 `.zip` 包：
   ```powershell
   uv run kanadroute plugin pack plugin-template -o dist/my-provider-1.0.0.zip
   ```
4. 登录 Kanadroute 控制台（Root 权限）→「插件中心」→「上传插件包 (.zip)」，即可免重启热加载并在左侧 **`插件工作区`** 看到 `My Provider 账号` 页面（同时保留统一「上游账号池」入口）。侧边栏会默认显示模板自带的 `icon.svg`。
5. 如需更换图标，把常见图片文件放到插件根目录并命名为 `icon.png` / `icon.svg` 等，或在 `plugin.toml` 将 `icon` 设为相对路径。
