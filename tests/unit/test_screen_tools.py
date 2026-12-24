"""屏幕控制工具（L1）的契约测试。

这一层最容易出的问题不是「点不中」，而是「没点却报成功」。所以测试重点放在
「失败要如实报告」而不是「能跑通」：

- 没有图形环境时必须返回 success=False 并说明原因
- 动作确实被分发到了底层工具（不是空转）
- 动作前后画面是否变化要如实写进返回
"""

from __future__ import annotations

import base64
import io

import pytest

from butler.core.agent_runtime import screen_tools
from butler.core.agent_runtime.screen_tools import (
    _CHANGE_THRESHOLD,
    _diff_ratio,
    register_screen_tools,
)
from butler.core.agent_runtime.tool_registry import ToolRegistry
from butler.core.agent_runtime.types import PermissionLevel


class _FakeResult:
    """模拟 ComputerTool 返回的 ToolResult。"""

    def __init__(self, image: bytes | None = None, output: str | None = None):
        self.base64_image = base64.b64encode(image).decode() if image else None
        self.output = output


class _FakeComputer:
    """记录收到的调用，返回可控的截图。"""

    width = 1920
    height = 1080

    def __init__(self, responses: list[bytes | None] | None = None):
        self.calls: list[dict] = []
        self._responses = list(responses or [])

    async def __call__(self, **kwargs):
        self.calls.append(kwargs)
        image = self._responses.pop(0) if self._responses else None
        return _FakeResult(image=image, output="(10, 20)")


