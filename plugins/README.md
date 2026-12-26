# 插件 Submodule

这些目录是 Kanadroute 主仓库通过 Git submodule 挂载的独立插件仓库。主仓库通过 `.gitmodules` 记录路径和远程地址，插件源码与开源协议均由对应独立仓库维护。

| 主仓库路径 | 独立仓库 | 开源协议 |
| --- | --- | --- |
| `plugins/qodercn` | https://github.com/KanadrouteProject/kanadroute-plugin-qoder | MIT |
| `plugins/codearts` | https://github.com/KanadrouteProject/kanadroute-plugin-codearts | MIT |
| `plugins/traecn` | https://github.com/KanadrouteProject/kanadroute-plugin-trae | MIT |
| `plugins/workbuddy` | https://github.com/KanadrouteProject/kanadroute-plugin-workbuddy | MIT |
| `plugins/apiconnector` | https://github.com/KanadrouteProject/kanadroute-plugin-apiconnector | AGPL-3.0 |

## 拉取与更新

```powershell
# 首次克隆主仓库
git clone --recurse-submodules https://github.com/KanadrouteProject/Kanadroute.git

# 已经克隆后补齐 submodule
git submodule update --init --recursive

# 将某个插件更新到独立仓库最新提交
git submodule update --remote plugins/workbuddy
```

控制台「插件中心」会显示远程仓库链接，并可通过「简介」查看插件 `README.md`。

把新的插件目录放入本文件夹后，即使 `plugin.toml` 声明的依赖尚未安装，插件中心也会列出该插件，并提供「安装依赖」。依赖会安装到该插件目录下的 `.deps/`，无需改动主仓库 `pyproject.toml`。
