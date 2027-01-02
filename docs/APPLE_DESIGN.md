# Butler × Apple HIG 设计说明（TUI + 单屏 GUI）

依据：Apple Human Interface Guidelines（`apple-design-skill` 参考文档：Design Principles、Color、Typography、
Materials、Dark Mode、Layout、macOS / iOS 设计指南）。本文只记录**本项目实际采用的取舍**，
不重复 HIG 原文；数值均取自 HIG《Color》系统色表与《Typography》文字样式表。

## 1. 设计原则落地

| HIG 原则 | Butler 的做法 |
| --- | --- |
| **Clarity（清晰）** | TUI 欢迎块用 Large Title 层级（粗体主标题 + 次级说明 + 分组入口）；GUI 每张卡片只回答一个问题（标题 + 一行副标题说明当前状态）。 |
| **Deference（退让）** | 界面底色用中性分层材质，只有可操作项（按钮、当前分段、输入焦点环）使用 systemBlue；语义色只表达状态，不做装饰。 |
| **Depth（层次）** | GUI 用「base → 抬升卡片 → 卡片内嵌块」三级材质 + 1px 分隔线 + 轻阴影；TUI 用纯黑/面板/抬升三档 + 1px 分隔线（`$foreground 16%`）近似。 |
| **Familiarity（熟悉）** | 系统色、SF 字体栈、胶囊分段控件、iOS 风格圆角卡片、键位沿用 Butler 既有约定（不新造语法）。 |
| **Flexibility（适配）** | GUI：桌面 12 栏 bento → 平板两列 → 手机单列；深浅色跟随系统（`prefers-color-scheme`），不设应用内开关。 |
| **Accessibility（无障碍）** | 正文对比度按 ≥ 4.5:1 选取（浅色下警告/错误改用高对比档 `#c55300` / `#e9152d` / `#248a3d`）；焦点状态用 2px systemBlue 可见环；手机触控目标 ≥ 44pt；尊重 `prefers-reduced-motion`。 |

## 2. 颜色 Token（HIG《Color》系统色）

| 语义 | 深色（TUI 默认 / GUI dark） | 浅色（TUI light / GUI light） |
| --- | --- | --- |
| base / systemBackground | `#000000` | `#f2f2f7`（grouped）/ `#ffffff`（卡片） |
| secondarySystemBackground（面板） | `#1c1c1e` | `#ffffff` / `#f2f2f7` |
| tertiarySystemBackground（抬升） | `#2c2c2e` | `#e5e5ea` |
| systemBlue（主操作 / 焦点） | `#0091ff`（0,145,255） | `#0088ff`（0,136,255） |
| systemIndigo（次要数据） | `#6d7cff` | `#6155f5` |
| systemCyan / Teal（辅助强调） | `#3cd3fe` | `#00c3d0` |
| systemGreen（成功） | `#30d158` | `#34c759`（文字档 `#248a3d`） |
| systemYellow / Orange（警告） | `#ffd600` | `#c55300`（可读橙） |
| systemRed（错误） | `#ff4245` | `#ff383c`（文字档 `#e9152d`） |
| label / secondaryLabel / tertiaryLabel | `#ffffff` / `#8e8e93` / `#636366` | `#1c1c1e` / `#6e6e73` / `#8e8e93` |
| separator | `#38383a` | `#c6c6c8` |

- TUI：`butler/tui/design.py` 的 `CLAUDE_DARK / CLAUDE_LIGHT` 与 `build_theme()`（保留 `THEME_NAME = "butler-claude"` 兼容旧测试与调用方）。
- GUI：`web/apps/butler-ui/src/styles.css` 顶部的 `:root` 与 `@media (prefers-color-scheme: dark)` 两套变量。

## 3. 字体与层级

- 字体栈：`-apple-system, BlinkMacSystemFont, "SF Pro Text", "SF Pro Display", "PingFang SC", …`；
  等宽 `ui-monospace, "SF Mono", Menlo, …`（HIG《Typography》：macOS 用 SF Pro，动态字号由终端/浏览器自行处理）。
- 层级：页面大标题（20–21px / 700 / 负字距）→ 卡片小标题（13px / 600 / muted，相当于 Headline 降级）→
  正文（14–15px）→ 副标题与脚注（12–13px / muted，对应 Subheadline / Caption）。
