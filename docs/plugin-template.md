# 插件模板仓库

官方插件启动模板已从主仓库移除，独立发布为：

[https://github.com/KanadrouteProject/kanadroute-plugin-template](https://github.com/KanadrouteProject/kanadroute-plugin-template)

模板仓库说明了插件构建规范框架提供的热插拔、声明式 UI、插件工作区、账号池、安全热装与契约测试等特性。

## 获取方式

直接克隆模板仓库：

```powershell
git clone https://github.com/KanadrouteProject/kanadroute-plugin-template.git my-provider
Set-Location my-provider
```

或使用主仓库 CLI（默认克隆上述仓库，并替换包名与标识符）：

```powershell
uv run kanadroute plugin new my-provider -o my-provider
```

如需使用本地模板目录或其他 git 地址：

```powershell
uv run kanadroute plugin new my-provider -o my-provider --template D:\path\to\kanadroute-plugin-template
```

也可设置环境变量 `KANADROUTE_PLUGIN_TEMPLATE`。

## 模板内文档

- `README.md`：模板用途与框架特性摘要
- `AGENT.md`：开发规范与协作约定
- `docs/framework.md`：框架特性完整说明
- `docs/quickstart.md`：上手指南
- `docs/builtin-pages.md`：侧边栏页面开发参考
