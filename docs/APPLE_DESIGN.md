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
- **Navigation shell**：毛玻璃顶栏 = 品牌（Butler + 副标题）+ 分段芯片（7 个分区，点击平滑滚动 + 系统蓝焦点环闪烁 1.2s）+ 刷新 / 连接设置圆按钮；滚动时 IntersectionObserver 同步芯片高亮与 URL hash（`#chat` 等可深链）。
- **Primary content**：`screens/unified.ts` 的 12 栏 bento 网格：
  - 今日（7 栏，滚动上限 520px）+ 对话（5 栏，卡片内固定高度 540px，输入框贴底）
  - 音乐（5 栏，卡片内嵌真实 `/ui/music/` iframe，高 300px；手机整页缩放到卡片宽）
  - 活动（7 栏，滚动上限 500px）
  - 记忆（6 栏，440px）+ 账单（6 栏，520px）
  - 软件（12 栏，520px）
- **Supporting patterns**：每张卡片头部 = 系统蓝圆点 + 标题 + 状态副标题（原 `ctx.setSub` 写入卡片副标题）+ 定位按钮；卡片内 `ctx.navigate` 改为「滚动到目标卡片并聚焦」（去对话会聚焦输入框）。
- **States**：加载中各卡独立；单卡失败只在该卡显示错误 + 重试，不影响其它卡；空状态沿用原屏幕；未连接/令牌错误沿用全局错误页。
- **Accessibility**：语义化 `section` + `aria-labelledby`；焦点环 2px systemBlue；手机按钮 ≥ 44pt；`prefers-reduced-motion` 关闭过渡。
- **Implementation note**：原 `renderToday/renderChat/renderActivity/renderMemory/renderBilling/renderSoftware` 不改接口直接挂载；`music.ts` 新增 `renderMusicCard()`（同一份 `/ui/music/`，仅宿主从 body 级舞台换成卡片 iframe）；同时修复 `chat.ts` 初始化 `paintTurns()` 会把「前面还有 N 件事」历史清掉的既有 bug。

## 7. 验证方式

- TUI：`python3 -m pytest tests/unit/test_tui_design.py tests/unit/test_tui_wiring.py tests/unit/test_tui_rate_slider.py -q`；
  截图由 `App.export_screenshot()` + `scripts/tui_shot.py` 渲染。
- GUI：`cd web && bun run scripts/build.mjs`（CSP 校验无内联脚本/样式）+ `tsc -p apps/butler-ui/tsconfig.json`；
  预览截图用 Playwright + mock `/api/features/**`、`/api/music/**` 数据生成（见 `preview/README.md`）。
