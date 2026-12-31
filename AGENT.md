# Kanadroute 开发与协作指南（AGENT.md）

本文档面向参与 **Kanadroute** 开发的工程师与 AI Agent，涵盖仓库边界、前端设计/组件/动效规范、`kanadroute-sdk` 插件开发完整教程、内置插件参考模式与变更验收标准。

---

## 1. 项目概览与目录边界

### 1.1 技术栈
- **后端**：Python 3.12 + `uv`（workspace）+ FastAPI + SQLAlchemy 2.0 Async（SQLite WAL）+ `httpx[http2]` + Pydantic v2 + APScheduler `<4` + Prometheus
- **前端**：React 19 + TypeScript + Vite 5 + Tailwind CSS v4 + **严格 `shadcn/ui`**（`radix-nova`、`base: radix`、`iconLibrary: lucide`）+ `pnpm` + Recharts + Geist Variable
- **认证与安全**：Argon2id 密码哈希、HS256 JWT HttpOnly `SameSite=Strict` 会话 Cookie、CSRF `Origin` 校验、AES-256-GCM 凭证加密、线程安全日志脱敏、安全 `422` 错误处理（禁止回显提交的 `input`）

### 1.2 目录结构
```text
Kanadroute/
├── pyproject.toml                  # 根工程与 uv workspace（包含 packages/kanadroute-sdk）
├── packages/kanadroute-sdk/        # 插件契约 SDK Submodule（KanadrouteProject/kanadroute-sdk）
├── src/kanadroute/                 # 微内核、数据库、安全、网关、REST API 与 CLI
│   ├── api/                        # 控制台 REST API（auth/users/tokens/billing/plugins/accounts/models/logs/playground/system）
│   ├── db/                         # SQLAlchemy 模型、SQLite WAL 引擎与默认种子
│   ├── gateway/                    # 统一网关（OpenAI Chat / Responses / Anthropic Messages / 单号直连）
│   ├── kernel/                     # 插件管理器、热装校验器、并发/粘性/调度/计费/告警/Prometheus/Registry
│   ├── security/                   # keystore、password、session、redact、rbac
│   └── __main__.py                 # CLI 入口（serve / plugin new|validate|pack）
├── plugins/                        # 官方内置插件（codearts / qodercn / traecn / workbuddy / apiconnector）
├── web/                            # React 19 + Tailwind v4 + shadcn/ui 前端控制台
│   ├── components.json             # shadcn/ui 配置（radix-nova / lucide / Tailwind v4）
│   └── src/
│       ├── components/ui/          # 官方 CLI 安装的 shadcn 组件与 AnimatedNumber（同步 neutral OKLCH 基准）
│       ├── components/common/      # LoadingOverlay（四态数据加载覆盖层）
│       ├── components/layout/      # AppSidebar / MobileBottomNav / TopBar / TopLoadingBar / SidebarUserMenu / SmoothPageHeight / SmoothHeightBox / AuthStage / WallpaperBackdrop / WallpaperSettingsSheet / TaskProgressCard
│       ├── components/plugins/     # SchemaFormRenderer / PluginAuthWizard / PluginDetailSections
│       ├── hooks/                  # use-hash-tab.ts（URL #hash 分页状态同步）
│       ├── lib/                    # api.ts / nav.ts / format.ts / password.ts / page-loading.ts / utils.ts / view-transition.ts
│       ├── pages/                  # 登录、初始化、仪表盘与各业务/管理页面（路由级 lazy + Suspense）
│       └── index.css               # 官方 neutral OKLCH 双主题语义令牌、app-* 动效与滚动条槽位
├── tests/                          # 微内核与内置插件测试套件
│   └── fixtures/my-provider/       # 内核测试用演示插件夹具（非正式模板）
└── docs/                           # 文档中心（框架特性、开发指南、模板仓库、图标、示例插件）
```