- TUI 只有一个字号：用**字重 + 灰度 + 留白**模拟层级（Large Title 粗白、说明 muted、键位 systemBlue）。

## 4. 材质

- **Liquid Glass 只用在导航/浮层**（HIG《Materials》）：GUI 顶栏用 `backdrop-filter: saturate(180%) blur(20px)`
  + 半透明玻璃底色 `--glass`（浅色 72% 白 / 深色 72% `#1c1c1e`）+ 1px 分隔线；内容卡片不透明。
- 卡片用「Standard materials」语义：比背景亮一层（浅色白 / 深色 `#1c1c1e`），靠 1px 分隔线与轻阴影分层。
- 终端没有模糊，用两档面板底色 + 分隔线近似，浮层（快捷键面板）用 `$panel` 卡片 + 圆角边框。

## 5. TUI 设计规格（`butler/tui/`）

- **Purpose**：在终端里一眼看清「我在哪、现在能不能直接干活」。
- **Platform**：macOS / Linux 终端（等宽字符网格，宽 ≥ 100 列体验最佳）。
- **Navigation shell**：顶栏 `BrandBar`（● Butler v2.0 · provider · cwd · 时钟）+ 底部 `StatusLine`（状态 · ⌘ 命令数 · 耗时 · sparkline · mem 分段条 · 当前视图）；视图切换仍用 `/view`（13 个视图）。
- **Primary content**：`welcome_block` 开场（Large Title + 常用操作分组 + cwd）。
- **Supporting patterns**：消息前缀 `>` / `●` / `└`；`?` 快捷键浮层；设置页页签（主题 / API / 语音 / 存储）；朗读页语速进度条（0.500–2.000，三位小数，步进 0.005）。
- **States**：就绪 / 运行中（状态点变 systemBlue）；焦点环 = 输入框 1px systemBlue 描边；`theme_markup()` 把散落颜色统一收敛到语义色。
- **Accessibility**：不使用 emoji（双宽会错位列）；色彩不单独承担语义（状态有文字）；对比度按深色 ≥ 4.5:1。
- **Implementation note**：`design.py` 调色板与主题、`main.py` 主样式表（Button / Input / Tabs / DataTable / Tree 全部改用分层材质 + systemBlue 焦点环）。

## 6. GUI 单屏总览设计规格（`web/apps/butler-ui/`）

- **Purpose**：一个屏幕同时看到 Butler 的全部 7 个面（今日 / 对话 / 音乐 / 活动 / 记忆 / 账单 / 软件），不用切屏。
- **Platform**：桌面浏览器（≥ 1180px 三档 bento）、平板（720–1179px 两列）、手机（< 720px 单列，顶部横滑芯片）。
- **Navigation shell**：毛玻璃顶栏 = 品牌（Butler + 副标题）+ 分段芯片（7 个分区，点击平滑滚动 + 系统蓝焦点环闪烁 1.2s）+ 搜索 / 铃铛 / 头像 / 刷新；滚动时 IntersectionObserver 同步芯片高亮与 URL hash（`#chat` 等可深链）。壳层其余界面见 6.2。
- **Primary content**：`screens/unified.ts` 的 12 栏 bento 网格：
  - 今日（7 栏，滚动上限 520px）+ 对话（5 栏，卡片内固定高度 540px，输入框贴底）
  - 音乐（5 栏，卡片内嵌真实 `/ui/music/` iframe，高 300px；手机整页缩放到卡片宽）
  - 活动（7 栏，滚动上限 500px）
  - 记忆（6 栏，440px）+ 账单（6 栏，520px）
  - 软件（12 栏，520px）
- **Supporting patterns**：每张卡片头部 = 独立 tint 的线性图标块 + 标题 + 状态副标题（原 `ctx.setSub` 写入卡片副标题）；卡片内 `ctx.navigate` 改为「滚动到目标卡片并聚焦」（去对话会聚焦输入框）。
- **States**：加载中各卡独立；单卡失败只在该卡显示错误 + 重试，不影响其它卡；空状态沿用原屏幕；未连接/令牌错误沿用全局错误页。
- **Accessibility**：语义化 `section` + `aria-labelledby`；焦点环 2px systemBlue；手机按钮 ≥ 44pt；`prefers-reduced-motion` 关闭过渡。
- **Implementation note**：原 `renderToday/renderChat/renderActivity/renderMemory/renderBilling/renderSoftware` 不改接口直接挂载；`music.ts` 新增 `renderMusicCard()`（同一份 `/ui/music/`，仅宿主从 body 级舞台换成卡片 iframe）；同时修复 `chat.ts` 初始化 `paintTurns()` 会把「前面还有 N 件事」历史清掉的既有 bug。

