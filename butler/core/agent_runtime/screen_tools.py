"""屏幕控制工具：让 agent 真的能截屏、点、输入。

这一层解决的是「接口存在但空转」的问题——在此之前 ``_handle_computer_feature``
对 click / type 直接返回 ``success: True``，调用方以为点过了，其实鼠标一下没动。

设计上的三条规矩：

1. **不许假成功。** 没有图形环境、工具初始化失败、动作抛异常，一律返回
   ``success: False`` 并说明原因，不能拿 ``True`` 糊过去。
2. **动作后要报画面有没有变。** 点击类工具会对比动作前后的截图，把「变化/未变化」
   和差异比例如实写进返回，交给模型自己判断下一步，而不是我们替它假设成功。
3. **延迟初始化。** ``ComputerTool.__init__`` 里会调 ``pyautogui.size()``，在没有
   桌面的机器上直接抛异常。工具注册时不能连带把整个 registry 弄挂，所以只在真正
   调用时才创建，失败结果缓存下来反复复用。

坐标与缩放、等待界面响应、控件树定位属于更上面的层级，这里只保证「动作真的发生了，
并且我们知道发生了什么」。
"""

from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import io
import logging
from collections.abc import Callable
from typing import Any

from .tool_registry import ToolRegistry
from .types import PermissionLevel

logger = logging.getLogger(__name__)

# 画面差异超过这个比例才认为「界面变了」。缩略图 64x64 灰度比较，
# 阈值定得太低会把光标闪动、时钟跳动都算成变化。
_CHANGE_THRESHOLD = 0.004

_computer: Any = None
_computer_error: str | None = None

_NO_DISPLAY_HINT = (
    "屏幕控制不可用：{err}\n"
    "需要一个带图形界面的桌面会话（Windows、带 X11/Wayland 的桌面 Linux，或 macOS）。"
    "纯命令行、容器、CI 环境没有可控制的屏幕。"
)


def _get_computer() -> tuple[Any, str | None]:
    """拿到 ComputerTool 单例；拿不到就返回 (None, 原因)。"""
    global _computer, _computer_error

    if _computer is not None:
        return _computer, None
    if _computer_error is not None:
        return None, _computer_error

    try:
        from butler.computer import ComputerTool

        _computer = ComputerTool()
    except Exception as exc:  # noqa: BLE001 - 任何初始化失败都要降级成可读原因
        _computer_error = _NO_DISPLAY_HINT.format(err=f"{type(exc).__name__}: {exc}")
        logger.warning("屏幕控制初始化失败: %s", exc)
        return None, _computer_error

    return _computer, None


def reset_screen_state() -> None:
    """清掉缓存的工具实例与错误，主要给测试用。"""
    global _computer, _computer_error
    _computer = None
    _computer_error = None


