"""时序：点完不能立刻截图，要等界面稳定。

L1 的做法是「动作前拍一张、动作后拍一张、算差异」。这在慢的应用上会误判：
点击后界面还在动画/加载，动作后立刻抓的那张可能跟动作前几乎一样，于是被报成
「画面没变化」，模型以为点空了，再点一次——重复提交就是这么来的。

L2 把「动作后」换成「等到画面连续几帧稳定」：以固定间隔采样，连续 N 帧差异都
低于阈值才算稳定。超时也算一个明确结果（``stable=False``），交给上层判断，
而不是无限等下去。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class StabilityResult:
    """等待界面稳定的结果。"""

    stable: bool
    waited: float
    samples: int
    last_diff: float | None = None
    last_frame: bytes | None = None
    notes: list[str] = field(default_factory=list)

    def describe(self) -> str:
        if self.stable:
            return f"界面已稳定（{self.waited:.2f}s，{self.samples} 次采样）"
        return f"界面在 {self.waited:.2f}s 内未稳定（{self.samples} 次采样，最后差异 {self.last_diff}）"


def _diff(a: bytes | None, b: bytes | None) -> float | None:
    if not a or not b:
        return None
    from .verify import diff_ratio

    return diff_ratio(a, b)


def wait_until_stable(
    grab: Callable[[], bytes | None],
    *,
    threshold: float = 0.004,
    timeout: float = 2.0,
    interval: float = 0.12,
    settle_frames: int = 2,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> StabilityResult:
    """反复采样，直到连续 ``settle_frames`` 帧差异都低于阈值。

    参数:
        grab: 抓一张截图的函数，返回 PNG 字节；拿不到返回 None
        threshold: 两帧差异低于这个值就算「没动」
        timeout: 总等待上限（秒）
        interval: 采样间隔（秒）
        settle_frames: 连续多少帧不动才算稳定
    """
    start = clock()
    frames: list[bytes | None] = [grab()]
    last_diff: float | None = None
    stable_streak = 0

    while True:
        elapsed = clock() - start
        if elapsed >= timeout:
            return StabilityResult(
                stable=False,
                waited=elapsed,
                samples=len(frames) - 1,
                last_diff=last_diff,
                last_frame=frames[-1],
            )

        sleep(interval)
        frames.append(grab())
        diff = _diff(frames[-2], frames[-1])
        last_diff = diff

        # 拿不到截图时不算「稳定」，但也不该无限等——交给 timeout 收口
        if diff is None:
            stable_streak = 0
            continue

        if diff <= threshold:
            stable_streak += 1
            if stable_streak >= settle_frames:
                return StabilityResult(
                    stable=True,
                    waited=clock() - start,
                    samples=len(frames) - 1,
                    last_diff=diff,
                    last_frame=frames[-1],
                )
        else:
            stable_streak = 0


def wait_for_change(
    grab: Callable[[], bytes | None],
    before: bytes | None,
    *,
    threshold: float = 0.004,
    timeout: float = 2.0,
    interval: float = 0.1,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[bool, float | None, bytes | None, float]:
    """等到画面相对 ``before`` 发生变化。

    返回 (是否变了, 差异比例, 最后一帧, 等待秒数)。用在「点了之后等一个加载动画」
    这类场景：变化出现得越早越好，不用等它稳定下来。
    """
    start = clock()
    frame = grab()
    diff = _diff(before, frame)

    while True:
        if diff is not None and diff > threshold:
            return True, diff, frame, clock() - start
        if clock() - start >= timeout:
            return False, diff, frame, clock() - start
        sleep(interval)
        frame = grab()
        diff = _diff(before, frame)
