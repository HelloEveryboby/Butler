"""L2「点得准」的契约测试：坐标、时序、断言。

L1 保证动作发生了，L2 保证动作落在对的地方、并且等到了能判断的时刻。
三块都是纯逻辑，可以用假时钟和假截图完整覆盖，不需要真桌面。
"""

from __future__ import annotations

import io

import pytest

from butler.core.agent_runtime import screen_tools
from butler.core.agent_runtime.coords import (
    Display,
    Shot,
    clamp_to,
    make_shot,
    region_to_shot,
    to_screen,
)
from butler.core.agent_runtime.timing import wait_for_change, wait_until_stable
from butler.core.agent_runtime.verify import check_changed, check_region_changed


def _png(color: tuple[int, int, int], size: tuple[int, int] = (80, 60)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class _FakeComputer:
    width = 1920
    height = 1080

    def __init__(self):
        self.calls: list[dict] = []

    async def __call__(self, **kwargs):
        self.calls.append(kwargs)

        class _R:
            base64_image = None
            output = "(0, 0)"

        return _R()


# --------------------------------------------------------------------------
# 坐标层
# --------------------------------------------------------------------------


def test_identity_when_shot_matches_display():
    shot = Shot(width=1920, height=1080, display=Display(1920, 1080))
    assert shot.is_identity
    assert to_screen(shot, 100, 200)[:2] == (100, 200)


def test_hi_dpi_scale_halves_coordinates():
    """截图 1920x1080 对屏幕 3840x2160（2 倍），模型给 (960, 540) 应落到屏幕中心。"""
    shot = Shot(width=1920, height=1080, display=Display(3840, 2160))
    assert shot.scale_x == pytest.approx(2.0)
    assert to_screen(shot, 960, 540)[:2] == (1920, 1080)


def test_fractional_scale():
    """125% 缩放：截图 1536 对屏幕 1920，比例是 1.25 而不是整数。"""
    shot = Shot(width=1536, height=864, display=Display(1920, 1080))
    assert to_screen(shot, 100, 100)[:2] == (125, 125)


def test_out_of_range_is_clamped_not_raised():
    """模型经常给轻微越界坐标，钳到边缘而不是抛错把任务打断。"""
    display = Display(1920, 1080)
    assert clamp_to(display, -50, -1) == (0, 0, True)
    assert clamp_to(display, 9999, 9999) == (1919, 1079, True)
    assert clamp_to(display, 100, 100) == (100, 100, False)


def test_region_maps_back_to_shot():
    shot = Shot(width=1920, height=1080, display=Display(3840, 2160))
    # 屏幕 (1920,1080)-(2880,1620) 对应截图 (960,540)-(1440,810)
    assert region_to_shot(shot, (1920, 1080, 2880, 1620)) == (960, 540, 1440, 810)


def test_shot_rejects_zero_size():
    with pytest.raises(ValueError):
        Shot(width=0, height=10, display=Display(100, 100))
    with pytest.raises(ValueError):
        Display(width=0, height=0)


def test_make_shot_reads_real_png():
    shot = make_shot(_png((0, 0, 0), (160, 120)), Display(320, 240))
    assert (shot.width, shot.height) == (160, 120)
    assert shot.scale_x == pytest.approx(2.0)


# --------------------------------------------------------------------------
# 时序层
# --------------------------------------------------------------------------


class _FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def test_wait_until_stable_when_frames_stop_changing():
    clock = _FakeClock()
    frames = [_png((0, 0, 0)), _png((0, 0, 0)), _png((0, 0, 0))]
    it = iter(frames)

    result = wait_until_stable(
        lambda: next(it, frames[-1]),
        timeout=5.0,
        interval=0.1,
        settle_frames=2,
        sleep=clock.sleep,
        clock=clock,
    )
    assert result.stable is True
    assert result.samples >= 2


def test_wait_until_stable_times_out_on_constant_change():
    """画面一直在变（比如加载动画）时要如实返回「没稳定」，而不是假装等到。"""
    clock = _FakeClock()
    colors = [(0, 0, 0), (255, 255, 255), (0, 0, 0), (255, 255, 255), (128, 128, 128)]
    i = {"n": 0}

    def grab():
        c = colors[i["n"] % len(colors)]
        i["n"] += 1
        return _png(c)

    result = wait_until_stable(grab, timeout=1.0, interval=0.1, sleep=clock.sleep, clock=clock)
    assert result.stable is False
    assert "未稳定" in result.describe()


def test_wait_for_change_detects_transition():
    clock = _FakeClock()
    blank, filled = _png((0, 0, 0)), _png((255, 255, 255))
    seq = [blank, blank, filled]
    it = iter(seq)

    changed, diff, _frame, waited = wait_for_change(
        lambda: next(it, filled), blank, timeout=3.0, interval=0.1, sleep=clock.sleep, clock=clock
    )
    assert changed is True
    assert diff is not None and diff > 0.5
    assert waited == pytest.approx(0.2)


def test_wait_for_change_reports_no_change():
    clock = _FakeClock()
    same = _png((10, 10, 10))
    changed, diff, _frame, _waited = wait_for_change(
        lambda: same, same, timeout=0.5, interval=0.1, sleep=clock.sleep, clock=clock
    )
    assert changed is False
    assert diff == pytest.approx(0.0)


# --------------------------------------------------------------------------
# 断言层
# --------------------------------------------------------------------------


def test_check_changed_passes_on_different_frames():
    assert check_changed(_png((0, 0, 0)), _png((255, 255, 255))).passed is True
    assert check_changed(_png((7, 7, 7)), _png((7, 7, 7))).passed is False


def test_check_changed_without_frames_is_not_a_pass():
    """缺图不能算通过——「判断不了」和「通过」是两件事。"""
    assert check_changed(None, _png((0, 0, 0))).passed is False


def test_region_check_isolates_local_change():
    """整屏只有左上角变了：全屏判定变化，右下角区域判定没变。"""
    from PIL import Image

    base = Image.new("RGB", (200, 200), (30, 30, 30))
    after = base.copy()
    for x in range(0, 40):
        for y in range(0, 40):
            after.putpixel((x, y), (250, 250, 250))

    b, a = io.BytesIO(), io.BytesIO()
    base.save(b, format="PNG")
    after.save(a, format="PNG")
    before_png, after_png = b.getvalue(), a.getvalue()

    assert check_changed(before_png, after_png).passed is True
    assert check_region_changed(before_png, after_png, (0, 0, 40, 40)).passed is True
    assert check_region_changed(before_png, after_png, (120, 120, 200, 200)).passed is False


def test_region_check_rejects_bad_box():
    png = _png((0, 0, 0))
    assert check_region_changed(png, png, (10, 10, 5, 5)).passed is False


# --------------------------------------------------------------------------
# 集成：坐标来源与等待接到工具上
# --------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_state():
    screen_tools.reset_screen_state()
    yield
    screen_tools.reset_screen_state()


def _install(monkeypatch, tool, shots=None):
    monkeypatch.setattr(screen_tools, "_computer", tool, raising=False)
    monkeypatch.setattr(screen_tools, "_computer_error", None, raising=False)
    if shots is not None:
        queue = list(shots)
        monkeypatch.setattr(screen_tools, "_raw_shot", lambda: queue.pop(0) if queue else None)


def test_click_converts_shot_coords_to_screen(monkeypatch):
    """模型按它看见的那张图给坐标时，必须换回屏幕坐标再点。

    截屏给模型前会限宽到 1280，模型看见 1280×720，而屏幕是 3840×2160。
    模型给图中心 (640, 360)，落点必须是屏幕中心 (1920, 1080)。
    """
    tool = _FakeComputer()
    tool.width, tool.height = 3840, 2160
    _install(monkeypatch, tool)

    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: _png((0, 0, 0), (1920, 1080)))
    shot_result = screen_tools._screenshot({})
    assert (shot_result["metadata"]["shot_width"], shot_result["metadata"]["shot_height"]) == (
        1280,
        720,
    )

    screen_tools._click({"x": 640, "y": 360, "coords_from": "shot", "settle": False})

    assert tool.calls[0]["coordinate"] == (1920, 1080)