### 6.1 质感层 v2（材质 / 光影 / 层级）

首版被评价「没有质感」后的整层改造，规则按 HIG 材质章节落到 CSS，全部追加在 `styles.css` 末尾「质感层 v2」段：

- **两层材质，不混用**：导航/浮层用 Liquid Glass（`.topbar-inner` 悬浮胶囊 `blur(28px) saturate(190%)`、弹层大圆角玻璃），内容层用 Standard material（`.zone` 半透明厚材质 `rgba(255,255,255,.86)` / 深色 `rgba(28,28,30,.72)` + `blur(22px)` + 顶部 `::before` 受光高光）。
- **环境光背景**：`html,body` 固定三层 `radial-gradient`（浅色 `#eef0f7` 冷灰蓝、深色纯黑 + 微弱蓝紫晕），让半透明材质有东西可以透。
- **卡片头 = 图标块 + 双行标题**：7 个分区各自一套线性 SVG 图标（stroke=currentColor），放在 36px 圆角 11px 的 tint 渐变方块里（今日蓝 / 对话绿 / 音乐粉 / 活动橙 / 记忆紫 / 账单青 / 软件灰），形成可辨认的色彩锚点而正文保持克制。
- **控件**：按钮改胶囊（`999px`），primary 用 `#3aa5ff → accent → #0072e5` 渐变 + 蓝光投影，`:active` 缩到 `.96`；图标按钮做成带内阴影的圆片；输入框圆角 16px，`:focus` 加 `0 0 0 4px accent 20%` 柔光环；徽章前置状态圆点；弹层圆角 26px + `::backdrop` 模糊；账单总计块与进度条改用 inset 材质 + 渐变条；表头统一冷色 inset 底。
- **层次归零**：卡片内部的 `.row/.card/.notice` 去掉自己的边框与阴影（变透明分组行），由外层 `.zone` 统一承担材质；对话线程 `.zone-chat .chat` 做 20px 圆角内阴影凹槽。
- **空状态**：对话卡无记录时展示「想让它做什么？」+ `bootstrap.examples` 前 3 条开场建议，点一条填进输入框（填后仍需用户自己按发送）。
- **深色补丁**：`.pill.risk-write / .risk-network` 在深色下改半透明蓝底 `#74b8ff` 字，避免白底 pill 在暗卡片上刺眼。
- **移动端**：顶栏胶囊内品牌 + 动作按钮一行、7 个芯片第二行横滑（`.topbar` 在窄屏改 `display:block`，否则内层被 flex 撑出屏幕）；`scroll-margin-top: 118px` 对齐两行顶栏高度；对话空状态在窄屏隐藏 44px 图标、收紧间距以露出完整开场建议。
- **两个踩坑（回归防线）**：
  1. 旧独立对话屏根容器类名就叫 `.chat`（`flex` + `height: calc(100dvh - 132px)`），整合成单屏后会误伤活动时间线里 `kind=chat` 的 `li.tl-item.chat`，把每条撑到一屏高、留出 600px 空白 → 用 `.timeline .tl-item.chat { display:block; height:auto; margin-left:6px }` 隔离。
  2. 手机浏览器下自动 `focus()` 对话输入框会把 visualViewport 顶到输入框并弹键盘，顶栏胶囊被推出屏幕 → `autoFocusInput()` 只在 `(min-width: 720px) and (pointer: fine)` 时聚焦，且一律 `preventScroll`。

### 6.2 客户端壳层（按「标准客户端前端」清单按需补齐）

对照一份通用客户端前端清单逐项取舍：本地单用户工具该有的补齐，账号服务与商业化部分明确不做并在界面上说明。

**已补齐（`src/shell.ts` + `prefs.ts` + `main.ts` 新流程）**

