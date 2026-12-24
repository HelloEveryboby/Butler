"""坐标换算：把「模型在截图上看到的点」还原成「屏幕上的点」。

L1 只保证动作发生了，L2 要保证点得准。这里解决最容易出错的一环：坐标。

为什么不用 Anthropic 那套固定缩放表（``scale_coordinates`` + ``MAX_SCALING_TARGETS``）：

- 它只在屏幕宽高比刚好匹配某个预设分辨率时才生效，否则直接不缩放
- 它假设「截图尺寸 = 逻辑尺寸 × 固定因子」，一旦系统缩放是 125%、150%，
  或者模型看到的截图被压到别的尺寸，换算就会系统性偏移
- 多显示器、窗口内截图完全没有覆盖

这里的做法更笨但更稳：**永远用这张截图的实际像素尺寸去除屏幕的逻辑尺寸**，
比例是多少就按多少算。截图怎么缩的、屏幕 DPR 是多少，都不需要知道。

另一个必须处理的现实问题：模型给坐标经常轻微越界（截图 1000 宽给 x=1001）。
越界直接抛错会让整个任务断掉，所以统一钳到边缘，并在返回里说明钳过。
"""

from __future__ import annotations

import io
from dataclasses import dataclass


@dataclass(frozen=True)
class Display:
    """屏幕的逻辑尺寸（pyautogui 点坐标用的就是这套）。"""

    width: int
    height: int

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"逻辑尺寸必须为正: {self.width}x{self.height}")


@dataclass(frozen=True)
class Shot:
    """一张截图的像素尺寸，以及它对应的屏幕。"""

    width: int
    height: int
    display: Display

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError(f"截图尺寸必须为正: {self.width}x{self.height}")

    @property
    def scale_x(self) -> float:
        """截图横向压缩比：截图 1 像素代表多少逻辑像素。"""
        return self.display.width / self.width

    @property
    def scale_y(self) -> float:
        return self.display.height / self.height

    @property
    def is_identity(self) -> bool:
        return self.width == self.display.width and self.height == self.display.height


def shot_size(png: bytes) -> tuple[int, int]:
    """从 PNG 字节读出像素尺寸。"""
    from PIL import Image

    with Image.open(io.BytesIO(png)) as img:
        return img.size


def make_shot(png: bytes, display: Display) -> Shot:
    w, h = shot_size(png)
    return Shot(width=w, height=h, display=display)


def clamp_to(display: Display, x: float, y: float) -> tuple[int, int, bool]:
    """把坐标钳进屏幕范围，返回 (x, y, 是否被钳过)。"""
    max_x = display.width - 1
    max_y = display.height - 1

    clamped = False
    ix, iy = round(x), round(y)
    if ix < 0:
        ix, clamped = 0, True
    elif ix > max_x:
        ix, clamped = max_x, True
    if iy < 0:
        iy, clamped = 0, True
    elif iy > max_y:
        iy, clamped = max_y, True

    return ix, iy, clamped


def to_screen(shot: Shot, x: float, y: float) -> tuple[int, int, bool]:
    """截图坐标 → 屏幕逻辑坐标。

    返回 (x, y, 是否做过钳制)。越界不抛错：把点钳到边缘，让上层决定要不要
    把这当成一次可疑操作。
    """
    sx = x * shot.scale_x
    sy = y * shot.scale_y
    return clamp_to(shot.display, sx, sy)


def to_shot(shot: Shot, x: float, y: float) -> tuple[int, int]:
    """屏幕逻辑坐标 → 截图坐标，用于把「屏幕上的区域」映射回截图去比对。"""
    sx = x / shot.scale_x
    sy = y / shot.scale_y
    ix = min(max(round(sx), 0), shot.width - 1)
    iy = min(max(round(sy), 0), shot.height - 1)
    return ix, iy


def region_to_shot(shot: Shot, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """把屏幕坐标里的矩形 (left, top, right, bottom) 换到截图坐标。"""
    left, top = to_shot(shot, box[0], box[1])
    right, bottom = to_shot(shot, box[2], box[3])
    return left, top, max(right, left + 1), max(bottom, top + 1)
