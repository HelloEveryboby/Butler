"""TUI 可交互控件：进度条式滑块。

语速这类「在一段范围里连续取值」的设置，用输入框敲数字不好调，也看不出当前位置。
这里做成终端里的进度条滑块：

    语速  ▓▓▓▓▓▓▓▓▓▓░░░░░░  1.15x

- 聚焦后 ←/→ 按步进调（语速是 0.05），PgUp/PgDn 跨五步，Home/End 到两端；
- 鼠标点进度条哪一格就跳到哪一格；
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
    MIN_RATE,
    RATE_STEP,
    rate_from_ratio,
    rate_ratio,
)
from butler.tui.design import MIST_DARK


class RateSlider(Static, can_focus=True):
    """进度条式语速滑块：``语速  ▓▓▓▓▓░░░░░░░  1.00x``。"""

    DEFAULT_CSS = """
    RateSlider {
        height: 1;
        width: auto;
        padding: 0;
        border: none;
        background: transparent;
    }
    """

    TRACK_WIDTH = 16

    class Changed(Message):
        """用户改了滑块的值（键盘或鼠标）。"""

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
        maximum: float = 2.0,
        step: float = RATE_STEP,
        track_width: int = TRACK_WIDTH,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self.label = label
        self.unit = unit
        self.minimum = float(minimum)
        self.maximum = float(maximum)
        self.step = float(step)
        self.track_width = max(2, int(track_width))
        self._value = self._snap(value)

    # ── 取值 ────────────────────────────────────────────────

    @property
    def value(self) -> float:
        return self._value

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
        return round(snapped, 2)

    def _ratio(self) -> float:
        span = self.maximum - self.minimum
        if span <= 0:
            return 0.0
        # 语速用共享的 rate_ratio（与朗读/配置同一口径）；其它范围按同式换算
        if self.minimum == MIN_RATE and self.maximum == 2.0:
            return rate_ratio(self._value)
        return max(0.0, min(1.0, (self._value - self.minimum) / span))

    def _from_ratio(self, ratio: float) -> float:
        if self.minimum == MIN_RATE and self.maximum == 2.0:
            return rate_from_ratio(ratio)
        return self._snap(self.minimum + max(0.0, min(1.0, ratio)) * (self.maximum - self.minimum))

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
        """按步进增减（正数变快、负数变慢）。"""
        return self.set_value(self._value + steps * self.step)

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
        text.append(
            f"  {self._value:.2f}{self.unit}",
            style=f"bold {colors['foreground']}" if focused else colors["foreground"],
        )
        return text

    # ── 交互 ────────────────────────────────────────────────

    def on_key(self, event: events.Key) -> None:
        key = event.key
        if key == "left":
            self.bump(-1)
        elif key == "right":
            self.bump(1)
        elif key == "pageup":
            self.bump(5)
        elif key == "pagedown":
            self.bump(-5)
        elif key == "home":
            self.set_value(self.minimum)
        elif key == "end":
            self.set_value(self.maximum)
        else:
            return
        event.stop()
        event.prevent_default()

    def on_click(self, event: events.Click) -> None:
        self.focus()
        cell = int(event.x) - self.track_start
        if 0 <= cell < self.track_width:
            ratio = cell / (self.track_width - 1)
            self.set_value(self._from_ratio(ratio))
        event.stop()