def _png(color: tuple[int, int, int], size: tuple[int, int] = (80, 60)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _clean_state():
    screen_tools.reset_screen_state()
    yield
    screen_tools.reset_screen_state()


def _install(monkeypatch, tool, shots: list[bytes | None] | None = None):
    """装一个假 ComputerTool，并固定动作前的截图序列。"""
    monkeypatch.setattr(screen_tools, "_computer", tool, raising=False)
    monkeypatch.setattr(screen_tools, "_computer_error", None, raising=False)
    if shots is not None:
        queue = list(shots)
        monkeypatch.setattr(screen_tools, "_raw_shot", lambda: queue.pop(0) if queue else None)


# --------------------------------------------------------------------------
# 1. 没有图形界面：必须明确失败
# --------------------------------------------------------------------------


def test_unavailable_screen_reports_failure(monkeypatch):
    """没有桌面时，所有屏幕工具都要 success=False，绝不能假装成功。"""
    monkeypatch.setattr(screen_tools, "_computer", None, raising=False)
    monkeypatch.setattr(
        screen_tools,
        "_computer_error",
        "屏幕控制不可用：XauthError: ~/.Xauthority 不存在",
        raising=False,
    )

    for handler, args in (
        (screen_tools._screenshot, {}),
        (screen_tools._click, {"x": 1, "y": 2}),
        (screen_tools._type_text, {"text": "hi"}),
        (screen_tools._press_key, {"key": "enter"}),
        (screen_tools._move, {"x": 1, "y": 2}),
        (screen_tools._cursor, {}),
    ):
        result = handler(args)
        assert result["success"] is False, f"{handler.__name__} 在无显示环境下报了成功"
        assert "屏幕控制不可用" in result["content"]


def test_registration_does_not_touch_display():
    """注册不能因为机器没桌面就失败——注册是纯声明，不碰 pyautogui。"""
    registry = ToolRegistry()
    register_screen_tools(registry)  # 不应抛异常
    assert len([n for n in registry.list_names() if n.startswith("screen_")]) == 9


def test_api_layer_no_longer_lies(monkeypatch):
    """api 层的 click/type 以前直接返回 success=True，现在必须转发真实实现。"""
    from butler.core.api import _handle_computer_feature

    monkeypatch.setattr(screen_tools, "_computer", None, raising=False)
    monkeypatch.setattr(screen_tools, "_computer_error", "屏幕控制不可用：没有桌面", raising=False)

    assert _handle_computer_feature("click", {"x": 5, "y": 5})["success"] is False
    assert _handle_computer_feature("type", {"text": "x"})["success"] is False
    assert _handle_computer_feature("test_gui", {})["success"] is False


# --------------------------------------------------------------------------
# 2. 动作真的分发到底层
# --------------------------------------------------------------------------


def test_click_dispatches_correct_action(monkeypatch):
    tool = _FakeComputer(responses=[_png((255, 255, 255))])
    _install(monkeypatch, tool, shots=[_png((0, 0, 0))])

    result = screen_tools._click({"x": 100, "y": 200, "settle": False})

    assert result["success"] is True
    assert tool.calls, "没有向底层工具发起任何调用"
    assert tool.calls[0]["action"] == "left_click"
    assert tool.calls[0]["coordinate"] == (100, 200)


@pytest.mark.parametrize(
    ("button", "expected"),
    [
        ("left", "left_click"),
        ("right", "right_click"),
        ("double", "double_click"),
        ("middle", "middle_click"),
    ],
)
def test_click_button_mapping(monkeypatch, button, expected):
    tool = _FakeComputer(responses=[None])
    _install(monkeypatch, tool, shots=[None])

    screen_tools._click({"x": 1, "y": 2, "button": button, "settle": False})
    assert tool.calls[0]["action"] == expected


def test_type_and_key_dispatch(monkeypatch):
    tool = _FakeComputer(responses=[None, None])
    _install(monkeypatch, tool, shots=[None, None])

    screen_tools._type_text({"text": "hello"})
    screen_tools._press_key({"key": "ctrl+c"})

    assert tool.calls[0]["action"] == "type"
    assert tool.calls[0]["text"] == "hello"
    assert tool.calls[1]["action"] == "key"
    assert tool.calls[1]["text"] == "ctrl+c"


def test_bad_arguments_rejected_before_touching_screen(monkeypatch):
    tool = _FakeComputer()
    _install(monkeypatch, tool)

    assert screen_tools._click({"x": "abc", "y": 2, "settle": False})["success"] is False
    assert (
        screen_tools._click({"x": 1, "y": 2, "button": "紫色", "settle": False})["success"] is False
    )
    assert screen_tools._type_text({"text": ""})["success"] is False
    assert tool.calls == [], "参数不合法时不应该动屏幕"


# --------------------------------------------------------------------------
# 3. 动作后的画面变化要如实报告
# --------------------------------------------------------------------------


def test_click_reports_visible_change(monkeypatch):
    tool = _FakeComputer(responses=[_png((255, 255, 255))])
    _install(monkeypatch, tool, shots=[_png((0, 0, 0))])

    result = screen_tools._click({"x": 10, "y": 10, "settle": False})
    assert result["metadata"]["changed"] is True
    assert "画面变化：是" in result["content"]


def test_click_reports_no_change(monkeypatch):
    """画面没变也要如实说，让模型自己决定下一步，而不是替它假设成功。"""
    same = _png((120, 120, 120))
    tool = _FakeComputer(responses=[same])
    _install(monkeypatch, tool, shots=[same])

    result = screen_tools._click({"x": 10, "y": 10, "settle": False})
    assert result["success"] is True  # 动作本身执行了
    assert result["metadata"]["changed"] is False  # 但界面没变
    assert "未检测到" in result["content"]


def test_diff_ratio_bounds():
    black, white = _png((0, 0, 0)), _png((255, 255, 255))
    assert _diff_ratio(black, black) == 0.0
    assert _diff_ratio(black, white) > 0.9
    assert _diff_ratio(None, black) is None
    assert _diff_ratio(black, None) is None
    assert _diff_ratio(b"not a png", black) is None


def test_equality_threshold_is_sane():
    """阈值必须大于 0，否则任何压缩噪声都会被当成「界面变了」。"""
    assert 0 < _CHANGE_THRESHOLD < 0.05


# --------------------------------------------------------------------------
# 4. 注册后的权限分级
# --------------------------------------------------------------------------


def test_permission_levels():
    registry = ToolRegistry()
    register_screen_tools(registry)

    read_only = {"screen_screenshot", "screen_cursor", "screen_wait", "screen_check_region"}
    for name in registry.list_names():
        executor = registry.get(name)
        level = executor.definition.permission_level
        if name in read_only:
            assert level == PermissionLevel.ALWAYS_ALLOW, f"{name} 是只读工具，不该要求确认"
        else:
            assert level == PermissionLevel.REQUIRE_CONFIRM, f"{name} 会改变屏幕状态，必须要求确认"
