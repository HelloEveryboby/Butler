"""TUI 可交互控件：进度条式滑块。

语速这类「在一段范围里连续取值」的设置，用输入框敲数字不好调，也看不出当前位置。
这里做成终端里的进度条滑块：

    语速  ▓▓▓▓▓▓▓▓▓▓░░░░░░  1.234x

- 聚焦后 ←/→ 按最小步进调（语速是 0.005），↑/↓（或 Shift+←/→）0.01，
  PgUp/PgDn 0.05，Home/End 到两端；显示保留三位小数；
- 鼠标点进度条哪一格就跳到哪一格，按住拖动可以一路滑过去；
- 回车进入键盘输入，直接敲出精确值（如 1.234）再回车确认，Esc 取消；
- 值变了发 ``Changed`` 消息，由页面决定怎么保存、怎么生效。
"""

from __future__ import annotations

from typing import Any

from rich.cells import cell_len
from rich.text import Text
from textual import events
from textual.message import Message
from textual.widgets import Static

from butler.core.reading.rate import (
    MAX_RATE,
    MIN_RATE,
    RATE_DECIMALS,
    RATE_STEP,
    rate_from_ratio,
    rate_ratio,
)
from butler.tui.design import MIST_DARK


class RateSlider(Static, can_focus=True):
    """进度条式语速滑块：``语速  ▓▓▓▓▓░░░░░░░  1.000x``。"""

    DEFAULT_CSS = """
    RateSlider {
        height: 1;
        width: auto;
        padding: 0;
        border: none;
        background: transparent;
    }
    """

    TRACK_WIDTH = 24
    # 大步/小步的倍数（相对最小步进 step；语速 0.005 时即 0.01 / 0.05）
    COARSE_STEPS = 2  # ↑/↓ 或 Shift+←/→
    PAGE_STEPS = 10  # PgUp/PgDn

    class Changed(Message):
        """用户改了滑块的值（键盘、鼠标或回车输入）。"""

        ALLOW_SELECTOR_MATCH = {"slider"}

        def __init__(self, slider: RateSlider, value: float) -> None:
            super().__init__()
            self.slider = slider
            self.value = value

        @property
        def control(self) -> RateSlider:
            return self.slider

    def __init__(
        self,
        value: float = 1.0,
        *,
        label: str = "语速",
        unit: str = "x",
        minimum: float = MIN_RATE,
        maximum: float = MAX_RATE,
        step: float = RATE_STEP,
        decimals: int = RATE_DECIMALS,
        track_width: int = TRACK_WIDTH,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self.label = label
        self.unit = unit
        self.minimum = float(minimum)
        self.maximum = float(maximum)
        self.step = float(step)
        self.decimals = int(decimals)
        self.track_width = max(2, int(track_width))
        self._value = self._snap(value)
        self._dragging = False
        self._edit_buffer: str | None = None
        # 刚按回车时预填的是当前值，直接敲数字就整段替换（不用先删干净）
        self._edit_fresh = False

    # ── 取值 ────────────────────────────────────────────────

    @property
    def value(self) -> float:
        return self._value

    @property
    def editing(self) -> bool:
        """是否正在回车输入状态。"""
        return self._edit_buffer is not None

    @property
    def track_start(self) -> int:
        """进度条第一个格子在控件里的列号（标签 + 两个空格）。"""
        return cell_len(f"{self.label}  ")

    def _snap(self, value: Any) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = self.minimum
        number = max(self.minimum, min(self.maximum, number))
        steps = round((number - self.minimum) / self.step)
        snapped = self.minimum + steps * self.step
        snapped = max(self.minimum, min(self.maximum, snapped))
        return round(snapped, self.decimals)

    def _ratio(self) -> float:
        span = self.maximum - self.minimum
        if span <= 0:
            return 0.0
        # 语速用共享的 rate_ratio（与朗读/配置同一口径）；其它范围按同式换算
        if self.minimum == MIN_RATE and self.maximum == MAX_RATE and self.step == RATE_STEP:
            return rate_ratio(self._value)
        return max(0.0, min(1.0, (self._value - self.minimum) / span))

    def _from_ratio(self, ratio: float) -> float:
        if self.minimum == MIN_RATE and self.maximum == MAX_RATE and self.step == RATE_STEP:
            return rate_from_ratio(ratio)
        span = self.maximum - self.minimum
        return self._snap(self.minimum + max(0.0, min(1.0, ratio)) * span)

    def set_value(self, value: float, *, notify: bool = True) -> float:
        """设置值并重绘；值真的变了且 notify=True 时发 Changed。"""
        snapped = self._snap(value)
        if snapped == self._value:
            return self._value
        self._value = snapped
        self.refresh()
        if notify:
            self.post_message(self.Changed(self, snapped))
        return self._value

    def bump(self, steps: int) -> float:
        """按最小步进的倍数增减（正数变快、负数变慢）。"""
        return self.set_value(self._value + steps * self.step)

    # ── 回车直接输入 ────────────────────────────────────────

    def begin_edit(self) -> bool:
        """进入键盘输入状态，预填当前值（三位小数）。"""
        if self._edit_buffer is not None:
            return False
        self._edit_buffer = f"{self._value:.{self.decimals}f}"
        self._edit_fresh = True
        self.refresh()
        return True

    def cancel_edit(self) -> None:
        if self._edit_buffer is None:
            return
        self._edit_buffer = None
        self._edit_fresh = False
        self.refresh()

    def commit_edit(self) -> float:
        """把输入的数字收成合法语速；输错了就保持原值。"""
        if self._edit_buffer is None:
            return self._value
        buffer = self._edit_buffer.strip()
        self._edit_buffer = None
        self._edit_fresh = False
        try:
            typed = float(buffer)
        except ValueError:
            self.refresh()
            return self._value
        self.set_value(typed)
        self.refresh()
        return self._value

    def _on_edit_key(self, event: events.Key) -> None:
        if self._edit_fresh and event.character and (event.character.isdigit() or event.character == "."):
            # 预填值整段选中：第一下敲数字/小数点直接替换掉它
            self._edit_buffer = ""
            self._edit_fresh = False
        buffer = self._edit_buffer or ""
        if event.key == "escape":
            self.cancel_edit()
        elif event.key == "enter":
            self.commit_edit()
        elif event.key == "backspace":
            self._edit_fresh = False
            self._edit_buffer = buffer[:-1]
            self.refresh()
        else:
            char = event.character
            if char and (char.isdigit() or char == "."):
                if len(buffer) < 6:
                    if char == ".":
                        if "." not in buffer:
                            self._edit_buffer = (buffer or "0") + "."
                    elif "." in buffer:
                        if len(buffer.split(".", 1)[1]) < self.decimals:
                            self._edit_buffer = buffer + char
                    else:
                        # 整数部分最多 3 位（上限 2.000 够用）
                        self._edit_buffer = (buffer + char)[:3]
                self.refresh()
            # 编辑状态下所有按键都吞掉，别漏给全局快捷键
        event.stop()
        event.prevent_default()

    # ── 渲染 ────────────────────────────────────────────────

    def _used_cells(self) -> int:
        ratio = self._ratio()
        # 最少亮一格、最多亮满：光标所在的格子就是「已填充到哪」
        return 1 + int(round(ratio * (self.track_width - 1)))

    def render(self) -> Text:
        colors = MIST_DARK
        focused = self.has_focus
        text = Text(no_wrap=True, overflow="ellipsis")
        text.append(
            f"{self.label}  ",
            style=f"bold {colors['primary']}" if focused else colors["muted"],
        )
        used = self._used_cells()
        text.append(
            "▓" * used,
            style=f"bold {colors['primary']}" if focused else colors["primary"],
        )
        text.append("░" * (self.track_width - used), style=colors["dim"])
        if self._edit_buffer is not None:
            text.append(f"  [{self._edit_buffer}▏]", style=f"bold {colors['primary']}")
            text.append("  ⏎确认·Esc取消", style=colors["muted"])
            return text
        text.append(
            f"  {self._value:.{self.decimals}f}{self.unit}",
            style=f"bold {colors['foreground']}" if focused else colors["foreground"],
        )
        return text

    # ── 键盘交互 ────────────────────────────────────────────

    def on_key(self, event: events.Key) -> None:
        if self._edit_buffer is not None:
            self._on_edit_key(event)
            return
        key = event.key
        if key == "enter":
            self.begin_edit()
        elif key == "left":
            self.bump(-1)
        elif key == "right":
            self.bump(1)
        elif key in ("up", "shift+right"):
            self.bump(self.COARSE_STEPS)
        elif key in ("down", "shift+left"):
            self.bump(-self.COARSE_STEPS)
        elif key == "pageup":
            self.bump(self.PAGE_STEPS)
        elif key == "pagedown":
            self.bump(-self.PAGE_STEPS)
        elif key == "home":
            self.set_value(self.minimum)
        elif key == "end":
            self.set_value(self.maximum)
        else:
            return
        event.stop()
        event.prevent_default()

    # ── 鼠标：点击定位 + 按住拖动 ────────────────────────────

    def _rate_from_x(self, x: float, *, clamp: bool) -> float | None:
        cell = int(x) - self.track_start
        if cell < 0 or cell >= self.track_width:
            if not clamp:
                return None
            cell = max(0, min(self.track_width - 1, cell))
        ratio = cell / (self.track_width - 1)
        return self._from_ratio(ratio)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button != 1:
            return
        rate = self._rate_from_x(event.x, clamp=False)
        if rate is None:
            return
        self.cancel_edit()
        self.focus()
        self._dragging = True
        self.capture_mouse()
        self.set_value(rate)
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if not self._dragging:
            return
        rate = self._rate_from_x(event.x, clamp=True)
        if rate is not None:
            self.set_value(rate)
        event.stop()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if not self._dragging:
            return
        rate = self._rate_from_x(event.x, clamp=True)
        if rate is not None:
            self.set_value(rate)
        self._dragging = False
        self.release_mouse()
        event.stop()

    def on_click(self, event: events.Click) -> None:
        self.focus()
        rate = self._rate_from_x(event.x, clamp=False)
        if rate is not None:
            self.set_value(rate)
        event.stop()