官方插件启动模板已独立发布：[KanadrouteProject/kanadroute-plugin-template](https://github.com/KanadrouteProject/kanadroute-plugin-template)。

### 1.3 仓库边界与安全红线
1. **严格目录隔离**：所有开发与文件修改必须限定在 `Kanadroute/` 目录内，绝不修改外层任何参考仓库。
2. **禁止提交敏感与运行时数据**：`data/`、`*.db`、`*.key`、`.env` 以及真实账号 Token / AppSecret 严禁写入代码、测试或文档。
3. **统一网关入口**：
   - OpenAI Chat Completions：`/v1/chat/completions`、`/v1/models`
   - OpenAI Responses API：`/v1/responses`
   - Anthropic Messages API：`/v1/messages`、`/v1/messages/count_tokens`
   - 单账号固定路由：`/v1/a/{plugin_id}/{account_id}/*`
4. **关键工程约定**：
   - 配额记账使用微单位：`1 USD = 1_000_000 micro`。
   - **插件账号与 WAL 文件隔离存储（严禁入库）**：微内核数据库仅保存平台级数据（用户、分组、令牌、账单、日志、路由、插件清单等）；每个插件的账号以**独立 JSON 文件**存于 `data/plugins/<plugin_id>/accounts/<account_id>.json`（凭证经 AES-256-GCM 加密写入 `secrets_encrypted`），签到写前日志存于 `data/plugins/<plugin_id>/wal/<account_id>/<biz_date>.json`。`kanadroute-sdk` 不暴露任何数据库入口点，插件一律通过 `KernelContext`（`ctx.accounts_dir`、`ctx.data_dir`、`ctx.get_accounts()`、`ctx.wal_journal` 等）访问数据。
   - HTTPX 依赖保持 `httpx[http2]>=0.27.2`（`codearts`、`trae`、`workbuddy` 启用了 HTTP/2）。
   - `pytest` 配置使用 `asyncio_mode = "auto"` 与 `asyncio_default_fixture_loop_scope = "function"`。
   - **不再保留任何旧版仓库迁移逻辑**：不要重新引入 `migration/` 目录或 `migrate` 子命令。

### 1.4 微内核边界红线与停机协议
1. **插件任务默认锁定内核只读**：处理单个插件的功能、上游适配、交互动作、限流/并发策略或 Bug 修复时，默认**严禁修改** `src/kanadroute/`、`packages/kanadroute-sdk/`、`web/src/`。
2. **SDK 缺口停机审批协议**：若现有 SDK 1.1.0 原语（`ConcurrencyPolicy`、`ActionResult.follow_up` / `refresh_models` / `refresh_pool`、`AccountActionSpec.input_fields` / `hidden`、`UpstreamError.retry_action` / `skip_cooldown`、`validate_account_bundle`、`rank_accounts`、`replaces_ids`）与逃生舱（`get_custom_router()`、`ctx.data_dir`）确实无法满足需求，**必须立即停止编码并向用户汇报「能力缺口 + 跨插件通用原语抽象方案」**，经用户明确批准后，才允许单独提交内核/SDK 变更（禁止与插件业务改动混写）。
3. **版本纪律与零 `hasattr` 补丁**：禁止在内核中使用 `hasattr(plugin, ...)` 偷加私有钩子；`packages/kanadroute-sdk/` 是独立 Git Submodule（[KanadrouteProject/kanadroute-sdk](https://github.com/KanadrouteProject/kanadroute-sdk)），新增通用原语必须先在 SDK 子模块中提交推送并递增 `kanadroute-sdk` 次版本号（SemVer），再在主仓库更新子模块指针，并在依赖新原语的插件 `plugin.toml` 中显式声明 `sdk_version` / `min_kernel_version`（由内核 `check_plugin_compatibility` 强制校验）。
4. **测试物理归属**：具体插件行为单测一律放在对应插件仓库的 `tests/` 下；主仓 `tests/kernel/` 只验证通用内核机制与 SDK 契约，且每次变更必须通过 [tests/kernel/test_architecture_boundaries.py](tests/kernel/test_architecture_boundaries.py) 自动化边界门禁。

---

## 2. 常用开发与校验命令

> **Windows PowerShell 5.1 提示**：禁止使用 `&&` 或 `||` 串联命令，请使用 `;` 并显式检查 `$LASTEXITCODE`。

```powershell
# 0. 初始化官方 builtin 插件 submodule
git submodule update --init --recursive

# 1. 启动开发服务（在 Kanadroute/ 下执行）
uv run kanadroute serve --host 127.0.0.1 --port 8080

# 2. 运行全部后端测试（含微内核边界门禁）
uv run pytest tests -v

# 2.1 运行微内核边界门禁测试
uv run pytest tests/kernel/test_architecture_boundaries.py -v

# 2.2 运行官方插件 submodule 各自的单测
uv run pytest plugins/workbuddy/tests plugins/apiconnector/tests plugins/traecn/tests -v

# 3. 插件脚手架、预检与打包
uv run kanadroute plugin new my-provider
uv run kanadroute plugin validate <plugin-dir>
uv run kanadroute plugin pack <plugin-dir> -o dist/my-provider-1.0.0.zip

# 4. 前端安装、类型检查、审计与生产构建（在 Kanadroute/web/ 下执行）
pnpm install
pnpm run typecheck
pnpm run audit:ui
pnpm run build
```

---

## 3. 前端开发规范

### 3.1 `shadcn/ui` 组件与 CLI 原则
- 项目配置见 [web/components.json](web/components.json)：`style: "radix-nova"`、`base: "radix"`、`iconLibrary: "lucide"`、`tailwindVersion: "v4"`、`rsc: false`。
- 新增官方组件必须通过项目包管理器安装：`pnpm dlx shadcn@latest add <component>`，先查 `web/src/components/ui/` 是否已存在，勿重复覆盖定制过的组件（如 `sidebar.tsx`）。
- 优先复用现有组件而非手写 HTML/CSS：
  - 提示通知统一使用 `sonner`（`toast()`），禁止自造 Toast 栈。
  - 加载占位用 `Skeleton` 或 `Spinner`，空状态用 `Empty`，提示框用 `Alert`，分隔线用 `Separator`，标签用 `Badge`。
  - 所有对话/消息 UI（如 Playground）优先复用 `MessageScroller`、`Message`、`Bubble`、`Attachment`、`Marker`、`Trace`。

### 3.2 Tailwind 与语义色铁律
- **布局间距**：严禁使用 `space-x-*` / `space-y-*`，一律使用 `flex` + `gap-*`（纵向 `flex flex-col gap-*`）或 `grid gap-*`。
- **尺寸与截断**：等宽高元素使用 `size-*`（如 `size-8`）；单行省略使用 `truncate`；条件拼接类名使用 `cn()`。
- **严禁原生色与手写暗色覆盖**：业务 TSX 中禁止使用 `bg-blue-*`、`text-emerald-*`、`text-green-*`、`text-red-*`、`dark:bg-*` 等类，一律使用 [web/src/index.css](web/src/index.css) 定义的官方 `neutral` OKLCH 语义令牌：`background`、`foreground`、`card`、`muted`、`muted-foreground`、`primary`、`secondary`、`accent`、`destructive`、`success`、`warning`、`info`、`surface-selected`、`sidebar-active`、`loading-bar` 与认证舞台专用令牌 `stage` / `stage-foreground` / `stage-muted` / `stage-surface` / `stage-border`（动效/辅助类统一使用 `app-*` 前缀，禁止新增 `kr-*`）。
- **数字排版**：KPI、金额、Token 数、时间戳、延迟与计数统一添加 `tabular-nums`。
- **文案语言**：所有界面文案、按钮、状态徽标（如插件状态 `运行中` / `已停用` / `异常` / `未加载`）均使用清晰简明的中文。

### 3.3 表单、选择器、弹层与图标规范
- **表单结构**：必须使用 `FieldGroup` + `Field` + `FieldLabel` + `FieldDescription`；校验错误态在 `Field` 设 `data-invalid`、在控件设 `aria-invalid`。
- **复合输入框**：输入框内嵌按钮/图标（如密码显示切换）必须使用 `InputGroup` + `InputGroupInput` + `InputGroupAddon` + `InputGroupButton`，禁止把普通 `Input` / `Button` 直接放进 `InputGroup`。
- **选择器统一规范（严禁 `<Select>`）**：业务代码中**禁止**使用上下延伸的原生/Radix `<Select>` 下拉框，所有选择性选项（筛选器、表单枚举、插件/模型/区域选择）必须统一使用通用 `Combobox`（`@/components/ui/combobox`，基于 `Popover` + `Command` 封装）；内部列表已处理滚轮隔离以便在右侧 `Sheet` 中流畅滚动。
- **弹层统一规范（右侧 `Sheet` 优先，严禁 `<Dialog>`）**：所有展开式表单、命令面板（`⌘K`）、上传面板、授权向导与详情面板一律使用从右侧滑出的 `<Sheet>`（`flex flex-col` + 滚动内容区 + 固定底部 `<SheetFooter className="border-t pt-3">`）。右侧 `SheetContent` 支持 `size="md" | "lg" | "xl"`（默认 `lg` = `min(92vw, 44rem)` ≈ `704px`，`xl` ≈ `832px`，`md` ≈ `576px`），**严禁**使用 `data-[side=right]:sm:max-w-sm` 或 `sm:max-w-sm/md/lg` 把右侧抽屉压窄为 384px（仅左侧移动侧边栏保留 `data-[side=left]:sm:max-w-sm`）。业务代码**禁止**新增 `<Dialog>`；仅破坏性操作的二次确认允许保留 `<AlertDialog>`。
- **异步开关与变更操作防抖**：插件启用/停用 `<Switch>` 及重载/回滚等异步操作按钮必须维护单条维度的忙碌状态（`disabled` + `<Spinner />` + 中文状态文案如 `启用中` / `停用中`），禁止用户在请求未完成时重复触发。
- **分组必填**：`DropdownMenuItem` 必须在 `DropdownMenuGroup` 内，`CommandItem` 必须在 `CommandGroup` 内。
- **弹层无障碍**：`Sheet`、`AlertDialog`、`Drawer` 必须提供对应的 `*Title`（视觉隐藏时加 `className="sr-only"`）；`Avatar` 必须包含 `AvatarFallback`；不要在弹层组件上手动写 `z-index`。
- **按钮与图标**：`Button` 内图标必须加 `data-icon="inline-start"` 或 `data-icon="inline-end"` 且**不写** `size-4` / `w-4 h-4`；`Button` 加载态使用 `<Spinner data-icon="inline-start" />` + `disabled`。
- **认证与密码表单**：
  - 使用原生 `<form>` 提交，禁止拦截密码粘贴。
  - 用户名/邮箱加 `spellCheck={false}`（用户名额外加 `autoCapitalize="none"`、`autoCorrect="off"`）；补全 `autoComplete`（`username` / `email` / `current-password` / `new-password`）与 `enterKeyHint`（`next` / `done`）。
  - 密码输入框提供显示/隐藏切换按钮，注册与初始化场景附带实时强度 `Progress` 指示器。

### 3.4 控制台布局、常驻滚动槽位与平滑动效
- **导航集中化与双端壳层**：主导航与 `#hash` 子页面配置统一维护于 [web/src/lib/nav.ts](web/src/lib/nav.ts)（`NAV_GROUPS` / `MOBILE_NAV_CONFIG`），桌面端 `AppSidebar` 支持折叠态 `DropdownMenu` 与展开态 `Collapsible` 子菜单；移动端（`< md`）由 [MobileBottomNav.tsx](web/src/components/layout/MobileBottomNav.tsx) 提供扁平磨砂液态玻璃胶囊底栏与可下拉关闭抽屉。`/logs` 与 `/admin/system` 通过 `useHashTab` 同步 URL `#hash`。`TopBar`（[TopBar.tsx](web/src/components/layout/TopBar.tsx)）仅保留折叠按钮（桌面）、面包屑（含可选二级 `#hash` 标题）、`快速跳转 ⌘K` 与 `ThemeToggle`。
- **用户栏位置与展开方向**：登录后用户菜单常驻左侧 `SidebarFooter`（及移动抽屉底部，见 [SidebarUserMenu.tsx](web/src/components/layout/SidebarUserMenu.tsx)），展开态显示头像、用户名、角色 `Badge` 与余额，折叠态居中保留头像并支持悬浮提示；展开态下用户菜单**向上展开**（`side="top"`、`align="start"`），仅在桌面折叠为图标轨时向右展开（`side="right"`、`align="end"`）。
- **顶部进度条、加载覆盖层与任务通知**：`apiFetch` 自动驱动 [TopLoadingBar.tsx](web/src/components/layout/TopLoadingBar.tsx)（支持 `skipLoadingBar: true`）；数据列表与表格加载使用 [LoadingOverlay.tsx](web/src/components/common/LoadingOverlay.tsx) 四态模式，搭配 `SmoothPageHeight` / `SmoothHeightBox` 避免高度跳变；长任务进度（[TaskProgressCard.tsx](web/src/components/layout/TaskProgressCard.tsx)）统一通过 Sonner `toast.custom()` 展示并在完成后自动消退。
- **侧边栏分组列表与用户/分组配置**：管理员侧边栏独立展示「分组列表」`SidebarGroup`（支持 `+` 按钮直接新建分组并跳转 `/admin/groups/:groupId`），点击任意分组即可进入专属的模型分配页面，按白名单开关添加/移除热载入模型并实时刷新侧边栏计数徽标；`allowed_models: null` 表示放行全部模型，`[]` 表示白名单模式且暂不允许任何模型。`/admin/users` 专注「用户管理」与兑换码，支持对**新建及已有用户**进行详细配置（邮箱、角色、启停状态、所属分组、余额增减/直接设定与流水备注、重置密码、删除确认）。
- **API 令牌全生命周期与分组绑定**：`GET /api/tokens/options` 按角色返回可选分组（管理员可选全部分组与归属用户，普通用户仅可继承或选择自身所属分组以防越权）、热载入模型与可选用户；`PATCH /api/tokens/{id}` 基于 `model_fields_set` 支持显式清空额度/RPM/有效期/模型白名单及切回「跟随所属用户分组」，并支持 `POST /api/tokens/{id}/rotate` 密钥轮换与审计记录。
- **认证页舞台**：登录/注册（[Login.tsx](web/src/pages/Login.tsx)，共享 `/login` 与 `/register` 路由并带双层横扫切换与 `AuthKineticHeading`）与首次初始化（[SetupRoot.tsx](web/src/pages/SetupRoot.tsx)）统一复用无边框 [AuthStage.tsx](web/src/components/layout/AuthStage.tsx) + [WallpaperBackdrop.tsx](web/src/components/layout/WallpaperBackdrop.tsx)：
  - 桌面端（`>= 1024px`）采用左侧 `64%` 壁纸 + 右侧 `app-auth-veil` 融色过渡与顶部锚定无边框表单列；移动端使用纯色 `bg-background`。
  - 渐深高斯模糊必须通过**多层同源缓存 `<img>` 的内联 `filter: blur(...)` + `maskImage` / `WebkitMaskImage`** 实现（`28%..94%` 渐深，默认 `6px`，范围 `0–48px`），**严禁**依赖易被 Tailwind v4 / LightningCSS 剥离或出现 Chromium 合成失效的 `backdrop-filter + mask-image`。
  - 认证页通过 `data-auth-stage` 配合 `html:has([data-auth-stage]) { scrollbar-gutter: auto; }` 取消常驻滚动条槽位，进入控制台后自动恢复 `scrollbar-gutter: stable`。
  - 默认壁纸位于 `web/public/wallpapers/default-auth.jpg`；管理员可在系统设置「登录壁纸」分页（[WallpaperSettingsSheet.tsx](web/src/components/layout/WallpaperSettingsSheet.tsx)）中上传图片、添加外链、调整排序/轮换与模糊强度。多图自动轮换在主题过渡期间自动暂停，并提供键盘可达的暂停/继续按钮（不设 `aria-pressed`，遵循 WCAG 2.2.2）。
- **插件行为日志规范**：微内核通过 `PluginLog` 数据表与 `PluginLogStore`（[plugin_logs.py](src/kanadroute/kernel/plugin_logs.py)）自动记录并脱敏各插件的生命周期（加载/启用/停用/重载/上传/回滚/卸载）、配置更新（仅记录变更键名）、定时任务、账号动作、批量任务、授权导入、重登锁定与告警事件；管理接口为 `GET /api/plugins/logs` 与 `GET /api/plugins/{plugin_id}/logs`。前端在「日志中心 → 插件行为日志」按插件分组统计展示，并在「插件中心」每张插件卡片提供独立的右侧行为日志 `Sheet`。
- **常驻无挤压滚动条槽位**（定义于 [web/src/index.css](web/src/index.css)）：
  - `html` 设置 `bg-background`、`overflow-y: auto`、`scrollbar-gutter: stable`、`scrollbar-width: thin`、`scrollbar-color: var(--scrollbar-thumb) var(--scrollbar-track)`（轨道 `transparent`），实现**短页隐条、长页显条、跨页切换 0px 挤压**，并随 `color-scheme: light / dark` 与背景无缝融合。
  - **切勿**对 `scrollbar-color` 添加 CSS transition（规避 WebKit 闪烁 bug）。
  - `body` 设置 `overflow-x: clip`（避免过渡动画引起瞬时横向滚动条且不破坏 `sticky`）；通过 `body[data-scroll-locked]` 归零 `margin-right` / `padding-right` 以抵消 Radix 弹窗锁屏造成的二次偏移。
  - 保留 `@media (prefers-contrast: more)` 高对比度滚动条增强与 `@supports not (scrollbar-color: auto)` 旧版 WebKit 回退。
- **平滑过渡与减弱动效**：
  - 路由跳转与主题切换统一经 [web/src/lib/view-transition.ts](web/src/lib/view-transition.ts)（`useTransitionNavigate` / `runViewTransition`），内部使用 `react-dom` 的 `flushSync` 并在结束后将焦点路由至 `[data-page-focus]` 容器。
  - 仅动画合成层属性（`opacity`、`transform`、`clip-path`），并将入场/悬停位移/脉冲类放在 `@media (prefers-reduced-motion: no-preference)` 中，确保开启减弱动效时元素直接呈现最终可见态。
  - 侧边栏（[sidebar.tsx](web/src/components/ui/sidebar.tsx)）收起/展开统一使用 `duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none`，`SidebarInset` 保留 `min-w-0` 防止宽内容撑破布局；展开态文字与箭头在收起时做淡出左移过渡。
- **浏览器兼容策略**：Baseline Widely Available 特性直接使用；View Transitions、`scrollbar-width` / `scrollbar-color` 等 Newly Available 特性通过特性检测或 `@supports` 做轻量渐进增强，不引入重型 polyfill。

---

## 4. 插件开发完整教程（`kanadroute-sdk`）

Kanadroute 的**官方内置插件**与**远程上传 `.zip` 插件包**共享完全相同的 `kanadroute-sdk` 契约，支持 Root 管理员免重启热加载、热升级、版本回滚与热卸载，并通过声明式 `PluginUISchema` **零前端编译**生成原生 `shadcn/ui` 界面。

### 步骤 1：创建插件脚手架
官方模板仓库：[KanadrouteProject/kanadroute-plugin-template](https://github.com/KanadrouteProject/kanadroute-plugin-template)。框架特性见 [docs/plugin-framework.md](docs/plugin-framework.md)。

```powershell
git clone https://github.com/KanadrouteProject/kanadroute-plugin-template.git my-provider
# 或
uv run kanadroute plugin new my-provider -o my-provider
```
标准目录结构：
```text
my-provider/
├── plugin.toml                     # 必选：清单、能力声明、依赖与中文描述
├── pyproject.toml                  # 可选：本地开发调试配置
├── README.md
├── src/
│   └── my_provider_plugin/
│       ├── __init__.py             # 导出插件类
│       ├── config.py               # Pydantic 配置模型
│       └── plugin.py               # 继承 ProviderPlugin 的核心实现
└── tests/
    └── test_plugin_contract.py     # 基于 kanadroute_sdk.testing 的契约测试
```

### 步骤 2：编写 `plugin.toml` 清单
```toml
[plugin]
id = "my-provider"                  # 小写标识符，须匹配 ^[a-z][a-z0-9_-]{1,31}$
name = "My Provider"
version = "1.0.0"
sdk_version = ">=1.0,<2.0"
author = "Your Name"
description = "中文功能简介，清晰说明支持的上游平台、认证方式、签名与特色能力。"
entry_point = "my_provider_plugin.plugin:MyProviderPlugin"  # 格式：module.path:ClassName
python_package_dir = "src"
capabilities = ["chat", "streaming", "tools", "reasoning", "oauth", "quota", "checkin", "scheduled_jobs"]
dependencies = []                   # 仅允许 PyPI 标准 PEP 508 包名，禁止 URL/git/本地路径
regions = ["default"]
failover_default = true
single_account_affinity_default = false
pool_strategy_default = "weighted"  # weighted | round_robin | single_affinity
icon = "icon.svg"                    # Lucide 名称，或插件目录内相对图片路径（如 icon.png / assets/logo.webp）
```
> **规范要求**：`plugin.toml` 的 `description` 以及所有 `FieldHint` / `AuthFlowSpec` / `AccountActionSpec` / `DetailSection` / `ScheduledJobSpec` / 错误提示文案**必须使用中文**。

#### 插件图标
插件可自行提供展示图标，控制台会载入并默认用于左侧 **`插件工作区`** 侧边栏，同时显示在插件中心卡片与插件专属页页头。
- 在插件根目录放置常见图片文件即可，例如 `icon.png`、`icon.svg`、`icon.webp`、`icon.jpg`、`icon.jpeg`、`icon.gif`、`icon.ico`、`icon.bmp`、`icon.avif`。
- 也可在 `plugin.toml` 把 `icon` 写成相对路径，例如 `icon = "assets/logo.webp"`。
- 未提供图片时，仍可继续使用 Lucide 名称（如 `sparkles`、`cpu`）作为回退。
- 微内核通过 `GET /api/plugins/{plugin_id}/icon` 提供图标；侧边栏导航 `GET /api/plugins/navigation` 会返回 `icon_url`，前端默认渲染该插件自己的图标。
- 官方示例插件已从对应产品官网载入图标：`qoder`、`codearts`、`trae`、`workbuddy`。

可用 `PluginCapability` 枚举值：
`chat`、`streaming`、`tools`、`reasoning`、`vision`、`custom_tools`、`oauth`、`pat`、`import_export`、`quota`、`checkin`、`scheduled_jobs`、`custom_router`、`single_account_affinity`、`unique_device_id`。

### 步骤 3：定义强类型配置模型（`config.py`）
```python
from pydantic import BaseModel, Field


class MyProviderConfig(BaseModel):
    api_base: str = Field(default="https://api.example.com", description="上游 API 基础地址")
    auto_checkin: bool = Field(default=True, description="启用每日自动签到")
    checkin_cron: str = Field(default="0 9 * * *", description="签到 Cron 表达式（Asia/Shanghai）")
```
在插件类中覆盖 `get_config_model(self) -> type[BaseModel]` 返回该模型，运行时可通过 `self.ctx.get_config()` 获取当前热更新后的配置实例。

### 步骤 4：实现 `ProviderPlugin` 核心契约（`plugin.py`）

#### 4.1 必须实现的 3 个抽象方法
| 方法签名 | 职责 |
| --- | --- |
| `async def fetch_models(self, account: AccountContext \| None, *, region: str = "default", force: bool = False) -> list[ModelDescriptor]` | 动态从上游拉取可用模型列表及能力、上下文窗口、免费标记与别名。**严禁写死默认模型清单**：无可用账号（`account is None`）或上游返回空时必须返回 `[]`。 |
| `async def prepare_request(self, account: AccountContext, req: CanonicalChatRequest) -> PreparedRequest` | 将统一标准请求（已兼容 OpenAI Chat / Responses / Anthropic）转为上游 HTTP 请求 URL、头与请求体。 |
| `def stream_chat(self, account: AccountContext, prepared: PreparedRequest) -> AsyncIterator[StreamEvent]` | 使用 `self.ctx.http_client` 发起请求并逐步 yield 归一化 `StreamEvent`。 |

`StreamEventKind` 规范事件顺序：`DELTA`（文本/推理/工具增量）→ `FINISH`（`finish_reason`）→ `USAGE`（`UsageData`）→ `DONE`；若发生上游错误可 yield `ERROR` 或直接抛出 `UpstreamError`。

#### 4.2 生命周期、HTTP 配置与令牌刷新钩子
- `on_load(ctx: KernelContext)`：保存 `self.ctx`，初始化必要状态并注册日志脱敏秘密。
- `on_unload()`：释放插件内缓存或后台句柄。
- `on_config_updated(old_cfg, new_cfg)`：响应配置热更新（无需重启）。
- `get_http_profile() -> HttpClientProfile`：定制 `http2`（某些上游如 Qoder 需设为 `False`）、超时时间、默认头、重定向与空闲行超时。
- `get_refresh_policy() -> RefreshPolicy`：
  - `single_attempt=True`：遇到会轮换/吊销令牌族的上游（如 Qoder）时强制单次刷新锁。
  - `skew_seconds`：到期前提前刷新秒数；`auto_keepalive` / `keepalive_interval_seconds`：保活周期。
- `account_needs_refresh(account, skew_seconds) -> bool` 与 `refresh_account(account, *, force=False) -> RefreshOutcome`。

#### 4.3 精细错误分类（`classify_error` + `UpstreamErrorKind`）
覆盖 `classify_error(self, *, http_status, body, headers=None, model_id=None) -> UpstreamError`，微内核根据 `UpstreamErrorKind` 驱动账号池调度：

| 枚举值 | 典型场景 | 微内核行为 |
| --- | --- | --- |
| `AUTH` | 401 / Token 失效 | 触发协调刷新或标记 `reauth_required`（配合 CAS） |
| `SESSION_DEAD` | 上游明确会话死亡 | 跳过盲目刷新，直接标记需重登并告警 |
| `HARD_CREDIT` | 402 / 额度耗尽 | 账号进入额度冷却（免费模型白名单可豁免） |
| `SOFT_RATE` | 429 / 账号级限流 | 短时冷却并按策略切号 |
| `MODEL_RATE` | 单模型限流/冷却 | 仅冷却该 `model_id`，不影响其他模型 |
| `SESSION_LIMIT` | 上游并发会话上限 | 退避重试，**不**将健康账号误置为冷却 |
| `FINGERPRINT` | 客户端指纹/WAF 拦截 | 告警并按策略处理，避免扩散风控 |
| `BAD_PARAMS` / `CLIENT` | 请求参数错误 | 返回客户端 4xx，不冷却账号 |
| `NOT_FOUND` | 404 / 模型不存在 | 返回 404 或触发 Fallback Chain |
| `SERVER` | 5xx / 网络波动 | 尝试切换备选账号或 Fallback Chain |
| `CANCELLED` | 客户端断开/管理员取消 | 立即清理句柄并归还并发槽位 |

需要透传上游原始响应体时，可在 `UpstreamError` 上设置 `raw_passthrough=True`、`raw_body`、`raw_content_type`。

#### 4.4 `KernelContext` 常用能力
注入于 `on_load(ctx)`：
- `ctx.http_client`：按插件 `HttpClientProfile` 创建的共享 `httpx.AsyncClient`（**禁止**在请求热路径自建无连接池客户端）。
- `ctx.wal_journal`：Fail-Closed 写前日志（`get` / `list_recent` / `put` / `delete`），用于保障签到等有副作用操作的幂等性（at-most-once）。
- `ctx.get_accounts(region=..., enabled_only=...)` / `ctx.get_account(account_id)` / `ctx.update_account_state(account_id, patch)`。
- `ctx.save_account_secrets(account_id, secrets, *, increment_generation=False, clear_reauth=False)`：加密保存新凭证并递增 `cred_generation`。
- `ctx.mark_account_reauth(account_id, code, reason, *, expected_generation=None)`：**必须传入 `expected_generation=account.cred_generation`** 防止并发刷新竞态把刚重登成功的账号误标为失效。
- `ctx.register_secrets_for_redaction(values)`：将 Token / Key 动态加入全局日志脱敏器。
- `ctx.emit_alert(event_type, title, message, severity="warning", meta=None)`：推送至已配置的飞书/企微/Telegram/通用 HMAC Webhook。
- `ctx.notify_pool_changed()` / `ctx.set_account_credit_cooldown_clear(account_id)`。

### 步骤 5：声明式 UI、定时任务与扩展路由

1. **声明式 UI Schema（`get_ui_schema() -> PluginUISchema`）**：
   - `auth_flows`（`AuthFlowSpec`）：`kind` 支持 `device_poll`、`loopback_callback`（可开 `supports_manual_callback=True` 适配无头/Docker）、`form`、`file_upload`；可设 `supports_reauth=True` 支持单号重登恢复。
   - `settings_sections`（`SettingsSectionSpec` + `FieldHint`）：`input_type` 支持 `text`、`password`、`number`、`boolean`、`select`、`textarea`、`tags`、`time`、`cron`、`json`。
   - `account_actions`（`AccountActionSpec`）：在账号行或批量工具栏渲染按钮（如签到、探额、刷新），通过 `execute_action(action_id, account, params)` 处理；支持 `region_filter`（如仅 `cn` 显示）。
   - `import_formats`（`list[CredentialImportFormat]`）/ `supports_export`：对接 `import_account()` 与 `export_account()`；SDK 1.2.0 起推荐使用 `CredentialImportFormat`（自动兼容旧版 `AuthFlowSpec`），支持 `file_or_paste` / `file_only` / `paste_only` / `form`、多文件上传、粘贴 JSON、`example` 示例与 `supports_reauth` 单账号凭据替换重登。插件实现 `import_account()` 时可复用 `extract_import_json_documents(payload)` 统一解包多文件、`data`、`raw_text` 与旧版扁平载荷。控制台在「上游账号池」、各插件工作台页头、添加/重登向导（`导入凭据` 标签页）及账号详情抽屉（「导入替换凭据」）提供原生入口，后端 `POST /api/accounts/{plugin_id}/import/{format_id}` 同时支持 `multipart/form-data` 与 JSON。
   - `get_account_detail_sections(account) -> list[DetailSection]`：`kind` 支持 `kv_grid`、`progress_bars`、`badge_list`、`table`、`alert`。
   - `builtin_pages`（`list[BuiltinPageSpec]`）+ `get_builtin_page_data(page_id, accounts) -> BuiltinPagePayload`：插件可声明左侧侧边栏 **`插件工作区`** 专属菜单（路由 `/admin/p/{plugin_id}/{page_id}`，通过 `GET /api/plugins/navigation` 与 `GET /api/plugins/{plugin_id}/pages/{page_id}` 驱动通用渲染器 [PluginBuiltinPage.tsx](web/src/pages/admin/PluginBuiltinPage.tsx)），展示插件独有统计卡片、告警、自定义列（支持点路径 `extras.*` / `state.*`）、行内/批量按钮与定时任务，同时保留统一的「上游账号池」门户（`/admin/accounts`）。侧边栏菜单默认显示该插件自己的图标（图片优先，其次 `plugin.toml` 的 Lucide 名称）。完整开发教程与 AI Agent 约定见模板仓库中的 `AGENT.md` 与 `docs/builtin-pages.md`，主仓库文档见 [docs/README.md](docs/README.md)。
2. **定时任务**：
   - 在 `get_scheduled_jobs()` 返回 `list[ScheduledJobSpec]`（`trigger="cron"` 或 `"interval"`，默认 `timezone="Asia/Shanghai"`）。
   - 在 `run_scheduled_job(job_id)` 中分派具体逻辑（微内核通过 APScheduler 自动注册并在卸载/热重载时自动注销）。
3. **自定义路由（可选）**：实现 `get_custom_router() -> APIRouter | None`（仅限高级场景，需自行注意鉴权与脱敏）。

### 步骤 6：契约测试、预检、打包与发布

1. 在 `tests/test_plugin_contract.py` 中使用 `kanadroute_sdk.testing`：
   ```python
   from pathlib import Path
   from kanadroute_sdk import PluginManifest
   from kanadroute_sdk.testing import verify_plugin_contract
   from my_provider_plugin import MyProviderPlugin


   async def test_plugin_contract(tmp_path: Path) -> None:
       manifest = PluginManifest.from_toml_file(Path(__file__).resolve().parents[1] / "plugin.toml")
       plugin = MyProviderPlugin(manifest)
       await verify_plugin_contract(plugin, tmp_path)
   ```
   单元测试需要上下文时可使用 `DummyKernelContext` 与 `InMemoryWalJournal`。
2. 校验与打包：
   ```powershell
   uv run pytest tests -v
   uv run kanadroute plugin validate .
   uv run kanadroute plugin pack . -o dist/my-provider-1.0.0.zip
   ```
   `pack` 会输出包路径与 **SHA-256** 摘要。
3. 上线安装：
   - **WebUI 热上传**：以 `Root` 登录控制台 →「插件中心」→「上传插件包 (.zip)」。微内核将执行 Zip-Slip / 符号链接 / 炸弹防护、PEP 508 依赖校验、可选 `uv pip install --target` 与隔离子进程预检，通过后原子热加载（保留上一版本用于一键回滚）。
   - **远程 JSON 插件源**：在「插件中心 → 远程插件仓库」配置索引 URL，按 SHA-256 校验后一键安装/升级。

---

## 5. 内置官方插件参考矩阵与工程避坑清单

开发新插件遇到同类问题时，可直接对照现有 5 个官方插件实现。这些示例插件以 Git submodule 挂在主仓库 `plugins/` 下，同时作为独立仓库发布，便于单独克隆、打包与热上传。克隆后执行 `git submodule update --init --recursive`：

| 插件 | 主仓库目录 | 独立示例仓库 | 可参考的典型模式 |
| --- | --- | --- | --- |
| `qodercn` | [plugins/qodercn](plugins/qodercn) | [KanadrouteProject/kanadroute-plugin-qoder](https://github.com/KanadrouteProject/kanadroute-plugin-qoder) | `http2=False`、`Accept-Encoding: identity`、`RefreshPolicy(single_attempt=True)` 严格单次刷新防吊销、PAT 兑换、多桶额度与中文错误码映射 |
| `workbuddy` | [plugins/workbuddy](plugins/workbuddy) | [KanadrouteProject/kanadroute-plugin-workbuddy](https://github.com/KanadrouteProject/kanadroute-plugin-workbuddy) | CN/Global 双区域、`cred_generation` CAS、两阶段 OAuth、聊天头剥离 `X-Refresh-Token`、提示词防护与阻断词删除、官方提示词注入、6004 模型冷却解析、`region_filter` 专属动作 |
| `codearts` | [plugins/codearts](plugins/codearts) | [KanadrouteProject/kanadroute-plugin-codearts](https://github.com/KanadrouteProject/kanadroute-plugin-codearts) | `SDK-HMAC-SHA256` 签名、PKCE(`SHA-256`) + ES256 DPoP、无头手动粘贴回调 URL、自定义工具双向桥接、`SESSION_LIMIT` 退避、二阶段签到 |
| `traecn` | [plugins/traecn](plugins/traecn) | [KanadrouteProject/kanadroute-plugin-trae](https://github.com/KanadrouteProject/kanadroute-plugin-trae) | `User-Agent: node` 抗风控、桌面密文导入、ECDSA P-256 `DeviceProof`、默认 `single_account_affinity`、唯一 `device_id`、`wal_journal` Fail-Closed 幂等签到 |
| `apiconnector` | [plugins/apiconnector](plugins/apiconnector) | [KanadrouteProject/kanadroute-plugin-apiconnector](https://github.com/KanadrouteProject/kanadroute-plugin-apiconnector) | 标准 OpenAI Chat / OpenAI Responses / Anthropic Messages 转发，回传缓存读取/写入用量 |

主仓库地址：[KanadrouteProject/Kanadroute](https://github.com/KanadrouteProject/Kanadroute)。

### 5.1 示例插件用法
五个示例插件以 Git submodule 挂在主仓库 `plugins/` 下，也可从独立仓库获取后打包安装：

```powershell
# 1. 克隆独立示例插件仓库
git clone https://github.com/KanadrouteProject/kanadroute-plugin-qoder.git
Set-Location kanadroute-plugin-qoder

# 2. 在已安装 Kanadroute 的环境中校验并打包（需能导入 kanadroute-sdk）
uv run kanadroute plugin validate .
uv run kanadroute plugin pack . -o dist/qoder-1.0.0.zip
```

随后以 `Root` 登录控制台 →「插件中心」→「上传插件包 (.zip)」。热加载成功后：
- 左侧 **`插件工作区`** 会出现该插件菜单，并默认显示插件自带图标；
- 「上游账号池」仍可统一管理该插件账号；
- 官方内置插件目录是 Git submodule，分别指向对应独立仓库；也可把其他独立仓库目录放到主仓库 `plugins/` 下作为内置插件加载。
- 官方内置插件在 `plugin.toml` 的 `homepage` 中链接到各自独立远程仓库；插件中心提供「简介」按钮读取 `README.md` 并以 Markdown 渲染。
- 已放入 `plugins/` 但依赖尚未安装的插件仍会显示在插件中心，Root 可点击「安装依赖」把缺失包安装到该插件的 `.deps/`，无需改动主仓库 `pyproject.toml`。

各独立仓库的 `README.md` 写有对应插件的能力说明、区域、认证方式与安装步骤。

- **热载入零写死模型与定时同步**：微内核通过 `system:model_sync` 定时任务（`DEFAULT_SYSTEM_SETTINGS` 中的 `model_sync_enabled` / `model_sync_interval_minutes` / `model_sync_on_startup` / `model_sync_prune_stale`）在启动、插件热载入/启用/重载、账号增删改以及周期调度时自动调用 `sync_plugin_models()` 同步上游实时模型列表并按需清理已下线的自动同步路由；管理端可通过 `GET /api/admin/models/catalog` 与 `PUT /api/admin/models/sync-config` 查看和动态重排同步计划。
- **高频避坑清单**：
- **切勿在未做 `cred_generation` CAS 校验时标记 `reauth_required`**，否则并发刷新/重登会出现旧失败覆盖新凭证的竞态。
- **切勿在 `stream_chat` 之外泄露 `access_token` / `refresh_token`**；所有新增凭证字段应调用 `ctx.register_secrets_for_redaction(...)`。
- **切勿在有风控扩散风险的插件中默认开启跨账号故障转移**；请参照 `trae` 设置 `failover_default = false` 与 `single_account_affinity_default = true`。
- **免费模型豁免**：若上游区分免费模型，请实现 `is_free_model(model_id)` 与 `get_free_model_patterns()`，避免额度归零时误跳过仍可服务免费模型的账号。
- **热装插件依赖限制**：`plugin.toml` 的 `dependencies` 仅接受纯 PyPI PEP 508 规范，禁止 `git+`、`http(s)://` 或本地路径；若需纯零外依部署，建议尽量复用核心环境已安装依赖（如 `httpx`、`pydantic`、`cryptography`）。

---

## 6. 变更验收清单

提交代码或结束任务前，请逐项确认：
- [ ] 所有修改均位于 `Kanadroute/` 内，未误改外层旧仓库或提交 `data/` 敏感文件。
- [ ] 涉及后端或插件：`uv run pytest tests -v` 与 `uv run pytest tests/kernel/test_architecture_boundaries.py -v` 全部通过（确保 `src/kanadroute/`、`packages/kanadroute-sdk/`、`web/src/` 无具体插件 ID、私有 `action_id` 硬编码或 `hasattr` 补丁）；若改动插件，对应 `plugins/<id>/tests` 与 `uv run kanadroute plugin validate <dir>` 全部通过。
- [ ] 涉及前端：`pnpm run build`（`tsc -b && vite build`）返回 0，`shadcn/ui` 静态规则审计输出 `SHADCN_AUDIT_CLEAN`，且业务代码中 **0 处** `@/components/ui/select` 或 `@/components/ui/dialog` 导入。
- [ ] 插件清单、行为日志标签与面向用户的 UI 文案均为中文，无新增旧版迁移代码。
- [ ] 关键 UI 改动已在浏览器验证：明暗双主题对比度正常、长短页面与弹窗零挤压（`scrollbar-gutter: stable`）、侧边栏收起/展开平滑、零控制台错误、零未预期 `>= 400` 请求、无水平溢出。
