# 官方示例插件

五个示例插件以 Git submodule 形式挂在主仓库 `plugins/` 下，同时作为独立仓库发布，便于单独克隆、打包和热上传。

克隆主仓库时请带上 submodule：

```powershell
git clone --recurse-submodules https://github.com/KanadrouteProject/Kanadroute.git
# 若已经克隆，可再执行：
git submodule update --init --recursive
```

| 插件 | 独立仓库 | 说明 |
| --- | --- | --- |
| `qodercn` | [kanadroute-plugin-qoder](https://github.com/KanadrouteProject/kanadroute-plugin-qoder) | QoderCN，COSY 签名、严格单次刷新、PAT、多桶额度 |
| `codearts` | [kanadroute-plugin-codearts](https://github.com/KanadrouteProject/kanadroute-plugin-codearts) | 华为云码道，HMAC 签名、PKCE + DPoP、自定义工具桥接 |
| `traecn` | [kanadroute-plugin-trae](https://github.com/KanadrouteProject/kanadroute-plugin-trae) | TRAECN，桌面密文导入、设备证明、单号亲和 |
| `workbuddy` | [kanadroute-plugin-workbuddy](https://github.com/KanadrouteProject/kanadroute-plugin-workbuddy) | CodeBuddy / WorkBuddy 双区域、两阶段 OAuth、提示词防护与阻断词、模型冷却 |
| `apiconnector` | [kanadroute-plugin-apiconnector](https://github.com/KanadrouteProject/kanadroute-plugin-apiconnector) | APIConnector，标准 OpenAI Chat / Responses 与 Anthropic Messages 转发 |

## 用法

```powershell
git clone https://github.com/KanadrouteProject/kanadroute-plugin-qoder.git
Set-Location kanadroute-plugin-qoder
uv run kanadroute plugin validate .
uv run kanadroute plugin pack . -o dist/qoder-1.0.0.zip
```

以 `Root` 登录控制台 →「插件中心」→「上传插件包 (.zip)」。各仓库 `README.md` 写有对应能力、区域、认证方式与安装步骤。

主仓库 `plugins/` 中的官方插件会在插件中心显示对应远程仓库链接。点击「简介」可查看该插件 `README.md`，页面按 Markdown 渲染。

若把插件目录放入 `plugins/` 但尚未补齐 `plugin.toml` 中的依赖，插件中心仍会列出该插件，并提供「安装依赖」。依赖安装到插件目录的 `.deps/`，不需要改动主仓库 `pyproject.toml`。
