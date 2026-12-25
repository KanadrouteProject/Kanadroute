# 官方内置插件

这些目录是 Kanadroute 主仓库中的 builtin 插件，同时各自对应独立远程仓库。控制台「插件中心」会显示远程仓库链接，并可通过「简介」查看插件 `README.md`。

| 插件 | 远程仓库 |
| --- | --- |
| `qoder` | https://github.com/KanadrouteProject/kanadroute-plugin-qoder |
| `codearts` | https://github.com/KanadrouteProject/kanadroute-plugin-codearts |
| `trae` | https://github.com/KanadrouteProject/kanadroute-plugin-trae |
| `workbuddy` | https://github.com/KanadrouteProject/kanadroute-plugin-workbuddy |

把新的插件目录放入本文件夹后，即使 `plugin.toml` 声明的依赖尚未安装，插件中心也会列出该插件，并提供「安装依赖」。依赖会安装到该插件目录下的 `.deps/`，无需改动主仓库 `pyproject.toml`。
