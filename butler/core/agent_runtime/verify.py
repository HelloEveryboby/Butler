"""断言：把「我觉得点成功了」换成「有证据说明点成功了」。

断言比截图差异更进一步——它要回答一个可以用是/否回答的问题：

- 整屏有没有变化？
- **我关心的那块区域**有没有变化？（避免时钟跳动、光标闪烁把整体差异拉高，
  造成「以为界面变了」的假象）
- 画面稳定下来了吗？

区域断言是这里最有用的一条：点一个按钮，只有按钮附近会变；如果整屏差异很高但
按钮区域没动，那多半是别的东西在动，这一下大概率点空了。
"""

from __future__ import annotations

import io
from dataclasses import dataclass


@dataclass
class CheckResult:
    passed: bool
    reason: str
    detail: dict

    def __bool__(self) -> bool:
        return self.passed


def _load_l(png: bytes):
    from PIL import Image

    with Image.open(io.BytesIO(png)) as img:
        return img.convert("L")


def _ratio(a, b) -> float:
    pa, pb = a.tobytes(), b.tobytes()
    total = sum(abs(x - y) for x, y in zip(pa, pb, strict=False))
    return total / (len(pa) * 255)


def diff_ratio(before: bytes | None, after: bytes | None) -> float | None:
    """两张 PNG 的整体差异比例（0~1）。任一张拿不到就返回 None，表示「不知道」。"""
    if not before or not after:
        return None
    try:
        a = _load_l(before).resize((64, 64))
        b = _load_l(after).resize((64, 64))
    except Exception:  # noqa: BLE001 - 比对失败最多是「不知道」，不是错误
        return None
    return _ratio(a, b)


def check_changed(
    before: bytes | None, after: bytes | None, *, threshold: float = 0.004
) -> CheckResult:
    """整屏是否变化。"""
    if not before or not after:
        return CheckResult(False, "缺少截图，无法判断画面是否变化", {"diff_ratio": None})

    try:
        a = _load_l(before).resize((64, 64))
        b = _load_l(after).resize((64, 64))
    except Exception as exc:  # noqa: BLE001 - 图像坏了就是「判断不了」
        return CheckResult(False, f"截图无法解析：{type(exc).__name__}", {"diff_ratio": None})

    diff = _ratio(a, b)
    ok = diff > threshold
    return CheckResult(
        ok,
        f"整屏差异 {diff:.2%}，{'已变化' if ok else '未变化'}",
        {"diff_ratio": diff, "threshold": threshold},
    )


def check_region_changed(
    before: bytes | None,
    after: bytes | None,
    box: tuple[int, int, int, int],
    *,
    threshold: float = 0.004,
) -> CheckResult:
    """只比对指定区域是否变化。

    ``box`` 是截图坐标下的 (left, top, right, bottom)。
    """
    if not before or not after:
        return CheckResult(False, "缺少截图，无法判断区域是否变化", {"box": box})

    left, top, right, bottom = box
    if right <= left or bottom <= top:
        return CheckResult(False, f"区域无效：{box}", {"box": box})

    try:
        a = _load_l(before).crop((left, top, right, bottom))
        b = _load_l(after).crop((left, top, right, bottom))
        if a.size != b.size:
            b = b.resize(a.size)
        a, b = a.resize((48, 48)), b.resize((48, 48))
    except Exception as exc:  # noqa: BLE001
        return CheckResult(False, f"区域比对失败：{type(exc).__name__}", {"box": box})

    diff = _ratio(a, b)
    ok = diff > threshold
    return CheckResult(
        ok,
        f"区域 {box} 差异 {diff:.2%}，{'已变化' if ok else '未变化'}",
        {"box": box, "diff_ratio": diff, "threshold": threshold},
    )


def check_stable(result) -> CheckResult:
    """把 timing.StabilityResult 转成断言结果。"""
    stable = bool(getattr(result, "stable", False))
    return CheckResult(
        stable,
        getattr(result, "describe", lambda: "未知")(),
        {
            "waited": getattr(result, "waited", None),
            "samples": getattr(result, "samples", None),
            "last_diff": getattr(result, "last_diff", None),
        },
    )
