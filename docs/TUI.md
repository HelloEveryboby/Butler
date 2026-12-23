# 终端界面（TUI）—— 一个入口，四种信息密度

> `butler tui` 打开的是全屏终端界面。本文写清楚它**有什么、数据从哪来、哪些指标故意没有**，
> 以及改它的时候该动哪个文件。

---

## 1. 它长什么样

三块固定区域 + 一块可变区域：

```
┌──────────────────────────────────────────────────────────────┐
│ ▌ BUTLER  v2.0                        deepseek · ~/… · 13:47 │  ← 品牌条：身份 + 环境
│   本地优先 · 一个入口，全部工具                                │
├──────────┬───────────────────────────────────────────────────┤
│ 导航      │ 对话                                              │
│ 对话      │  ╭──────────────────────────────╮                │
│ 仪表板    │  │ BUTLER v2.0                  │  ← 可变区域     │
│ 工具箱    │  │ 本地优先 · 一个入口，全部工具  │                │
│ …        │  ╰──────────────────────────────╯                │
│          │  /help 命令 · ? 快捷键 · ctrl+p 命令面板           │
│          │                                                   │
├──────────┴───────────────────────────────────────────────────┤
│ ● 就绪  ⌘ 12  ⏱ 184ms  ▁▂▅█▃  ▓▓░░░░░░░░ 19%  视图 对话  ? │  ← 状态行
└──────────────────────────────────────────────────────────────┘
```

- **品牌条**：左边是谁、什么版本、一句话定位；右边是当前模型服务商、工作目录尾巴、时钟。每秒刷新一次。
- **导航**：13 个视图，纯文字，没有 emoji（emoji 在等宽终端里会撑破对齐）。
- **状态行**：只放**当场能算出来的**指标，见 §3。
- **可变区域**：对话 / 仪表板 / 工具箱 / 记忆 / 任务 / 技能 / 辅助工具 / 包管理 / 员工 / 朗读 / 扫描 / 时光机 / 设置。

按 `?` 或 `F1` 弹出快捷键表（分「输入 / 全局 / 命令」三组，只列真的注册过的键）。

## 2. 视觉口径

沿用 [界面视觉规范](./UI_DESIGN_SYSTEM.md) 的「安静的管家」：**颜色只表意，不表演**。终端里具体化成三条：

1. **雾蓝只承担品牌、焦点、高亮**（`#7aa2c8` 一族），正文是中性灰（`#c9d4de` / `#7d8a98`）。
   一屏里出现第三种饱和色，就是错。
2. **不用 emoji 堆状态**。状态是「一个点 + 一句话 + 颜色」：`● 就绪` / `● 执行中`。
3. **散落的颜色收敛**。命令目录是分批写的，早年各写一套亮青 `#00ffff` 和荧光绿；
   现在渲染前统一走 `theme_markup()` 改色，而不是逐处改字符串。

主题是 Textual `Theme` 对象（`build_theme()`），注册名 `butler-mist`，`on_mount` 时设为当前主题。
深浅两套色板在 `MIST_DARK` / `MIST_LIGHT`，切主题只需换 `palette()`。

## 3. 状态行的数据来源（重要）

状态行上每一个数字都必须能指到来源，否则不写：

| 位置 | 含义 | 来源 |
| :-- | :-- | :-- |
| `● 就绪 / 执行中` | 当前是否有命令在跑 | `SessionStats.status`，由 `_update_status()` 写 |
| `⌘ N` | 本会话执行过的命令条数 | `SessionStats.record()` 计数 |
| `⏱ 184ms` | 最近一条命令的耗时 | `time.monotonic()` 差值，在 `_handle_chat_input` 的 `finally` 里记 |
| `▁▂▅█▃` | 最近若干条命令的耗时曲线（min–max 归一，12 格） | 同上，保留最近 60 条；**不足 4 条不画** |
| `▓▓░░░░░░░░ 19%` | 物理内存占用，≥85% 转警示色 | `psutil.virtual_memory()`；取不到就整段不显示 |
| `视图 对话` | 当前视图 | `_set_view()` 同步 |

**故意没有的东西**：token 计数、TPS、上下文占用百分比。

原因很直接：TUI 的对话输入是**命令分发**（`/help`、`weather 北京`、`ls -la`），不走模型；
没有真实的 token 用量可读。把假数字放上去，等于在界面上撒谎。
接上模型会话后（`command_callback` 指向 Butler 主进程），这三项可以按真实用量补进来——位置已经留好。

## 4. 文件结构

| 文件 | 职责 |
| :-- | :-- |
| `butler/tui/design.py` | 设计层：调色板、`build_theme()`、`theme_markup()`、`segment_bar()`、`sparkline()`、`SessionStats`、`BrandBar`、`StatusLine`、`ShortcutsScreen` |
| `butler/tui/main.py` | 装配：`compose()` 布局、视图切换、命令分发、状态同步 |
| `butler/tui/command_catalog.py` | 命令目录（名称、别名、分类、示例），TUI 与 CLI 共用 |
| `butler/tui/os_command_adapter.py` | 跨平台系统命令 |
| `butler/tui/content_panels.py` | 朗读 / 扫描面板 |

纯函数（`segment_bar` / `sparkline` / `fmt_ms` / `shorten_home` / `heat`）都在 `design.py` 里，
不依赖运行中的 App，所以能直接单测：`tests/unit/test_tui_design.py`。

## 5. 命令分发的一个坑（已修）

`/help` 曾经返回「未知工具: help」——因为它先进了 Linux 风格解析器，被当成不存在的路径。
现在的顺序是：

1. `/` 开头且命中命令目录（或 `help/status/clear/exit` 这类元命令）→ 命令目录处理；
2. `/` 开头且确实是本机存在的可执行文件或目录（`/usr/bin/ls`）→ 交给系统命令；
3. 其余 `/` 开头 → 走命令目录的模糊建议（比「未知工具」有用）；
4. 不以 `/` 开头 → Linux 风格命令（`weather 北京`、`ls -la /tmp`、`junk_scan`）。

## 6. 改界面时的自检

```bash
# 纯函数 + 挂载 + 快捷键面板
python -m pytest tests/unit/test_tui_design.py -q

# 真机看一眼（不需要显示器，导出 SVG 再转图）
python - <<'PY'
import asyncio
from pathlib import Path
from butler.tui.main import ButlerTUI

async def main():
    app = ButlerTUI()
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        Path("/tmp/tui.svg").write_text(app.export_screenshot(), encoding="utf-8")

asyncio.run(main())
PY
```

导出的是 SVG，里面 `<text>` 带 `textLength`。用浏览器打开时，若系统缺等宽 CJK 字体，
中文会按 fallback 字形压到英文上——给 `<text>` 补 `lengthAdjust="spacingAndGlyphs"` 即可对齐。
这是**截图管线的坑，不是界面的坑**：真终端里字体由用户自己选，不会重叠。

## 7. 已知限制

- 只在 100 列以上的终端验证过；80 列下侧栏与内容区会挤，`ComposeResult` 没有做窄屏折叠。
- 无鼠标拖拽选区的自定义样式，靠终端自身。
- 快捷键固定（`?` / `F1` / `Esc` / `Ctrl+P` / `Ctrl+Q`），没有做用户自定义。
- 深浅主题可切换，但还没做「跟随系统」。Textual 支持 `OSC 11` 查询，后续可接。
