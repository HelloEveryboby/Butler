# 终端界面（TUI）—— Claude Code 式的单列终端

> `butler tui` 打开的是全屏终端界面。本文写清楚它**长什么样、符号什么意思、数据从哪来、
> 哪些指标故意没有**，以及改它的时候该动哪个文件。

---

## 1. 它长什么样

单列，从上到下四段：品牌行 → 消息流 → 输入框 → 提示行，状态行钉在最底部。

```
✻ Butler  v2.0                    deepseek · ~/…/Butler · 14:01   ← 品牌行（一行）

✻ 欢迎使用 Butler  v2.0                                          ← 消息流
                                                                  （对话为空时是欢迎块）
  本地优先 · 一个入口，全部工具
  终端里直接干活：命令、技能、系统工具，都不过模型

  /help  命令总览
  /view  切换视图
  /howto 一句话找命令
  ?      快捷键

  cwd  ~/.doubao/agent_mode/workspace/Butler

> sys_info                                                        ← 用户输入
└ 获取系统信息…                                                   ← 工具过程
● {'status': 'ok', 'system': {'system': 'Linux', …}}             ← 工具结果

╭──────────────────────────────────────────────────────────────╮
│ > 问点什么，或者 /help 看全部命令                              │  ← 输入框（圆角，无按钮）
╰──────────────────────────────────────────────────────────────╯
? 快捷键  ·  /help 命令  ·  /view 切视图  ·  esc 返回            ← 提示行
· 就绪  ·  ⌘ 2  ·  183ms  ·  mem ▓▓░░░░░░ 20%  ·  对话           ← 状态行
```

**没有侧栏**。13 个视图改由 `/view` 进：`/view` 列出全部（带序号和英文 key），
`/view 3` 或 `/view 记忆` 直接切，`esc` 回对话。这样主区永远是一整幅，消息不会被挤成窄条。

## 2. 符号系统

| 符号 | 含义 | 颜色 |
| :-- | :-- | :-- |
| `✻` | 品牌标记、执行中状态点 | 陶土橙 `#d97757` |
| `>` | 你输入的内容 | 灰 |
| `●` | 助手 / 工具返回的结果 | 白（错误时红） |
| `└` | 工具执行过程（`获取系统信息…`） | 灰，续行缩进两列 |
| `·` | 状态行分隔、空闲状态点 | 暗灰 |

> Claude Code 用的是 `⏺`（U+23FA）和 `⎿`（U+23BF）。这两个码位在 DejaVu Sans Mono
> 一类常见等宽字体里**没有字形**，会掉成方框，所以换成覆盖更好的 `●` 与 `└`，语义一样。
> `✻` 保留（U+273B，DejaVu 有字形）。

## 3. 键位

| 键 | 作用 |
| :-- | :-- |
| `enter` | 发送 / 执行当前输入 |
| `↑` `↓` | 在命令建议里移动 |
| `tab` | 补全选中的命令 |
| `ctrl+l` | 清空对话（重放欢迎块） |
| `?` / `f1` | 快捷键面板 |
| `esc` | 关闭浮层 / 从任意视图回对话 |
| `ctrl+p` | Textual 自带的命令面板 |
| `ctrl+q` | 退出 |

## 4. 视觉口径

沿用 [界面视觉规范](./UI_DESIGN_SYSTEM.md) 的「安静的管家」：**颜色只表意，不表演**。终端里三条：

1. **陶土橙只承担品牌、提示符、助手圆点和焦点**，正文是中性灰（`#e8e4de` / `#9a948b`）。
   一屏里出现第二种饱和色就是错。
2. **不用 emoji**。命令目录和工具函数里早年混进去的 📖🛠🌐 在渲染前统一
   `strip_emoji()` 掉——emoji 是双宽且依赖字体，几个就会把列对歪。
3. **散落的颜色收敛**。`theme_markup()` 把命令实现里的亮青 `#00ffff`、荧光绿统一改成主题色。

主题是 Textual `Theme`（`build_theme()`），注册名 `butler-claude`，`on_mount` 时设为当前主题。
深浅两套色板在 `CLAUDE_DARK` / `CLAUDE_LIGHT`（`MIST_*` 是兼容别名）。