def _run_sync(factory: Callable[[], Any]) -> Any:
    """在同步上下文里跑一个协程工厂。

    注册表的 handler 是同步的，而 ComputerTool 的方法是 async。多数情况下这里
    没有正在运行的事件循环，直接 ``asyncio.run`` 即可；如果已经被放进事件循环
    （比如 TUI 里调用），就必须另起线程跑独立循环，否则会抛
    "asyncio.run() cannot be called from a running event loop"。
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(factory())

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(factory())).result()


def _raw_shot() -> bytes | None:
    """直接抓一张原始截图，用于动作前后比对；失败返回 None。"""
    try:
        import pyautogui

        buf = io.BytesIO()
        pyautogui.screenshot().save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001 - 截屏失败不该让整个动作失败
        logger.debug("原始截屏失败: %s", exc)
        return None


def _diff_ratio(before: bytes | None, after: bytes | None) -> float | None:
    """两张 PNG 的差异比例（0~1）。任一张拿不到就返回 None，表示「不知道」。"""
    if not before or not after:
        return None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(before)) as ia, Image.open(io.BytesIO(after)) as ib:
            pa = ia.convert("L").resize((64, 64)).tobytes()
            pb = ib.convert("L").resize((64, 64)).tobytes()
    except Exception as exc:  # noqa: BLE001 - 比对失败最多是「不知道」，不是错误
        logger.debug("截图比对失败: %s", exc)
        return None

    total = sum(abs(x - y) for x, y in zip(pa, pb, strict=False))
    return total / (len(pa) * 255)


def _fail(message: str) -> dict[str, Any]:
    return {"success": False, "content": message, "metadata": {"error": message}}


def _change_phrase(diff: float | None) -> str:
    if diff is None:
        return "画面变化：无法比对（截图不可用）"
    if diff <= _CHANGE_THRESHOLD:
        return f"画面变化：未检测到（差异 {diff:.2%}）"
    return f"画面变化：是（差异 {diff:.2%}）"


# --------------------------------------------------------------------------
# 工具实现
# --------------------------------------------------------------------------


def _screenshot(arguments: dict[str, Any], **_ctx: Any) -> dict[str, Any]:
    tool, err = _get_computer()
    if err:
        return _fail(err)

    raw = _raw_shot()
    if raw is None:
        return _fail("截屏失败：系统未返回图像")

    size = len(raw)
    return {
        "success": True,
        "content": (
            f"已截屏：{tool.width}x{tool.height} 逻辑像素，{size // 1024} KB。"
            f"画面指纹 {_fingerprint(raw)}"
        ),
        "metadata": {
            "width": tool.width,
            "height": tool.height,
            "bytes": size,
            "fingerprint": _fingerprint(raw),
        },
    }


def _fingerprint(raw: bytes) -> str:
    """把截图压成短指纹，方便多步操作之间判断界面是不是同一屏。"""
    import hashlib

    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as img:
            tiny = img.convert("L").resize((16, 16))
            return hashlib.sha1(tiny.tobytes()).hexdigest()[:12]
    except Exception:  # noqa: BLE001 - 指纹算不出来不算错误
        return hashlib.sha1(raw).hexdigest()[:12]


_BUTTON_ACTIONS = {
    "left": "left_click",
    "right": "right_click",
    "double": "double_click",
    "middle": "middle_click",
}


def _click(arguments: dict[str, Any], **_ctx: Any) -> dict[str, Any]:
    tool, err = _get_computer()
    if err:
        return _fail(err)

    try:
        x = int(arguments["x"])
        y = int(arguments["y"])
    except (KeyError, TypeError, ValueError):
        return _fail("参数错误：需要整数坐标 x 与 y")

    button = str(arguments.get("button", "left")).lower()
    action = _BUTTON_ACTIONS.get(button)
    if action is None:
        return _fail(f"参数错误：button 只能是 {', '.join(_BUTTON_ACTIONS)}，收到 {button!r}")

    before = _raw_shot()
    try:
        result = _run_sync(lambda: tool(action=action, coordinate=(x, y)))
    except Exception as exc:  # noqa: BLE001 - 执行失败要如实报，不能装作点过了
        return _fail(f"点击失败：{type(exc).__name__}: {exc}")

    after = None
    encoded = getattr(result, "base64_image", None)
    if encoded:
        try:
            after = base64.b64decode(encoded)
        except Exception:  # noqa: BLE001 - 解码失败等同于没有截图
            after = None

    diff = _diff_ratio(before, after)
    label = {"left": "左键单击", "right": "右键单击", "double": "双击", "middle": "中键单击"}[
        button
    ]

    return {
        "success": True,
        "content": f"已{label} ({x}, {y})。{_change_phrase(diff)}",
        "metadata": {
            "x": x,
            "y": y,
            "button": button,
            "changed": diff is None or diff > _CHANGE_THRESHOLD,
            "diff_ratio": diff,
        },
    }


def _move(arguments: dict[str, Any], **_ctx: Any) -> dict[str, Any]:
    tool, err = _get_computer()
    if err:
        return _fail(err)

    try:
        x = int(arguments["x"])
        y = int(arguments["y"])
    except (KeyError, TypeError, ValueError):
        return _fail("参数错误：需要整数坐标 x 与 y")

    try:
        _run_sync(lambda: tool(action="mouse_move", coordinate=(x, y)))
    except Exception as exc:  # noqa: BLE001
        return _fail(f"移动失败：{type(exc).__name__}: {exc}")

    return {"success": True, "content": f"鼠标已移动到 ({x}, {y})", "metadata": {"x": x, "y": y}}


def _drag(arguments: dict[str, Any], **_ctx: Any) -> dict[str, Any]:
    tool, err = _get_computer()
    if err:
        return _fail(err)

    try:
        x = int(arguments["x"])
        y = int(arguments["y"])
    except (KeyError, TypeError, ValueError):
        return _fail("参数错误：需要目标整数坐标 x 与 y")

    start = arguments.get("from") or {}
    try:
        sx = int(start["x"])
        sy = int(start["y"])
    except (KeyError, TypeError, ValueError):
        return _fail("参数错误：需要起点坐标 from: {x, y}")

    before = _raw_shot()
    try:
        result = _run_sync(
            lambda: tool(action="left_click_drag", coordinate=(x, y), start_coordinate=(sx, sy))
        )
    except TypeError:
        # 参考实现里 drag 可能不接受 start_coordinate，退回先移动再拖
        try:
            _run_sync(lambda: tool(action="mouse_move", coordinate=(sx, sy)))
            result = _run_sync(lambda: tool(action="left_click_drag", coordinate=(x, y)))
        except Exception as exc:  # noqa: BLE001
            return _fail(f"拖拽失败：{type(exc).__name__}: {exc}")
    except Exception as exc:  # noqa: BLE001
        return _fail(f"拖拽失败：{type(exc).__name__}: {exc}")

    after = None
    encoded = getattr(result, "base64_image", None)
    if encoded:
        try:
            after = base64.b64decode(encoded)
        except Exception:  # noqa: BLE001
            after = None

    diff = _diff_ratio(before, after)
    return {
        "success": True,
        "content": f"已从 ({sx}, {sy}) 拖到 ({x}, {y})。{_change_phrase(diff)}",
        "metadata": {"from": [sx, sy], "to": [x, y], "diff_ratio": diff},
    }


def _type_text(arguments: dict[str, Any], **_ctx: Any) -> dict[str, Any]:
    tool, err = _get_computer()
    if err:
        return _fail(err)

    text = arguments.get("text")
    if not isinstance(text, str) or not text:
        return _fail("参数错误：text 必须是非空字符串")

    before = _raw_shot()
    try:
        result = _run_sync(lambda: tool(action="type", text=text))
    except Exception as exc:  # noqa: BLE001
        return _fail(f"输入失败：{type(exc).__name__}: {exc}")

    after = None
    encoded = getattr(result, "base64_image", None)
    if encoded:
        try:
            after = base64.b64decode(encoded)
        except Exception:  # noqa: BLE001
            after = None

    diff = _diff_ratio(before, after)
    preview = text if len(text) <= 30 else text[:30] + "…"
    return {
        "success": True,
        "content": f"已输入 {len(text)} 个字符（{preview!r}）。{_change_phrase(diff)}",
        "metadata": {"length": len(text), "diff_ratio": diff},
    }


def _press_key(arguments: dict[str, Any], **_ctx: Any) -> dict[str, Any]:
    tool, err = _get_computer()
    if err:
        return _fail(err)

    key = arguments.get("key")
    if not isinstance(key, str) or not key:
        return _fail("参数错误：key 必须是非空字符串，例如 'enter' 或 'ctrl+c'")

    before = _raw_shot()
    try:
        result = _run_sync(lambda: tool(action="key", text=key))
    except Exception as exc:  # noqa: BLE001
        return _fail(f"按键失败：{type(exc).__name__}: {exc}")

    after = None
    encoded = getattr(result, "base64_image", None)
    if encoded:
        try:
            after = base64.b64decode(encoded)
        except Exception:  # noqa: BLE001
            after = None

    diff = _diff_ratio(before, after)
    return {
        "success": True,
        "content": f"已按下 {key}。{_change_phrase(diff)}",
        "metadata": {"key": key, "diff_ratio": diff},
    }


def _cursor(arguments: dict[str, Any], **_ctx: Any) -> dict[str, Any]:
    tool, err = _get_computer()
    if err:
        return _fail(err)

    try:
        result = _run_sync(lambda: tool(action="cursor_position"))
    except Exception as exc:  # noqa: BLE001
        return _fail(f"读取光标位置失败：{type(exc).__name__}: {exc}")

    return {
        "success": True,
        "content": f"光标位置：{result.output}",
        "metadata": {"position": result.output},
    }


# --------------------------------------------------------------------------
# 注册
# --------------------------------------------------------------------------

_COORD_PARAMS = {
    "type": "object",
    "properties": {
        "x": {"type": "integer", "description": "屏幕 x 坐标（逻辑像素）"},
        "y": {"type": "integer", "description": "屏幕 y 坐标（逻辑像素）"},
    },
    "required": ["x", "y"],
}


def register_screen_tools(registry: ToolRegistry) -> None:
    """把屏幕控制工具注册进注册表。

    点击、输入、按键会改变屏幕状态，一律 REQUIRE_CONFIRM；截屏与读光标是只读，
    允许自动执行。注册本身不触碰 pyautogui，没有桌面的机器上也能正常注册，
    只有真调用时才报「屏幕控制不可用」。
    """
    registry.register(
        handler=_screenshot,
        name="screen_screenshot",
        description="截取当前屏幕，返回分辨率与画面指纹。用于确认界面当前状态。",
        parameters={"type": "object", "properties": {}, "required": []},
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
        is_concurrency_safe=True,
    )

    registry.register(
        handler=_cursor,
        name="screen_cursor",
        description="读取鼠标当前坐标。",
        parameters={"type": "object", "properties": {}, "required": []},
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
        is_concurrency_safe=True,
    )

    registry.register(
        handler=_click,
        name="screen_click",
        description="在指定坐标点击鼠标，并回报点击后画面是否发生变化。",
        parameters={
            "type": "object",
            "properties": {
                **_COORD_PARAMS["properties"],
                "button": {
                    "type": "string",
                    "enum": ["left", "right", "double", "middle"],
                    "description": "按键类型，默认 left",
                },
            },
            "required": ["x", "y"],
        },
        permission_level=PermissionLevel.REQUIRE_CONFIRM,
        is_destructive=True,
    )

    registry.register(
        handler=_move,
        name="screen_move",
        description="移动鼠标到指定坐标。",
        parameters=_COORD_PARAMS,
        permission_level=PermissionLevel.REQUIRE_CONFIRM,
    )

    registry.register(
        handler=_drag,
        name="screen_drag",
        description="按住左键从起点拖拽到终点。",
        parameters={
            "type": "object",
            "properties": {
                "from": {
                    "type": "object",
                    "properties": {
                        "x": {"type": "integer"},
                        "y": {"type": "integer"},
                    },
                    "required": ["x", "y"],
                    "description": "起点坐标",
                },
                **_COORD_PARAMS["properties"],
            },
            "required": ["from", "x", "y"],
        },
        permission_level=PermissionLevel.REQUIRE_CONFIRM,
        is_destructive=True,
    )

    registry.register(
        handler=_type_text,
        name="screen_type",
        description="向当前焦点输入文本，并回报画面是否发生变化。",
        parameters={
            "type": "object",
            "properties": {"text": {"type": "string", "description": "要输入的文本"}},
            "required": ["text"],
        },
        permission_level=PermissionLevel.REQUIRE_CONFIRM,
        is_destructive=True,
    )

    registry.register(
        handler=_press_key,
        name="screen_key",
        description="按下按键或组合键，例如 enter、tab、ctrl+c、alt+f4。",
        parameters={
            "type": "object",
            "properties": {"key": {"type": "string", "description": "按键名或组合键"}},
            "required": ["key"],
        },
        permission_level=PermissionLevel.REQUIRE_CONFIRM,
        is_destructive=True,
    )

    logger.info("Registered 7 screen control tools (screen_*)")
