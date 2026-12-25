# 微内核 Builtin 页面快速开发指南

Kanadroute 微内核提供声明式 **Builtin Page Kit**，让插件开发者**无需编写任何 React / TypeScript 或重编前端**，仅用 Python 即可在左侧侧边栏注册专属的插件管理工作台（路由为 `/admin/p/{plugin_id}/{page_id}`）。

同时，微内核仍保留统一的 **「上游账号池」**（`/admin/accounts`）门户，方便运维跨插件全局检视与调度。

---

## 1. 架构与数据流

```text
插件 get_ui_schema().builtin_pages ──► GET /api/plugins/navigation ──► 左侧侧边栏「插件工作区」
                                                                           │
点击侧边栏菜单 (/admin/p/{plugin_id}/{page_id})                             ▼
                                     GET /api/plugins/{plugin_id}/pages/{page_id}
                                           │
                                           ├─► 插件 get_builtin_page_data(page_id, accounts)
                                           ├─► 合并 AccountDTO + row_extras[account.id]
                                           └─► 前端 PluginBuiltinPage.tsx 原生 shadcn/ui 渲染
```

插件热加载 / 启用 / 停用 / 卸载 / 账号增删改时，侧边栏导航和账号计数徽标会自动同步更新。

> **存储隔离说明**：每个账号独立保存为 `data/plugins/<plugin_id>/accounts/<account_id>.json`（密钥加密写入 `secrets_encrypted`），不会存入微内核 SQLite 数据库；`kanadroute-sdk` 也不暴露任何数据库入口点。

---

## 2. `BuiltinPageSpec` 字段参考

| 字段 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `id` | `str` | `"accounts"` | 页面唯一 ID（决定路由 `/admin/p/{plugin_id}/{id}`） |
| `label` | `str` | 必填 | 侧边栏菜单文案（中文） |
| `title` | `str` | `""` | 页面顶部 H1 标题（留空则复用 `label`） |
| `description` | `str` | `""` | 页面副标题说明 |
| `icon` | `str` | `"layers"` | 页面级 Lucide 回退图标（见下方白名单）。侧边栏默认优先显示插件自己的图片图标 |
| `kind` | `"accounts" \| "dashboard"` | `"accounts"` | `accounts` 渲染完整账号清单；`dashboard` 仅渲染统计卡片与自定义面板 |
| `show_in_sidebar` | `bool` | `true` | 是否在左侧侧边栏「插件工作区」显示 |
| `sidebar_order` | `int` | `100` | 侧边栏排序权重（越小越靠前） |
| `show_health_card` | `bool` | `true` | 是否展示健康度进度条卡片（`kind="accounts"`） |
| `show_region_filter` | `bool` | `false` | 多区域插件设为 `true` 时自动显示区域切换条 |
| `show_jobs_card` | `bool` | `true` | 是否在页面底部展示该插件的定时任务表 |
| `columns` | `list[BuiltinColumnSpec]` | `[]` | 账号表格的插件专属列（基础列「账号 / 状态 / 操作」由微内核自动渲染） |
| `inline_actions` | `list[str]` | `[]` | 直接显示在每一行操作区的按钮 ID（必须存在于 `account_actions`） |
| `toolbar_actions` | `list[str]` | `[]` | 显示在表格右上角的批量任务按钮 ID（必须存在于 `account_actions`） |
| `banner` | `str` | `""` | 页面顶部固定提示条（适合声明风控策略、刷新锁规则等） |

### 插件图标与页面回退图标
- **插件图标（推荐）**：在插件根目录放置 `icon.png` / `icon.svg` / `icon.webp` 等常见图片，或在 `plugin.toml` 把 `icon` 写成相对路径。插件工作区侧边栏会默认显示该图标。
- **页面回退图标**：`BuiltinPageSpec.icon` 仍可填写 Lucide 白名单名称，仅在插件未提供图片、且清单也未给出可用 Lucide 名称时作为回退。
- 支持的 Lucide `icon` 白名单：`activity`、`bot`、`cat`、`code`、`coins`、`cpu`、`globe`、`key`、`layers`、`plug`、`shield`、`sparkles`、`terminal`、`users`、`zap`（未知值自动回退 `layers`）。