| 清单类目 | 落地 |
| --- | --- |
| 启动与引导 | 首屏骨架屏（`.skeleton-bento` + 卡片内 `.zone-skeleton`）；首次使用引导弹层「上手清单」（5 项 + 进度条 + 直达按钮，`onboarding.complete` 或本机偏好 `guided` 后不再弹）；版本更新提示（`seenVersion` 与当前版本不同弹更新日志，首次只登记不打扰） |
| 账号与权限 | 用「连接与令牌」页代替登录/注册：按 `ApiError.code` 分 `unauthorized / no_token / logged_out / network` 给标题、说明与 `butler open` 推荐命令卡（可复制），支持手动填令牌与网关地址；说明单用户无云端账号。**不做**：注册、找回密码、验证码、第三方/扫码登录 |
| 主框架 | 顶栏右侧：全局搜索胶囊（`⌘K` / `Ctrl+K`、`/` 打开）、铃铛 + 未读红点、头像按钮（`B`，下拉菜单）、刷新；`#offline-bar` 离线条（`online`/`offline` 事件 + 重试） |
| 核心业务 | 原有 7 分区 bento 单屏不变；「404 页」接管未知分区 hash（`#nope`），给出 7 个分区快捷入口 |
| 消息与协作 | 通知中心抽屉：聚合待确认动作（`ui_confirm`）、失败/超时定时任务、未配置模型/未设花费上限提醒；点条目直达对应分区或设置；打开即记已读；偏好里 3 个通知开关可关 |
| 个人中心与设置 | 个人中心抽屉：hero（头像 / 主机名 / 已连接）、账号与安全（当前设备 / 访问令牌尾号 / 登录方式 / 退出登录）、偏好设置（外观三档：跟随系统·浅色·深色；减少动态效果；语言只读；3 个通知开关）、设备与会话（`session` upsert 按最近活跃最多 8 条）、支持与关于入口、数据目录 |
| 帮助与支撑 | 帮助中心（10 篇 FAQ `<details>` + 搜索过滤 + 快捷键表 + 终端命令表）；意见反馈（bug/idea/other + 4000 字计数，落盘 `data/feedback.jsonl`，成功后给编号并可再写一条）；关于 Butler（版本 / 构建 / Python / 平台 / 主机名 / 数据目录 / 仓库与 Issues 链接 / 复制版本信息）；更新日志（解析 `docs/CHANGELOG.md`）；隐私说明与用户协议静态页 |
| 异常与状态 | 骨架屏、空态（沿用各屏原空态）、404、网络异常页（`.auth-shell` + 离线条）、统一确认框 `confirmDialog`（危险动作红色确认，替代 `window.confirm`）、Toast 沿用 `showToast` |
| 商业化与运营 | **不做**：会员/订阅/支付/优惠券/积分/活动运营/广告——本地工具无此业务 |
| 管理后台 | **不做**：用户/内容/权限/数据报表——无多租户 |

**后端（`butler/core/ui_api.py`，`UI_ACTIONS` 新增 5 个 action）**

- `about`：版本、git 短哈希 + 日期、Python、平台、主机名、数据/记忆目录、MIT 许可、仓库与 Issues 链接、更新日志（解析 `docs/CHANGELOG.md` 的 `## 版本 - 日期` + `- 条目`）、启动时间。
- `search`：按 query 聚合记忆 / 活动 / 定时任务 / 已装软件四类，每类 try/except 互不影响，返回 `{query, groups[], total}`。
- `notifications`：待确认动作 + 失败任务 + 配置提醒，按时间倒序，返回 `{items, count, generated_at}`。
- `feedback`：校验类别与 2–4000 字，追加写 `data/feedback.jsonl`。
- `session`：登记 `data/ui_sessions.json`（按 `last_seen` 倒序留 8 条，保留 `first_seen`），返回主机/版本/运行时长/会话列表。

**偏好与主题**：`localStorage["butler.ui.prefs"]` 存外观、减少动态、3 个通知开关、`guided`、`seenVersion`、`notifReadAt`、`clientId`。外观三档需要"强制浅/深"压过系统，`web/scripts/theme.mjs` 的 `expandThemeCss()` 在构建时把 `styles.css` 里所有基础规则镜像为 `html[data-theme="light"] …`、把 `@media (prefers-color-scheme: dark)` 块展开为 `html[data-theme="dark"] …`，再补 `color-scheme`；`build.mjs` 对 panel 目标使用该函数，其它子应用仍直接拷贝。

