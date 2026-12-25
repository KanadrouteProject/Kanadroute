# 官方示例插件

四个示例插件随主仓库内置，同时作为独立仓库发布，便于单独克隆、打包和热上传。

| 插件 | 独立仓库 | 说明 |
| --- | --- | --- |
| `qoder` | [kanadroute-plugin-qoder](https://github.com/KanadrouteProject/kanadroute-plugin-qoder) | Qoder CN，COSY 签名、严格单次刷新、PAT、多桶额度 |
| `codearts` | [kanadroute-plugin-codearts](https://github.com/KanadrouteProject/kanadroute-plugin-codearts) | 华为云码道，HMAC 签名、PKCE + DPoP、自定义工具桥接 |
| `trae` | [kanadroute-plugin-trae](https://github.com/KanadrouteProject/kanadroute-plugin-trae) | TRAE CN，桌面密文导入、设备证明、单号亲和 |
| `workbuddy` | [kanadroute-plugin-workbuddy](https://github.com/KanadrouteProject/kanadroute-plugin-workbuddy) | CodeBuddy / WorkBuddy 双区域、两阶段 OAuth、模型冷却 |

## 用法

```powershell
git clone https://github.com/KanadrouteProject/kanadroute-plugin-qoder.git
Set-Location kanadroute-plugin-qoder
uv run kanadroute plugin validate .
uv run kanadroute plugin pack . -o dist/qoder-1.0.0.zip
```

以 `Root` 登录控制台 →「插件中心」→「上传插件包 (.zip)」。各仓库 `README.md` 写有对应能力、区域、认证方式与安装步骤。