## 5. 状态行的数据来源（重要）

状态行上每一个数字都必须能指到来源，否则不写：

| 位置 | 含义 | 来源 |
| :-- | :-- | :-- |
| `就绪 / 执行中` | 当前是否有命令在跑 | `SessionStats.status`，由 `_update_status()` 写 |
| `⌘ N` | 本会话执行过的命令条数 | `SessionStats.record()` 计数 |
| `183ms` | 最近一条命令的耗时 | `time.monotonic()` 差值，在 `_handle_chat_input` 的 `finally` 里记 |
| `▁▂▅█` | 最近若干条命令的耗时曲线（min–max 归一，8 格） | 同上，保留最近 60 条；**不足 4 条不画** |
| `mem ▓▓░░ 20%` | 物理内存占用，≥85% 转警示色 | `psutil.virtual_memory()`；取不到就整段不显示 |
| `对话 / 记忆 …` | 当前视图 | `_set_view()` 同步 |

**故意没有的东西**：token 计数、TPS、上下文占用百分比。

原因很直接：TUI 的输入是**命令分发**（`/help`、`weather 北京`、`ls -la`），不走模型，
没有真实 token 用量可读。把假数字放上去等于在界面上撒谎。接上模型会话后，
`StatusLine.render` 里加两段就能按真实用量补齐。

## 6. 长输出怎么处理

工具会把 dict/json 直接 `str()` 出来，一行几百列。渲染前按可用宽度截断（中文按两列算，
`clip_line()`），超出用 `…` 收尾；多行内容续行缩进两列，挂在 `└` 下面（`indent_block()`）。
不处理的话，一条 `/help` 就能把终端横向撑爆。

## 7. 文件结构

| 文件 | 职责 |
| :-- | :-- |
| `butler/tui/design.py` | 设计层：调色板、`build_theme()`、`theme_markup()`、`strip_emoji()`、`clip_line()`、`segment_bar()`、`sparkline()`、`SessionStats`、`BrandBar`、`StatusLine`、`ShortcutsScreen`、`welcome_block()` |
| `butler/tui/main.py` | 装配：`compose()` 布局、视图切换（`/view`）、命令分发、状态同步 |
| `butler/tui/command_catalog.py` | 命令目录（名称、别名、分类、示例），TUI 与 CLI 共用 |
| `butler/tui/os_command_adapter.py` | 跨平台系统命令 |
| `butler/tui/content_panels.py` | 朗读 / 扫描面板 |

纯函数（`segment_bar` / `sparkline` / `fmt_ms` / `shorten_home` / `heat` / `indent_block` /
`clip_line` / `strip_emoji`）都不依赖运行中的 App，可以直接单测：`tests/unit/test_tui_design.py`。

## 8. 命令分发的一个坑（已修）

`/help` 曾经返回「未知工具: help」——因为它先进了 Linux 风格解析器，被当成不存在的路径。
现在的顺序是：

1. `/` 开头且命中命令目录（或 `help/status/clear/exit` 这类元命令）→ 命令目录处理；
2. `/` 开头且确实是本机存在的可执行文件或目录（`/usr/bin/ls`）→ 交给系统命令；
3. 其余 `/` 开头 → 走命令目录的模糊建议（比「未知工具」有用）；
4. 不以 `/` 开头 → Linux 风格命令（`weather 北京`、`ls -la /tmp`、`junk_scan`）。

## 9. 改界面时的自检

```bash
# 纯函数 + 挂载 + 前缀 + /view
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
这是**截图管线的坑，不是界面的坑**：真终端里字体由用户自己选。

## 10. 已知限制

- 100 列以上验证过；80 列下输入框与消息会显得窄，没做窄屏折叠。
- 没有流式输出：命令是同步执行的，执行期间界面不刷新（所以没有 `esc to interrupt`）。
  接上模型会话后可改为 worker + 中断。
- 快捷键固定，不能自定义。
- 浅色主题已定义（`CLAUDE_LIGHT`）但未做「跟随系统」。