---

## 3. 自定义表格列 `BuiltinColumnSpec`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `key` | `str` | 点路径取值，支持基础字段（`region`、`kind`、`email`、`device_id`、`external_uid`、`credits_remaining`、`last_checkin`）、持久化状态（`state.*`）与动态计算字段（`extras.*`） |
| `label` | `str` | 表头中文名称 |
| `format` | `"text" \| "mono" \| "badge" \| "number" \| "datetime" \| "boolean"` | 单元格渲染样式 |
| `align` | `"left" \| "right"` | 对齐方式（数值/金额列建议 `"right"`） |
| `empty_text` | `str` | 空值占位文本，默认 `"—"` |

---

## 4. 动态数据 `get_builtin_page_data()` 与 `BuiltinPagePayload`

```python
from kanadroute_sdk import (
    AccountContext,
    BuiltinPagePayload,
    BuiltinStatSpec,
    DetailSection,
)

async def get_builtin_page_data(
    self,
    page_id: str,
    accounts: list[AccountContext],
) -> BuiltinPagePayload:
    row_extras = {}
    for acc in accounts:
        credits = float(acc.state.get("credits_remaining") or 0)
        row_extras[acc.id] = {
            "tier": "VIP" if credits >= 1000 else "标准",
            "note": acc.state.get("custom_note") or "",
        }

    return BuiltinPagePayload(
        stats=[
            BuiltinStatSpec(
                id="total",
                label="账号总数",
                value=str(len(accounts)),
                description="当前已绑定的账号数量",
            ),
        ],
        alerts=[
            # 若无异常可留空列表
            # {"title": "注意", "message": "存在需要人工确认的账号", "variant": "destructive"}
        ],
        sections=[
            DetailSection(
                id="summary_table",
                title="插件自定义数据表",
                kind="table",
                data={
                    "columns": ["指标", "数值"],
                    "rows": [
                        ["启用账号", sum(1 for a in accounts if a.enabled)],
                        ["需重登", sum(1 for a in accounts if a.reauth_required)],
                    ],
                },
            ),
        ],
        row_extras=row_extras,
    )
```

`DetailSection.kind` 支持的全部渲染形态：
- `kv_grid`：`{"标签": "值", ...}` 键值信息网格
- `progress_bars`：`[{"key", "label", "total", "remaining", "active"}, ...]` 额度进度条
- `badge_list`：`["tag1", "tag2", ...]` 标签集合
- `table`：`{"columns": [...], "rows": [[...], ...]}` 或对象数组 `[{"列A": 1, "列B": 2}]`
- `alert`：`{"title": "...", "message": "...", "variant": "default" | "destructive"}`

---

## 5. `dashboard` 纯看板页面示例

同一个插件可以同时声明多个 `BuiltinPageSpec`（例如一个账号管理页 + 一个风控/权益看板页）：

```python
BuiltinPageSpec(
    id="overview",
    label="My Provider 看板",
    kind="dashboard",
    icon="activity",
    sidebar_order=55,
    show_health_card=False,
    show_jobs_card=True,
)
```

在 `get_builtin_page_data(page_id, accounts)` 中按 `if page_id == "overview":` 返回对应指标与 `sections` 即可。

---

## 6. 内置组件自动提供能力

使用 `PluginBuiltinPage.tsx` 渲染后，插件专属页面免费获得以下能力（无需重复开发）：
- 顶部「统一账号池」快捷返回按钮
- 「插件配置」右侧宽抽屉（`SchemaFormRenderer`，保存后立即热更新并重排定时任务）
- 「行为日志」右侧宽抽屉（脱敏展示该插件最近 100 条运行事件）
- 作用域限定为本插件的「添加账号」向导（`PluginAuthWizard`）
- 行内动作按钮单条 `Spinner` Loading 防抖 + `confirm_message` 二次确认（`AlertDialog`）
- 批量操作进度悬浮卡片（`TaskProgressCard`）
- 账号详情右侧抽屉（含释放并发、手动禁用/恢复、导出凭证与 `get_account_detail_sections()`）
- 删除账号 `AlertDialog` 二次确认
