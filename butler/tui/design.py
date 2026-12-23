"""TUI 的视觉层：主题、品牌条、状态行、快捷键面板。

为什么单独一层：``main.py`` 是 3000 多行的业务，颜色和字体细节散在里面就会被
各视图各写一套（亮青 ``#00ffff`` 配荧光绿那种）。这里只回答两个问题：

1. 一套颜色怎么定义（深色为默认，浅色跟随终端）；
2. 一行状态/一个进度条怎么画——纯函数，能单测，不依赖终端。

参考的是 Claude Code 系 TUI 的口径：雾蓝只承担品牌、焦点与高亮，正文保持中性灰；
状态用点与色阶，不用 emoji 堆叠。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from rich.cells import cell_len
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import Static

BRAND = "BUTLER"
VERSION = "v2.0"
TAGLINE = "本地优先 · 一个入口，全部工具"

# 深色（默认）：近黑蓝底 + 雾蓝强调，正文是中性灰，不刺眼
MIST_DARK = {
    "background": "#0b0f14",
    "panel": "#10161d",
    "surface": "#151d26",
    "primary": "#7aa2c8",
    "secondary": "#5c7d9e",
    "accent": "#8fb8de",
    "foreground": "#c9d4de",
    "muted": "#7d8a98",
    "dim": "#55616d",
    "success": "#6fb08a",
    "warning": "#c9a86a",
    "error": "#c4675f",
}

# 浅色：给浅底终端用（OSC 11 查不到时仍走深色，宁可深也不刺眼）
MIST_LIGHT = {
    "background": "#f5f7fa",
    "panel": "#eef2f7",
    "surface": "#e7edf4",
    "primary": "#3f6b91",
    "secondary": "#5c7d9e",
    "accent": "#2f5b80",
    "foreground": "#2a333d",
    "muted": "#63707d",
    "dim": "#8b98a5",
    "success": "#2f7d57",
    "warning": "#8a6a1f",
    "error": "#a8443c",
}


def theme_markup(markup: str) -> str:
    """把散落在命令实现里的亮青/荧光色收敛到主题色。

    命令目录和各工具函数是分批写的，颜色各写一套，用户看到的就是「几个界面拼在一起」。
    在渲染前统一改色，比逐个改几十处字符串安全，也不会漏。
    """
    c = MIST_DARK["primary"]
    ok = MIST_DARK["success"]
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
    ):
        out = out.replace(old, new)
    return out


def palette(dark: bool = True) -> dict[str, str]:
    return MIST_DARK if dark else MIST_LIGHT


def build_theme(name: str = "butler-mist", dark: bool = True) -> Theme:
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
            "block-cursor-background": colors["primary"],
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


def splash_card(width: int = 46) -> Text:
    """进入时的品牌卡：三行，按显示列对齐（中文占两列），右边框不会错位。"""
    colors = palette()
    inner = width - 2
    text = Text()
    text.append("  ╭" + "─" * inner + "╮\n", style=colors["dim"])

    text.append("  │  ", style=colors["dim"])
    text.append(BRAND, style=f"bold {colors['accent']}")
    text.append(f"  {VERSION}", style=colors["dim"])
    text.append(" " * (inner - 2 - len(BRAND) - 2 - len(VERSION)), style=colors["dim"])
    text.append("│\n", style=colors["dim"])

    text.append("  │  ", style=colors["dim"])
    text.append(TAGLINE, style=colors["muted"])
    text.append(" " * max(inner - 2 - cell_len(TAGLINE), 0), style=colors["dim"])
    text.append("│\n", style=colors["dim"])

    text.append("  ╰" + "─" * inner + "╯\n", style=colors["dim"])
    text.append("  /help 命令  ·  ? 快捷键  ·  ctrl+p 命令面板", style=colors["dim"])
    return text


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
    """顶栏：左品牌，右环境。一秒刷一次时钟，别让用户以为界面卡了。"""

    can_focus = False
    DEFAULT_CSS = """
    BrandBar {
        /* 两行内容 + 1 行下边框：写 2 会被边框吃掉一行，第二行环境信息永远看不见 */
        height: 3;
        padding: 0 1;
        background: $panel;
        border-bottom: solid $primary 30%;
    }
    """

    def on_mount(self) -> None:
        self.set_interval(1.0, self.refresh)

    def render(self) -> Text:
        colors = MIST_DARK
        provider = os.getenv("AI_PROVIDER", "deepseek") or "deepseek"
        cwd = shorten_home(os.getcwd())
        if len(cwd) > 26:
            # 深目录只留尾巴：状态栏是环境提示，不是路径浏览器
            cwd = "…" + cwd[-25:]
        right = f"{provider}  ·  {cwd}  ·  {fmt_clock()}"
        text = Text(no_wrap=True, overflow="ellipsis")
        text.append("▌ ", style=colors["primary"])
        text.append(BRAND, style=f"bold {colors['accent']}")
        text.append(f"  {VERSION}", style=colors["dim"])
        width = self.size.width or (self.app.size.width if self.app else 0) or 100
        # 全部按显示列算：中文占两列，用 len() 会让第二行溢出，右侧环境信息被 ellipsis 吃掉。
        # 再留 4 列余量（左右 padding 各 1 + 两端呼吸），否则「刚好等于宽度」也会被裁。
        pad = width - 4 - cell_len(TAGLINE) - cell_len(right)
        text.append("\n")
        text.append("  " + TAGLINE, style=colors["muted"])
        # 第二行右侧放环境信息；宽度不够就只显示左侧，宁可缺信息也不要错位
        if pad > 3:
            text.append(" " * pad, style="")
            text.append(right, style=colors["dim"])
        return text


SPARK_WIDTH = 12


class StatusLine(Static):
    """底部一行：状态点、命令数、最近耗时、耗时曲线、内存、快捷键提示。"""

    can_focus = False
    DEFAULT_CSS = """
    StatusLine {
        dock: bottom;
        height: 1;
        padding: 0 1;
        background: $panel;
        color: $text-muted;
    }
    """

    def __init__(self, stats: SessionStats) -> None:
        super().__init__()
        self.stats = stats

    def on_mount(self) -> None:
        self.set_interval(0.5, self.refresh)

    def render(self) -> Text:
        colors = MIST_DARK
        busy = self.stats.status not in ("就绪", "")
        dot_color = colors["warning"] if busy else colors["success"]
        text = Text(no_wrap=True, overflow="ellipsis")
        text.append(" ● ", style=dot_color)
        text.append(self.stats.status, style=colors["foreground"] if busy else colors["muted"])
        text.append("   ", style="")
        text.append(f"⌘ {self.stats.commands}", style=colors["muted"])
        text.append("   ", style="")
        text.append(f"⏱ {fmt_ms(self.stats.last)}", style=colors["muted"])

        # 一两个样本画出来只是两个点，看着像乱码；够 4 个再当曲线用
        line = (
            sparkline(self.stats.durations, width=SPARK_WIDTH) if self.stats.commands >= 4 else ""
        )
        if line:
            # 样本不足 12 个时左补空格，右边的内存条才不会忽左忽右地跳
            text.append("   " + " " * (SPARK_WIDTH - cell_len(line)), style="")
            text.append(line, style=colors["primary"])

        usage = memory_ratio()
        if usage is not None:
            text.append("   ", style="")
            text.append(segment_bar(usage, width=10), style=colors[heat(usage)])
            text.append(f" {usage * 100:.0f}%", style=colors["dim"])

        text.append("   ", style="")
        text.append(f"视图 {self.stats.view}", style=colors["dim"])
        text.append("   ", style="")
        text.append("? 快捷键", style=colors["dim"])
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
        background: $background 60%;
    }
    #shortcuts-card {
        width: 68;
        height: auto;
        padding: 1 2;
        background: $panel;
        border: round $primary;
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
                ("esc", "关闭浮层 / 取消补全"),
            ],
        ),
        (
            "全局",
            [
                ("?", "这张表"),
                ("f1", "这张表（备用键）"),
                ("ctrl+p", "命令面板"),
                ("ctrl+q", "退出 Butler"),
            ],
        ),
        (
            "命令",
            [
                ("/help", "命令分类总览"),
                ("/howto", "用一句话找命令"),
            ],
        ),
    ]

    def compose(self) -> ComposeResult:
        colors = MIST_DARK
        body = Text()
        for index, (group, rows) in enumerate(self.GROUPS):
            if index:
                body.append("\n")
            body.append(f"  {group}\n", style=f"bold {colors['primary']}")
            body.append("  " + "─" * 54 + "\n", style=colors["dim"])
            for key, desc in rows:
                # 键位用方括号包住、列宽固定：终端里成片底色会连成一条，反而看不清「一个个键」
                cap = f"[{key}]"
                body.append("  ")
                body.append(cap, style=colors["dim"])
                body.append(" " * max(1, CAP_WIDTH - cell_len(cap)), style="")
                body.append(f"{desc}\n", style=colors["foreground"])
        with Vertical(id="shortcuts-card"):
            yield Static(_title("快捷键"), classes="card-title")
            yield Static(body)
            yield Static(Text("  esc 或 ? 关闭", style=colors["dim"]))


def _title(text: str) -> Text:
    colors = MIST_DARK
    line = Text()
    line.append("▌ ", style=colors["primary"])
    line.append(text, style=f"bold {colors['accent']}")
    return line
