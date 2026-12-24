"""L4 的契约测试：边说边点，以及大小模型分流。

L3 让模型看得见屏幕，L4 解决两件工程上的事：

1. **边说边点**——动手的同时把「我在干什么」说出去，但不能因为说而拖慢或搞坏动作；
2. **大小模型分流**——「看一眼这是哪个按钮」用便宜的小模型，「连续五步完成任务」
   才用大模型。分流必须靠配置而不是写死型号，没配的时候要安全回落。
"""

from __future__ import annotations

import threading
import time

import pytest

from butler.core.agent_runtime import screen_narrate, screen_tools
from butler.core.agent_runtime.subagent_manager import SubagentManager, _resolve_model
from butler.core.agent_runtime.tool_registry import ToolRegistry

from .test_screen_l2 import _FakeComputer, _install, _png


@pytest.fixture(autouse=True)
def _reset():
    screen_tools.reset_screen_state()
    screen_narrate.set_narrator(None)
    yield
    screen_narrate.set_narrator(None)
    screen_tools.reset_screen_state()


# --------------------------------------------------------------------------
# 说什么
# --------------------------------------------------------------------------


def test_describe_click_in_plain_words():
    said = screen_narrate.describe_action("click", {"x": 640, "y": 360, "button": "left"})
    assert "左键" in said and "640" in said and "360" in said


def test_describe_double_click():
    assert "双击" in screen_narrate.describe_action("click", {"x": 1, "y": 2, "button": "double"})


def test_describe_type_truncates_long_text():
    said = screen_narrate.describe_action("type", {"text": "x" * 200})
    assert len(said) < 60, "播报要能一口气念完，长文本必须截断"
    assert "…" in said


def test_quiet_actions_are_not_narrated():
    """截屏、等待、读坐标属于「看一眼」，念出来只是噪音。"""
    for action in ("screenshot", "cursor", "wait", "check_region"):
        assert screen_narrate.is_chatty(action) is False
    for action in ("click", "type", "key", "drag"):
        assert screen_narrate.is_chatty(action) is True


def test_result_phrase_reports_failure_truthfully():
    said = screen_narrate.describe_result(
        "click", {"success": False, "content": "点击失败：超时。"}
    )
    assert "没做成" in said and "超时" in said


def test_result_phrase_flags_missed_click():
    """「画面没变化」要说成可能点空了，不能让用户以为成功了。"""
    assert "点空" in screen_narrate.describe_result(
        "click", {"success": True, "metadata": {"changed": False}}
    )
    assert "反应" in screen_narrate.describe_result(
        "click", {"success": True, "metadata": {"changed": True}}
    )


# --------------------------------------------------------------------------
# 怎么说不拖累动作
# --------------------------------------------------------------------------


def test_say_without_narrator_is_silent_noop():
    assert screen_narrate.say("随便说一句") is False


def test_say_queues_text():
    heard: list[str] = []
    done = threading.Event()

    def sink(text: str) -> None:
        heard.append(text)
        done.set()

    screen_narrate.set_narrator(sink)
    assert screen_narrate.say("你好") is True
    assert done.wait(2.0)
    assert heard == ["你好"]


def test_narrator_exception_does_not_escape():
    def boom(text: str) -> None:
        raise RuntimeError("扬声器坏了")

    screen_narrate.set_narrator(boom)
    screen_narrate.say("试一下")
    time.sleep(0.1)  # 异常发生在工作线程里，主线程不该被带崩


def test_slow_narrator_does_not_block_the_action(monkeypatch):
    """播报要合成音频，动辄几百毫秒；动作不能等它。"""
    _install(monkeypatch, _FakeComputer())
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: _png((0, 0, 0), (800, 600)))

    def slow(text: str) -> None:
        time.sleep(0.6)

    screen_narrate.set_narrator(slow)
    registry = ToolRegistry()
    screen_tools.register_screen_tools(registry)

    start = time.monotonic()
    registry.execute("screen_click", {"x": 10, "y": 10, "settle": False})
    elapsed = time.monotonic() - start
    assert elapsed < 0.5, f"被播报拖住了 {elapsed:.2f}s"


def test_action_path_narrates_and_still_works(monkeypatch):
    _install(monkeypatch, _FakeComputer())
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: _png((0, 0, 0), (800, 600)))

    heard: list[str] = []
    heard_done = threading.Event()

    def sink(text: str) -> None:
        heard.append(text)
        if len(heard) >= 1:
            heard_done.set()

    screen_narrate.set_narrator(sink)
    registry = ToolRegistry()
    screen_tools.register_screen_tools(registry)

    result = registry.execute("screen_click", {"x": 100, "y": 200, "settle": False})
    assert result.success is True, "播报不能改变动作结果"
    assert heard_done.wait(2.0)
    assert any("100" in t for t in heard)


def test_screenshot_is_not_narrated(monkeypatch):
    _install(monkeypatch, _FakeComputer())
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: _png((0, 0, 0), (800, 600)))

    heard: list[str] = []
    screen_narrate.set_narrator(heard.append)
    registry = ToolRegistry()
    screen_tools.register_screen_tools(registry)

    registry.execute("screen_screenshot", {"attach": False})
    time.sleep(0.15)
    assert heard == [], "截图不该占一句播报"


# --------------------------------------------------------------------------
# 大小模型分流
# --------------------------------------------------------------------------


def test_model_alias_maps_to_configured_name():
    assert _resolve_model("fast", {"fast": "small-8b"}) == "small-8b"
    assert _resolve_model("deep", {"deep": "big-70b"}) == "big-70b"


def test_unconfigured_alias_falls_back_to_global():
    """别名没配时必须回落成「沿用全局」，绝不能把 'fast' 当模型名发出去。"""
    assert _resolve_model("fast", {"fast": ""}) == ""
    assert _resolve_model("fast", {"fast": "", "deep": ""}) == ""


def test_inherit_and_unknown_values():
    assert _resolve_model("inherit") == ""
    assert _resolve_model("") == ""
    assert _resolve_model("some-explicit-model") == "some-explicit-model"


def test_builtin_screen_agents_exist():
    m = SubagentManager()
    m.load_builtin_agents()
    by_name = {d.name: d for d in m.list_agents()}
    assert "screen-look" in by_name
    assert "screen-drive" in by_name

    look = by_name["screen-look"]
    assert look.model == "fast", "看一眼就答的活该给小模型"
    assert set(look.tools) == {"screen_screenshot", "screen_cursor"}
    assert "screen_click" not in look.tools, "判读子代理不该有动手能力"

    drive = by_name["screen-drive"]
    assert drive.model == "inherit", "多步操作沿用主模型"
    assert "screen_check_region" in drive.tools, "每步要能自己验证"
