"""L3 的契约测试：模型必须真的看见屏幕。

L1 动作发生了，L2 落在对的地方，L3 要解决「模型凭什么知道该点哪」——
截图必须以图像形式回到模型上下文。这条链上有四段，任一段断了模型就是瞎子：

    截图 → 编码成模型能吃的图 → ToolResult.images → Message 多模态 parts

测试逐段验证，并且锁住一个容易静默出错的点：坐标基准必须是**模型看见的那张图**，
不是原始截图。
"""

from __future__ import annotations

import base64
import io

import pytest

from butler.core.agent_runtime import frames, screen_tools
from butler.core.agent_runtime.tool_registry import ToolRegistry
from butler.core.agent_runtime.types import Message, ToolResult

from .test_screen_l2 import _FakeComputer, _install, _png


def _decode(b64: str) -> bytes:
    if b64.startswith("data:"):
        b64 = b64.split(",", 1)[1]
    return base64.b64decode(b64)


def _image_size(png: bytes) -> tuple[int, int]:
    from PIL import Image

    with Image.open(io.BytesIO(png)) as img:
        return img.size


# --------------------------------------------------------------------------
# 第一段：编码
# --------------------------------------------------------------------------


def test_encode_keeps_small_image_as_png():
    img = frames.encode_for_model(_png((10, 20, 30), (800, 600)))
    assert img is not None
    assert (img.width, img.height) == (800, 600)
    assert img.mime == "image/png"
    assert img.resized is False


def test_encode_caps_width_to_1280():
    img = frames.encode_for_model(_png((10, 20, 30), (2560, 1440)))
    assert img is not None
    assert img.width == 1280
    assert img.height == 720, "等比缩放，不能只压宽"
    assert img.resized is True
    assert _image_size(_decode(img.data)) == (1280, 720)


def test_encode_respects_custom_width():
    img = frames.encode_for_model(_png((0, 0, 0), (2560, 1440)), max_width=640)
    assert img is not None and img.width == 640


def test_encode_falls_back_to_jpeg_when_too_big():
    """噪声图压缩不了，PNG 超预算时必须退到 JPEG，而不是硬塞或直接失败。"""
    from PIL import Image

    img_obj = Image.effect_noise((1280, 720), 200).convert("RGB")
    buf = io.BytesIO()
    img_obj.save(buf, format="PNG")
    png = buf.getvalue()
    assert len(png) > 900_000, "这条测试的素材本身得够大，否则测不到降级路径"

    out = frames.encode_for_model(png, max_bytes=900_000)
    assert out is not None
    assert out.mime == "image/jpeg"
    assert out.size <= 900_000


def test_encode_returns_none_on_garbage():
    assert frames.encode_for_model(b"not an image") is None
    assert frames.encode_for_model(None) is None


# --------------------------------------------------------------------------
# 第二段：多模态消息组装
# --------------------------------------------------------------------------


def test_message_without_images_stays_plain_string():
    """不带图时必须还是 str content——既有 handler / 日志 / 断言都依赖这一点。"""
    d = Message(role="user", content="hello").to_dict()
    assert d["content"] == "hello"


def test_message_with_images_becomes_parts():
    d = Message(role="tool", content="已截屏", images=("abc123",)).to_dict()
    parts = d["content"]
    assert isinstance(parts, list)
    assert parts[0] == {"type": "text", "text": "已截屏"}
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,abc123")


def test_message_roundtrip_preserves_text_and_images():
    src = Message(role="tool", content="看图", images=("QUJD",))
    back = Message.from_dict(src.to_dict())
    assert back.content == "看图"
    assert back.images == ("data:image/png;base64,QUJD",)


def test_jpeg_data_url_is_detected():
    """JPEG 的 base64 头是 /9j/，不能一律标成 png，否则有的接口会拒。"""
    d = Message(role="tool", content="", images=("/9j/4AAQSkZ",)).to_dict()
    assert d["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,")


# --------------------------------------------------------------------------
# 第三段：ToolResult 与注册表透传
# --------------------------------------------------------------------------


def test_tool_result_carries_images_into_message():
    msg = ToolResult(tool_call_id="t1", content="ok", images=("QUJD",)).to_message()
    assert msg.role == "tool"
    assert msg.images == ("QUJD",)


def _registry_with(payload: dict) -> tuple[ToolRegistry, str]:
    registry = ToolRegistry()
    registry.register(
        handler=lambda **_: payload,
        name="probe",
        description="测试用",
        parameters={"type": "object", "properties": {}, "required": []},
    )
    return registry, "probe"


def test_registry_passes_handler_images_through():
    registry, name = _registry_with({"success": True, "content": "x", "images": ["QUJD"]})
    res = registry.execute(name, {})
    assert res.success is True
    assert res.images == ("QUJD",)


def test_registry_accepts_single_image_string():
    registry, name = _registry_with({"success": True, "content": "x", "images": "QUJD"})
    res = registry.execute(name, {})
    assert res.images == ("QUJD",)


def test_registry_drops_empty_images():
    registry, name = _registry_with({"success": True, "content": "x", "images": ["", None]})
    res = registry.execute(name, {})
    assert res.images == ()


# --------------------------------------------------------------------------
# 第四段：截图工具真的附图
# --------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_state():
    screen_tools.reset_screen_state()
    yield
    screen_tools.reset_screen_state()