def test_click_without_reference_shot_refuses(monkeypatch):
    """声明是截图坐标但还没截过图，要明确拒绝，不能猜。"""
    tool = _FakeComputer()
    _install(monkeypatch, tool)

    result = screen_tools._click({"x": 10, "y": 10, "coords_from": "shot"})
    assert result["success"] is False
    assert "screen_screenshot" in result["content"]
    assert tool.calls == []


def test_click_clamps_and_says_so(monkeypatch):
    tool = _FakeComputer()
    _install(monkeypatch, tool, shots=[None, None])

    result = screen_tools._click({"x": 99999, "y": 99999, "settle": False})
    assert result["metadata"]["clamped"] is True
    assert "钳到屏幕边缘" in result["content"]
    assert tool.calls[0]["coordinate"] == (1919, 1079)


def test_click_waits_for_stability_by_default(monkeypatch):
    """默认要等界面稳定，返回里要带稳定结论，而不是立刻比对了事。"""
    tool = _FakeComputer()
    _install(monkeypatch, tool)

    stable_frame = _png((0, 0, 0), (1920, 1080))
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: stable_frame)

    result = screen_tools._click({"x": 10, "y": 10})
    assert result["success"] is True
    assert result["metadata"]["stable"] is True
    assert "界面已稳定" in result["content"]


def test_wait_tool_requires_baseline_for_change_mode(monkeypatch):
    tool = _FakeComputer()
    _install(monkeypatch, tool)

    result = screen_tools._wait({"mode": "change"})
    assert result["success"] is False
    assert "screen_screenshot" in result["content"]


def test_check_region_requires_baseline(monkeypatch):
    tool = _FakeComputer()
    _install(monkeypatch, tool)

    result = screen_tools._check_region({"box": [0, 0, 10, 10]})
    assert result["success"] is False
    assert "基准截图" in result["content"]


def test_check_region_reports_local_vs_global(monkeypatch):
    """整屏在变但目标区域没动时，要给出「大概率点空了」的判断。"""
    from PIL import Image

    tool = _FakeComputer()
    _install(monkeypatch, tool)

    base = Image.new("RGB", (100, 100), (20, 20, 20))
    after = base.copy()
    for x in range(80, 100):
        for y in range(80, 100):
            after.putpixel((x, y), (240, 240, 240))
    b, a = io.BytesIO(), io.BytesIO()
    base.save(b, format="PNG")
    after.save(a, format="PNG")

    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: b.getvalue())
    screen_tools._screenshot({})
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: a.getvalue())

    result = screen_tools._check_region({"box": [0, 0, 40, 40]})
    assert result["success"] is True
    assert result["metadata"]["passed"] is False
    assert "点空" in result["content"]
