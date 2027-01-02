"""TUI 的视觉层：主题、品牌条、状态行、快捷键面板、消息前缀。

设计口径来自 Apple Human Interface Guidelines（apple-design-skill / references）：

- **Clarity（清晰）**：大标题 + 次级说明 + 分组列表，信息按「现在要做什么」排，不堆装饰；
- **Deference（退让）**：界面用中性深色材质（systemBackground / secondarySystemBackground /
  tertiarySystemBackground）托住内容，只有可操作项与当前焦点用 systemBlue；
- **Depth（层次）**：顶栏、内容、状态行用 1px 分隔线（separator）分层，不用高饱和色块；
- **Color**：语义色直接取 HIG《Color》表的深色/浅色系统色（Blue/Green/Red/Yellow/Orange/
  Indigo/Cyan + systemGray 系列），正文对比度按 HIG《Dark Mode》≥ 4.5:1 校验；
- **Typography**：沿用 SF Pro 的文字层级——Large Title（粗体主标题）/ Headline（小标题粗体）/
  Body（正文）/ Subheadline（次要说明）/ Caption（等宽小字），终端里用字重与灰度模拟层级；
- **Materials**：终端没有毛玻璃，用 two-tone 面板（panel 底 + surface 抬升）与圆角边框近似
  Standard materials 的「层次」语义；Liquid Glass 只留给浮层（快捷键面板、弹层）。

深色为默认（black 底 + #1c1c1e 面板），浅色给浅底终端；两个模式都提供对应系统色。
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field

from rich.cells import cell_len
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import Static

BRAND = "Butler"
VERSION = "v2.0"
TAGLINE = "本地优先 · 一个入口，全部工具"

# 消息前缀（Claude Code 的符号系统，见 docs/TUI.md）
PREFIX = {
    "user": ">",
    "ai": "●",
    "system": "└",
    "error": "●",
    "ok": "●",
}

# 深色（默认）：HIG《Color》深色系统色。background 是 base（纯黑），panel/surface 是
# secondary/tertiarySystemBackground 的抬升层；primary 是 systemBlue，语义色各归其位。
CLAUDE_DARK = {
    "background": "#000000",
    "panel": "#1c1c1e",
    "surface": "#2c2c2e",
    "primary": "#0091ff",  # systemBlue (dark)
    "secondary": "#6d7cff",  # systemIndigo (dark)
    "accent": "#3cd3fe",  # systemCyan (dark)
    "foreground": "#ffffff",  # label
    "muted": "#8e8e93",  # secondaryLabel / systemGray (dark)
    "dim": "#636366",  # tertiaryLabel / systemGray2 (dark)
    "success": "#30d158",  # systemGreen (dark)
    "warning": "#ffd600",  # systemYellow (dark)
    "error": "#ff4245",  # systemRed (dark)
    "separator": "#38383a",  # separator (dark)
    "fill": "#2c2c2e",  # tertiarySystemFill (dark)
}

# 浅色：HIG《Color》浅色系统色。次要文字/语义色在浅底上用高对比档，保证 ≥ 4.5:1
CLAUDE_LIGHT = {
    "background": "#ffffff",
    "panel": "#f2f2f7",  # systemGray6 (light)
    "surface": "#e5e5ea",  # systemGray5 (light)
    "primary": "#0088ff",  # systemBlue (light)
    "secondary": "#6155f5",  # systemIndigo (light)
    "accent": "#00c3d0",  # systemTeal (light)
    "foreground": "#1c1c1e",  # label
    "muted": "#6e6e73",  # secondaryLabel
    "dim": "#8e8e93",  # systemGray (light)
    "success": "#34c759",  # systemGreen (light)
    "warning": "#c55300",  # accessible orange (light)
    "error": "#e9152d",  # accessible red (light)
    "separator": "#c6c6c8",
    "fill": "#d1d1d6",
}

# 兼容旧名字：main.py 与测试都按 MIST_* 引用
MIST_DARK = CLAUDE_DARK
MIST_LIGHT = CLAUDE_LIGHT

THEME_NAME = "butler-claude"


# 命令目录、工具函数的标题里混着 emoji（📖 内容 / 🛠 系统）。终端里 emoji 是双宽且
# 依赖字体，一屏里混几个就会把列对歪；这里在渲染前统一删掉。只删表情区，
# ✔ ✖ ⚙ 这类「符号」保留——它们有语义，不是装饰。
_EMOJI = re.compile("[\U0001f000-\U0001faff\U00002600-\U000026ff\U0000fe0f\U0000200d]")


def strip_emoji(markup: str) -> str:
    """去掉 emoji 与变体选择符，顺手清掉留下的双空格。"""
    text = _EMOJI.sub("", markup)
    return re.sub(r"^[ \t]+", "", text, flags=re.MULTILINE) if text != markup else text


def clip_line(line: str, width: int) -> str:
    """按显示列截断一行（中文占两列），超宽用省略号收尾。

    工具会把 dict/json 直接 str 出来，一行几百列；不截断就是横向撑爆终端。
    """
    if width < 8:
        width = 8
    if cell_len(line) <= width:
        return line
    out: list[str] = []
    used = 0
    for char in line:
        w = cell_len(char)
        if used + w > width - 1:
            break
        out.append(char)
        used += w
    return "".join(out) + "…"


def theme_markup(markup: str) -> str:
    """把散落在命令实现里的亮青/荧光色收敛到主题色。

    命令目录和各工具函数是分批写的，颜色各写一套，用户看到的就是「几个界面拼在一起」。
    在渲染前统一改色，比逐个改几十处字符串安全，也不会漏。
    """
    c = CLAUDE_DARK["primary"]
    ok = CLAUDE_DARK["success"]
    warn = CLAUDE_DARK["warning"]
    err = CLAUDE_DARK["error"]
    accent = CLAUDE_DARK["accent"]
    out = markup
    for old, new in (
        ("[bold cyan]", f"[bold {c}]"),
        ("[/bold cyan]", f"[/bold {c}]"),
        ("[bright_cyan]", f"[{c}]"),
        ("[/bright_cyan]", f"[/{c}]"),
        ("[cyan]", f"[{c}]"),
        ("[/cyan]", f"[/{c}]"),
        ("#00ffff", c),
        ("[bold green]", f"[bold {ok}]"),
        ("[/bold green]", f"[/bold {ok}]"),
        ("[green]", f"[{ok}]"),
        ("[/green]", f"[/{ok}]"),
        ("[bold yellow]", f"[bold {warn}]"),
        ("[/bold yellow]", f"[/bold {warn}]"),
        ("[yellow]", f"[{warn}]"),
        ("[/yellow]", f"[/{warn}]"),
        ("[bold red]", f"[bold {err}]"),
        ("[/bold red]", f"[/bold {err}]"),
        ("[red]", f"[{err}]"),
        ("[/red]", f"[/{err}]"),
        ("[bold magenta]", f"[bold {accent}]"),
        ("[/bold magenta]", f"[/bold {accent}]"),
        ("[magenta]", f"[{accent}]"),
        ("[/magenta]", f"[/{accent}]"),
    ):
        out = out.replace(old, new)
    return out


def palette(dark: bool = True) -> dict[str, str]:
    return CLAUDE_DARK if dark else CLAUDE_LIGHT


def build_theme(name: str = THEME_NAME, dark: bool = True) -> Theme:
    """Textual 主题对象：把上面那套颜色翻译成 Textual 认识的变量。"""
    colors = palette(dark)
    return Theme(
        name=name,
        primary=colors["primary"],
        secondary=colors["secondary"],
        accent=colors["accent"],
        foreground=colors["foreground"],
        background=colors["background"],
        surface=colors["surface"],
        panel=colors["panel"],
        success=colors["success"],
        warning=colors["warning"],
        error=colors["error"],
        dark=dark,
        variables={
            "muted": colors["muted"],
            "dim": colors["dim"],
            "separator": colors["separator"],
            "fill": colors["fill"],
            "block-cursor-background": colors["primary"],
            "input-cursor-background": colors["primary"],
        },
    )


# ------------------------------------------------------------------ 纯函数（可单测）

_BLOCKS = "▁▂▃▄▅▆▇█"


def segment_bar(ratio: float, width: int = 12, filled: str = "▓", empty: str = "░") -> str:
    """分段进度条。ratio 会被夹到 0..1，宽度至少 1 格，四舍五入不留半格。"""
    if width < 1:
        width = 1
    ratio = max(0.0, min(1.0, float(ratio or 0.0)))
    used = int(round(ratio * width))
    if used == 0 and ratio > 0:
        used = 1
    if used > width:
        used = width
    return filled * used + empty * (width - used)


def sparkline(values: list[float], width: int = 12) -> str:
    """把一串耗时/速度画成等宽 sparkline。空数据返回空串，不是一排最低块。"""
    data = [float(v) for v in values if v is not None][-width:]
    if not data:
        return ""
    low, high = min(data), max(data)
    if high - low < 1e-9:
        return _BLOCKS[(len(_BLOCKS) - 1) // 2] * len(data)
    span = high - low
    return "".join(_BLOCKS[int((value - low) / span * (len(_BLOCKS) - 1))] for value in data)


def compact(number: float) -> str:
    """1234 -> 1.2k，1_000_000 -> 1.0M。状态行只有一格，不写全数字。"""
    value = float(number)
    for unit, scale in (("M", 1_000_000), ("k", 1_000)):
        if abs(value) >= scale:
            return f"{value / scale:.1f}{unit}"
    return f"{value:.0f}"


def fmt_ms(seconds: float | None) -> str:
    """耗时：小于 1 秒给毫秒，超过给秒（一位小数）。None 显示 ——，不假装 0。"""
    if seconds is None:
        return "—"
    if seconds < 1:
        return f"{int(seconds * 1000)}ms"
    if seconds < 60:
        return f"{seconds:.1f}s"
    return f"{int(seconds // 60)}m{int(seconds % 60):02d}s"


def fmt_clock(stamp: float | None = None) -> str:
    return time.strftime("%H:%M", time.localtime(stamp if stamp is not None else time.time()))


def shorten_home(path: str, home: str | None = None) -> str:
    """把 /home/user/xxx 缩成 ~/xxx：状态行放不下绝对路径。"""
    home = home if home is not None else os.path.expanduser("~")
    if home and path.startswith(home):
        return "~" + path[len(home) :]
    return path


def heat(ratio: float) -> str:
    """语义色名：进度条/百分比据此上色，超过 0.9 才算 hot。"""
    if ratio >= 0.9:
        return "error"
    if ratio >= 0.7:
        return "warning"
    return "success"


def indent_block(text: str, columns: int = 2) -> str:
    """多行内容续行缩进，让整个块挂在 ``⏺`` 下面的 ``⎿`` 后面。

    不处理的话，``/help`` 这种十几行的输出会从第 2 行起顶到最左边，
    读起来像两段不相干的内容。
    """
    if "\n" not in text:
        return text
    pad = " " * columns
    return text.replace("\n", "\n" + pad)


def message_prefix(tag: str) -> tuple[str, str]:
    """按消息类型给（前缀字符, 语义色名）。颜色名而不是色值，方便主题切换。

    Claude Code 用 ``⏺`` 与 ``⎿``；这两个码位在 DejaVu Sans Mono 一类常见等宽字体里
    没有字形，会掉成方框，所以这里换成覆盖面更好的 ``●`` 与 ``└``，语义一样。
    """
    mark = PREFIX.get(tag, "●")
    color = {
        "user": "dim",
        "ai": "primary",
        "system": "dim",
        "error": "error",
        "ok": "success",
        "normal": "primary",
    }.get(tag, "primary")
    return mark, color


def welcome_block() -> Text:
    """对话为空时的开场：三行信息 + 三条真能用上的入口。"""
    colors = palette()
    text = Text()
    text.append("  ● ", style=f"bold {colors['primary']}")
    text.append("Butler", style=f"bold {colors['foreground']}")
    text.append(f"   {VERSION}", style=colors["dim"])
    text.append("\n")
    text.append(f"  {TAGLINE}\n", style=f"bold {colors['foreground']}")
    text.append("  终端里直接干活：命令、技能、系统工具，都不过模型\n", style=colors["muted"])
    text.append("\n")
    text.append("  常用操作\n", style=f"bold {colors['muted']}")
    for key, desc in (
        ("/help", "命令总览"),
        ("/view", "切换视图"),
        ("/howto", "一句话找命令"),
        ("?", "快捷键"),
    ):
        text.append("    ", style="")
        text.append(f"{key:<8}", style=colors["primary"])
        text.append(f"  {desc}\n", style=colors["foreground"])
    text.append("\n")
    text.append("  cwd  ", style=colors["dim"])
    text.append(_short_path(shorten_home(os.getcwd())), style=colors["muted"])
    return text


def _short_path(path: str, limit: int = 42) -> str:
    """长路径中间省略：开头保留（能认出是哪台机器），结尾保留（能认出是哪个项目）。"""
    if cell_len(path) <= limit:
        return path
    keep = (limit - 3) // 2
    return path[:keep] + "…" + path[-keep:]


# ------------------------------------------------------------------ 会话统计


@dataclass
class SessionStats:
    """状态行的数据源。只收真实发生的事：命令数、耗时、工具数。"""

    commands: int = 0
    tools: int = 0
    durations: list[float] = field(default_factory=list)
    status: str = "就绪"
    view: str = "对话"
    started: float = field(default_factory=time.monotonic)

    def record(self, seconds: float) -> None:
        self.commands += 1
        self.durations.append(max(0.0, float(seconds)))
        del self.durations[:-60]

    @property
    def last(self) -> float | None:
        return self.durations[-1] if self.durations else None

    @property
    def uptime(self) -> float:
        return time.monotonic() - self.started


# ------------------------------------------------------------------ 组件


class BrandBar(Static):
    """顶栏一行：``✻ Butler  v2.0``，右侧服务商 / 目录 / 时钟。

    Claude Code 把品牌放在欢迎块里；这里保留一行顶栏，是因为 Butler 有 13 个视图，
    用户需要随时知道「我在哪、连的是哪个服务商」。
    """

    can_focus = False
    DEFAULT_CSS = """
    BrandBar {
        /* 一行内容 + 一行细边框 */
        height: 2;
        padding: 0 2;
        background: $background;
        border-bottom: solid $panel;
    }
    """

    def on_mount(self) -> None:
        self.set_interval(1.0, self.refresh)

    def render(self) -> Text:
        colors = CLAUDE_DARK
        provider = os.getenv("AI_PROVIDER", "deepseek") or "deepseek"
        cwd = shorten_home(os.getcwd())
        if cell_len(cwd) > 26:
            cwd = "…" + cwd[-24:]
        right = f"{provider}  ·  {cwd}  ·  {fmt_clock()}"
        width = self.size.width or (self.app.size.width if self.app else 0) or 100

        text = Text(no_wrap=True, overflow="ellipsis")
        text.append("● ", style=f"bold {colors['primary']}")
        text.append(BRAND, style=f"bold {colors['foreground']}")
        text.append(f"  {VERSION}", style=colors["dim"])
        pad = width - 4 - cell_len(right) - cell_len("● Butler  v2.0")
        text.append(" " * max(pad, 1), style="")
        if pad > 8:
            text.append(right, style=colors["dim"])
        return text


SPARK_WIDTH = 8


class StatusLine(Static):
    """底部一行：``✻ 就绪 · ⌘ 3 · 123ms · mem 19% · 对话``。

    只放能指到来源的数字（见 docs/TUI.md §3）。没有 token/TPS 就不写。
    """

    can_focus = False
    DEFAULT_CSS = """
    StatusLine {
        dock: bottom;
        height: 1;
        padding: 0 2;
        background: $background;
        color: $text-muted;
    }
    """

    def __init__(self, stats: SessionStats) -> None:
        super().__init__()
        self.stats = stats

    def on_mount(self) -> None:
        self.set_interval(0.5, self.refresh)

    def render(self) -> Text:
        colors = CLAUDE_DARK
        busy = self.stats.status not in ("就绪", "")
        text = Text(no_wrap=True, overflow="ellipsis")
        text.append("● " if busy else "· ", style=colors["primary"] if busy else colors["dim"])
        text.append(self.stats.status, style=colors["foreground"] if busy else colors["muted"])

        text.append("  ·  ", style=colors["dim"])
        text.append(f"⌘ {self.stats.commands}", style=colors["muted"])
        if self.stats.last is not None:
            # 还没跑过命令时不摆一个「—」占位，空着比假装有数好看
            text.append("  ·  ", style=colors["dim"])
            text.append(fmt_ms(self.stats.last), style=colors["muted"])

        # 一两个样本画出来只是两个点；够 4 条再当曲线用
        line = (
            sparkline(self.stats.durations, width=SPARK_WIDTH) if self.stats.commands >= 4 else ""
        )
        if line:
            text.append("  ·  ", style=colors["dim"])
            text.append(line, style=colors["secondary"])

        usage = memory_ratio()
        if usage is not None:
            text.append("  ·  ", style=colors["dim"])
            text.append("mem ", style=colors["dim"])
            text.append(segment_bar(usage, width=8), style=colors[heat(usage)])
            text.append(f" {usage * 100:.0f}%", style=colors["dim"])

        text.append("  ·  ", style=colors["dim"])
        text.append(self.stats.view, style=colors["dim"])
        return text


def memory_ratio() -> float | None:
    """物理内存占用。拿不到就返回 None——状态行宁可少一格，也不要编数字。"""
    try:
        import psutil

        return float(psutil.virtual_memory().percent) / 100.0
    except Exception:
        return None


CAP_WIDTH = 10


class ShortcutsScreen(ModalScreen):
    """`?` 打开的快捷键面板。只列真的注册了的东西，别写想象出来的键。"""

    BINDINGS = [
        ("escape", "dismiss", "关闭"),
        ("question_mark", "dismiss", "关闭"),
    ]

    DEFAULT_CSS = """
    ShortcutsScreen {
        align: center middle;
        background: $background 70%;
    }
    #shortcuts-card {
        width: 66;
        height: auto;
        padding: 1 2;
        background: $panel;
        border: round $primary 60%;
    }
    """

    # 分组只按「用户想干什么」分，不按实现模块分；每组里只写真的注册过的键
    GROUPS = [
        (
            "输入",
            [
                ("enter", "发送 / 执行当前输入"),
                ("↑ ↓", "在命令建议与列表间移动"),
                ("tab", "补全选中的命令"),
                ("ctrl+l", "清空对话"),
            ],
        ),
        (
            "全局",
            [
                ("?", "打开这个面板"),
                ("ctrl+p", "命令面板"),
                ("ctrl+q", "退出 Butler"),
                ("esc", "返回对话"),
            ],
        ),
        (
            "命令",
            [
                ("/help", "命令分类总览"),
                ("/view", "切换视图（13 个）"),
                ("/howto", "用一句话找命令"),
            ],
        ),
    ]

    def compose(self) -> ComposeResult:
        colors = CLAUDE_DARK
        body = Text()
        body.append("\n")
        for index, (group, rows) in enumerate(self.GROUPS):
            if index:
                body.append("\n")
            body.append(f"  {group}\n", style=f"bold {colors['primary']}")
            body.append("  " + "─" * 58 + "\n", style=colors["dim"])
            for key, desc in rows:
                body.append("  ")
                if key.startswith("/"):
                    # 斜杠命令本身就是命令，不用再套方括号，否则看着像闭合标签
                    body.append(key, style=colors["primary"])
                    used = cell_len(key)
                else:
                    cap = f"[{key}]"
                    body.append(cap, style=colors["foreground"])
                    used = cell_len(cap)
                body.append(" " * max(1, CAP_WIDTH - used), style="")
                body.append(f"{desc}\n", style=colors["foreground"])
        with Vertical(id="shortcuts-card"):
            yield Static(_title("快捷键"), classes="card-title")
            yield Static(body)
            yield Static(Text("  esc 或 ? 关闭", style=colors["dim"]))


def _title(text: str) -> Text:
    colors = CLAUDE_DARK
    line = Text()
    line.append("● ", style=f"bold {colors['primary']}")
    line.append(text, style=f"bold {colors['foreground']}")
    return line