def test_screenshot_returns_actual_image(monkeypatch):
    _install(monkeypatch, _FakeComputer())
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: _png((30, 30, 30), (800, 600)))

    result = screen_tools._screenshot({})
    assert result["success"] is True
    assert len(result["images"]) == 1
    assert _image_size(_decode(result["images"][0])) == (800, 600)
    assert "已截屏" in result["content"]


def test_screenshot_can_skip_image(monkeypatch):
    _install(monkeypatch, _FakeComputer())
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: _png((0, 0, 0), (800, 600)))

    result = screen_tools._screenshot({"attach": False})
    assert result["success"] is True
    assert not result.get("images")
    assert result["metadata"]["attached"] is False


def test_screenshot_reports_scale_so_model_knows_the_mapping(monkeypatch):
    _install(monkeypatch, _FakeComputer())
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: _png((0, 0, 0), (2560, 1440)))

    result = screen_tools._screenshot({})
    assert result["metadata"]["shot_width"] == 1280
    assert result["metadata"]["source_width"] == 2560


def test_coordinate_baseline_is_the_image_the_model_saw(monkeypatch):
    """核心不变量：模型给的坐标是「它看见的那张图」的坐标。

    屏幕 2560×1440，截屏被限宽到 1280×720。模型看见 (640, 360) 就是屏幕正中
    (1280, 720)。如果基准错记成原图尺寸，就会点到 (1280, 720)×2=(2560,1440) 之外。
    """
    tool = _FakeComputer()
    tool.width, tool.height = 2560, 1440
    _install(monkeypatch, tool)
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: _png((0, 0, 0), (2560, 1440)))

    screen_tools._screenshot({})
    screen_tools._click({"x": 640, "y": 360, "coords_from": "shot", "settle": False})

    assert tool.calls[0]["coordinate"] == (1280, 720)


def test_click_can_attach_result_frame(monkeypatch):
    _install(monkeypatch, _FakeComputer())
    frame = _png((90, 90, 90), (800, 600))
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: frame)

    result = screen_tools._click({"x": 10, "y": 10, "settle": False, "attach_shot": True})
    assert result["success"] is True
    assert len(result["images"]) == 1
    assert _image_size(_decode(result["images"][0])) == (800, 600)


def test_click_without_attach_has_no_images(monkeypatch):
    _install(monkeypatch, _FakeComputer())
    monkeypatch.setattr(screen_tools, "_raw_shot", lambda: _png((0, 0, 0), (800, 600)))

    result = screen_tools._click({"x": 10, "y": 10, "settle": False})
    assert not result.get("images"), "默认不附图，避免每步都烧图片 token"


def test_screenshot_tool_schema_mentions_image(monkeypatch):
    """工具描述必须让模型知道「图会回来」，否则它不会去用。"""
    registry = ToolRegistry()
    screen_tools.register_screen_tools(registry)
    schema = {s["function"]["name"]: s["function"] for s in registry.get_schemas()}
    assert "图像" in schema["screen_screenshot"]["description"]
    assert "max_width" in schema["screen_screenshot"]["parameters"]["properties"]
    assert "attach_shot" in schema["screen_click"]["parameters"]["properties"]


# --------------------------------------------------------------------------
# 第五段：历史截图预算
# --------------------------------------------------------------------------


def _runtime(max_images: int):
    from butler.core.agent_runtime.agent_runtime import AgentConfig, AgentRuntime
    from butler.core.agent_runtime.context_manager import ContextManager
    from butler.core.agent_runtime.event_stream import EventStream
    from butler.core.agent_runtime.permission import PermissionSystem
    from butler.core.agent_runtime.types import ConversationState

    rt = AgentRuntime(
        config=AgentConfig(max_images_in_context=max_images),
        tool_registry=ToolRegistry(),
        permission_system=PermissionSystem(),
        context_manager=ContextManager(token_limit=100000),
        event_stream=EventStream(),
    )
    rt._state = ConversationState()
    return rt


def test_old_screenshots_are_dropped_from_request():
    """十步操作留十张图会立刻吃满上下文，只能留最近几张。"""
    rt = _runtime(2)
    rt._state.append(Message(role="user", content="帮我在这台机器上登录"))
    for i in range(5):
        rt._state.append(Message(role="tool", content=f"第{i}张", images=(f"IMG{i}",)))

    sent = rt._messages_for_model()
    with_images = [m for m in sent if isinstance(m["content"], list)]
    assert len(with_images) == 2, "只该留最近 2 张"
    assert "IMG4" in str(with_images[-1])
    assert "IMG3" in str(with_images[-2])


def test_dropped_screenshots_keep_their_text():
    rt = _runtime(1)
    for i in range(3):
        rt._state.append(Message(role="tool", content=f"第{i}张：已点击", images=(f"IMG{i}",)))

    sent = rt._messages_for_model()
    first = sent[0]
    assert isinstance(first["content"], str), "过期的带图消息应退回纯文本"
    assert "已点击" in first["content"]
    assert "已省略" in first["content"]


def test_state_itself_is_not_mutated():
    """裁剪只作用于请求体，历史与断点必须保持完整。"""
    rt = _runtime(1)
    for i in range(3):
        rt._state.append(Message(role="tool", content=f"t{i}", images=(f"IMG{i}",)))

    rt._messages_for_model()
    assert sum(len(m.images) for m in rt._state.messages) == 3


def test_zero_budget_drops_all_images():
    rt = _runtime(0)
    rt._state.append(Message(role="tool", content="看一下", images=("IMG",)))
    sent = rt._messages_for_model()
    assert isinstance(sent[0]["content"], str)
    assert "IMG" not in str(sent[0])