**细节校准**：弹层打开后焦点落在 `<dialog>` 自身（`tabindex=-1`，不显示焦点环），避免一打开就在 ✕ 上亮蓝圈；引导弹层标题「上手清单」与 hero「欢迎使用 Butler」不重复；连接页 `unauthorized` 不再用红条重复标题，`logged_out` 单独文案；窄屏下引导弹层 `.onboard` 宽度随容器（不再用 `100vw-56px` 把进度条挤出卡片）；网络异常页去掉与主按钮重复的次要「重试连接」。

## 7. 验证方式

- TUI：`python3 -m pytest tests/unit/test_tui_design.py tests/unit/test_tui_wiring.py tests/unit/test_tui_rate_slider.py -q`；
  截图由 `App.export_screenshot()` + `scripts/tui_shot.py` 渲染。
- GUI：`cd web && bun run scripts/build.mjs`（CSP 校验无内联脚本/样式）+ `tsc -p apps/butler-ui/tsconfig.json`；
  预览截图用 Playwright + mock `/api/features/**`、`/api/music/**` 数据生成（见 `preview/README.md`）。

## 8. v3 终端工作台（当前形态，取代 v2 单屏 bento 作为网页主界面）

用户反馈「v2 卡片网格 + 玻璃材质不像一个正常的主界面，要 Claude Code / Codex 那样的」后，网页面板按「窄侧栏 + 主区一次一页 + 全高对话」重做；TUI 不受影响。

- **结构**：`#app.app` = `aside.sidebar`（品牌 / `+ 新对话` / `nav#rail` 7 个分区 / 底部连接状态）+ `div.main`（`header.page-head`：页名 + 一句副标题 + 搜索/铃铛/头像/刷新；`main#view`）。侧栏不再有顶部横排 chip，主区不再同时堆 7 张卡片。
- **路由**：hash 路由 `#/chat`（默认）`#/today` `#/activity` `#/memory` `#/billing` `#/software` `#/music`；旧 `#today` 等写法兼容；未知分区走 404 页（保留带图标的侧栏）。前进/后退、刷新都停在当前页。之前的「单屏总览」只保留在 TUI 与历史提交 `c2871d5` 里。
- **对话页（默认页）**：全高 flex，消息区 `max-width:780px` 居中可滚，输入框钉在底部；用户消息左侧 2px 橙色竖线，助手消息无框，步骤/改动卡只有 1px 线框 + 左侧状态色；输入框聚焦是灰色描边（不亮橙圈）。空状态标题带 `> ` 提示符 + 3 条示例。
- **视觉**：等宽字体栈（含中文回退）；两套调色板（浅 `#fbfaf8` 暖白 / 深 `#0b0b0c`），唯一的彩色强调是 `#c96442`（深色 `#d97757`），其余只用灰阶 + 绿/红/黄语义色；圆角 4–8px，无玻璃、无渐变、no shadow 或只留 1px 边框；主按钮为反色实底（浅色黑底白字、深色白底黑字）。
- **CSS 分层**：v3 规则全部加 `html body .app …` / `html body dialog.modal.modal …` / `html body dialog.drawer.drawer …` 前缀追加在 `styles.css` 末尾，靠优先级压过 v2 层与 `theme.mjs` 镜像出的 `html[data-theme=…]` 层；不改 v2 规则，回滚只需删末尾块。
- **壳层适配**：弹窗/抽屉改成方角面板；`drawer` 从右侧整高滑出、`modal` 居中；所有 `.brand-orb` / `.avatar` 统一成橙色方角图标（去渐变光晕）；`.btn.primary` 在弹层内不再走蓝色渐变；通知条目从卡片堆改成带分隔线的列表；搜索框灰描边；骨架屏换成侧栏+页头已就位时主区的三条骨架线。
- **手机（≤860px）**：侧栏折成顶部横条（图标 + 名称横向滚动，隐藏状态脚注/搜索标签/⌘K 提示），主区占满；抽屉全宽。
- **验证**：`tsc -p apps/butler-ui/tsconfig.json`、`bun run scripts/build.mjs`（CSP 校验通过，panel 产物 `index.html/styles.css/app.js`）；`python3 -m pytest tests/unit tests/test_ui_api.py tests/test_ui_api_shell.py -q` → 1155 passed / 3 skipped。截图脚本 `web/scripts/preview_v3.py`（内置 mock 网关，输出到 `preview/v3-*.png`）；24 张成品截图已入库 `docs/preview/`（清单见 `docs/preview/README.md`）。
