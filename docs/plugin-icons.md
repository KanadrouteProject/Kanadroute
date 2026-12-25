# 插件图标

插件可以自行提供展示图标。控制台会载入这些图片，并默认用于左侧 **插件工作区** 侧边栏，同时显示在插件中心卡片和插件专属页页头。

## 提供方式

1. 在插件根目录放置常见图片，例如 `icon.png`、`icon.svg`、`icon.webp`、`icon.jpg`、`icon.jpeg`、`icon.gif`、`icon.ico`、`icon.bmp`、`icon.avif`。
2. 或在 `plugin.toml` 把 `icon` 写成相对路径，例如 `icon = "assets/logo.webp"`。
3. 未提供图片时，可继续使用 Lucide 名称（如 `sparkles`、`cpu`）作为回退。

## 接口

- 图标文件：`GET /api/plugins/{plugin_id}/icon`
- 侧边栏导航：`GET /api/plugins/navigation` 返回 `icon_url`

官方示例插件已从对应产品官网载入图标。
