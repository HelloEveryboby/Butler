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

from .coords import Display, Shot, clamp_to, make_shot, region_to_shot, to_screen
from .timing import wait_for_change, wait_until_stable
from .tool_registry import ToolRegistry
from .types import PermissionLevel
from .verify import check_changed, check_region_changed
from .verify import diff_ratio as _diff_ratio

logger = logging.getLogger(__name__)

# 画面差异超过这个比例才认为「界面变了」。缩略图 64x64 灰度比较，
# 阈值定得太低会把光标闪动、时钟跳动都算成变化。
_CHANGE_THRESHOLD = 0.004

_computer: Any = None
_computer_error: str | None = None

# 最近一次截图的几何信息。模型给的坐标如果是「基于它看到的那张图」，
# 就要按这个比例换算回屏幕坐标。
_last_shot: Shot | None = None

# 最近一帧图像。区域断言需要一个基准帧做对比。
_last_frame: bytes | None = None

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
    global _computer, _computer_error, _last_shot, _last_frame
    _computer = None
    _computer_error = None
    _last_shot = None
    _last_frame = None


def _display() -> Display | None:
    """当前屏幕的逻辑尺寸。"""
    tool, err = _get_computer()
    if err:
        return None
    return Display(width=int(tool.width), height=int(tool.height))


def _remember_shot(png: bytes | None) -> Shot | None:
    """记下这张截图的尺寸，供后续把「截图坐标」换回「屏幕坐标」。"""
    global _last_shot, _last_frame
    display = _display()
    if png is not None:
        _last_frame = png
    if png is None or display is None:
        return _last_shot
    try:
        _last_shot = make_shot(png, display)
    except Exception as exc:  # noqa: BLE001 - 记不下来也只是少了一次换算依据
        logger.debug("记录截图尺寸失败: %s", exc)
    return _last_shot


def _resolve_click(x: float, y: float, coords_from: str) -> tuple[int, int, bool, str | None]:
    """按坐标来源换算出屏幕坐标，返回 (x, y, 是否钳过, 错误)。"""
    display = _display()
    if display is None:
        return 0, 0, False, _computer_error or "屏幕控制不可用"

    if coords_from == "shot":
        if _last_shot is None:
            return (
                0,
                0,
                False,
                "参数错误：coords_from='shot' 但还没有截过图，无法换算坐标。"
                "先调用 screen_screenshot，或者改用 coords_from='screen'",
            )
        sx, sy, clamped = to_screen(_last_shot, x, y)
        return sx, sy, clamped, None

    sx, sy, clamped = clamp_to(display, x, y)
    return sx, sy, clamped, None


def _settle_after(settle: bool, timeout: float) -> tuple[bytes | None, Any]:
    """动作后：等界面稳定再抓一帧；不等就直接抓。"""
    if not settle:
        return _raw_shot(), None

    result = wait_until_stable(_raw_shot, threshold=_CHANGE_THRESHOLD, timeout=timeout)
    return result.last_frame, result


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

    shot = _remember_shot(raw)
    size = len(raw)
    geom = f"{shot.width}x{shot.height}" if shot else "未知"
    scale_note = ""
    if shot and not shot.is_identity:
        scale_note = f"，换算比例 x{shot.scale_x:.2f} y{shot.scale_y:.2f}"

    return {
        "success": True,
        "content": (
            f"已截屏：截图 {geom}，屏幕 {tool.width}x{tool.height} 逻辑像素"
            f"{scale_note}，{size // 1024} KB。画面指纹 {_fingerprint(raw)}"
        ),
        "metadata": {
            "shot_width": shot.width if shot else None,
            "shot_height": shot.height if shot else None,
            "display_width": tool.width,
            "display_height": tool.height,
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
        x = float(arguments["x"])
        y = float(arguments["y"])
    except (KeyError, TypeError, ValueError):
        return _fail("参数错误：需要数值坐标 x 与 y")

    button = str(arguments.get("button", "left")).lower()
    action = _BUTTON_ACTIONS.get(button)
    if action is None:
        return _fail(f"参数错误：button 只能是 {', '.join(_BUTTON_ACTIONS)}，收到 {button!r}")

    coords_from = str(arguments.get("coords_from", "screen")).lower()
    if coords_from not in ("screen", "shot"):
        return _fail("参数错误：coords_from 只能是 'screen' 或 'shot'")

    sx, sy, clamped, coord_err = _resolve_click(x, y, coords_from)
    if coord_err:
        return _fail(coord_err)

    settle = bool(arguments.get("settle", True))
    before = _raw_shot()
    try:
        result = _run_sync(lambda: tool(action=action, coordinate=(sx, sy)))
    except Exception as exc:  # noqa: BLE001 - 执行失败要如实报，不能装作点过了
        return _fail(f"点击失败：{type(exc).__name__}: {exc}")

    # 动作后等界面稳定再比对。慢应用上如果立刻截图，会抓到「还没开始变」的那一帧，
    # 被误判成「点了没反应」，模型于是再点一次——重复提交就是这么来的。
    after, stability = _settle_after(settle, float(arguments.get("settle_timeout", 2.0)))
    if after is None:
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

    notes = [_change_phrase(diff)]
    if stability is not None:
        notes.append(stability.describe())
    if clamped:
        notes.append(f"坐标已钳到屏幕边缘（原始 {x:g}, {y:g}）")

    return {
        "success": True,
        "content": f"已{label} ({sx}, {sy})。" + "；".join(notes),
        "metadata": {
            "x": sx,
            "y": sy,
            "button": button,
            "changed": diff is None or diff > _CHANGE_THRESHOLD,
            "diff_ratio": diff,
            "clamped": clamped,
            "stable": None if stability is None else stability.stable,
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


def _wait(arguments: dict[str, Any], **_ctx: Any) -> dict[str, Any]:
    """等界面稳定，或者等画面发生变化。"""
    _tool, err = _get_computer()
    if err:
        return _fail(err)

    mode = str(arguments.get("mode", "stable")).lower()
    timeout = float(arguments.get("timeout", 3.0))
    if timeout <= 0:
        return _fail("参数错误：timeout 必须大于 0")

    if mode == "change":
        base = _last_frame
        if base is None:
            return _fail("等变化需要基准帧，先调用 screen_screenshot")
        changed, diff, frame, waited = wait_for_change(_raw_shot, base, timeout=timeout)
        if frame is not None:
            _remember_shot(frame)
        return {
            "success": True,
            "content": f"等待 {waited:.2f}s：{'画面已变化' if changed else '画面未变化'}"
            + (f"（差异 {diff:.2%}）" if diff is not None else ""),
            "metadata": {"mode": mode, "changed": changed, "diff_ratio": diff, "waited": waited},
        }

    if mode != "stable":
        return _fail("参数错误：mode 只能是 'stable' 或 'change'")

    result = wait_until_stable(_raw_shot, threshold=_CHANGE_THRESHOLD, timeout=timeout)
    if result.last_frame is not None:
        _remember_shot(result.last_frame)
    return {
        "success": True,
        "content": result.describe(),
        "metadata": {
            "mode": mode,
            "stable": result.stable,
            "waited": result.waited,
            "samples": result.samples,
            "last_diff": result.last_diff,
        },
    }


def _check_region(arguments: dict[str, Any], **_ctx: Any) -> dict[str, Any]:
    """只比对屏幕上一块区域有没有变化。"""
    _tool, err = _get_computer()
    if err:
        return _fail(err)

    box = arguments.get("box")
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return _fail("参数错误：box 需要 [left, top, right, bottom] 四个整数（屏幕坐标）")
    try:
        left, top, right, bottom = (int(v) for v in box)
    except (TypeError, ValueError):
        return _fail("参数错误：box 的四个值必须是整数")

    before = _last_frame
    if before is None:
        return _fail("还没有基准截图，先调用 screen_screenshot")

    after = _raw_shot()
    if after is None:
        return _fail("截屏失败：无法拿到当前画面")

    shot = _last_shot
    box_in_shot = (
        region_to_shot(shot, (left, top, right, bottom)) if shot else (left, top, right, bottom)
    )
    check = check_region_changed(before, after, box_in_shot, threshold=_CHANGE_THRESHOLD)

    whole = check_changed(before, after, threshold=_CHANGE_THRESHOLD)
    verdict = ""
    if check.passed:
        verdict = "目标区域已变化"
    elif whole.passed:
        verdict = "整屏在变但目标区域没动——大概率点空了，或者变化发生在别处"
    else:
        verdict = "整屏和目标区域都没变化"

    return {
        "success": True,
        "content": f"{check.reason}。{verdict}",
        "metadata": {
            "passed": check.passed,
            "box_shot": box_in_shot,
            "region_diff": check.detail.get("diff_ratio"),
            "whole_diff": whole.detail.get("diff_ratio"),
        },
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

    registry.register(
        handler=_wait,
        name="screen_wait",
        description="等待界面稳定，或等画面发生变化。mode='stable' 等稳定，mode='change' 等变化。",
        parameters={
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["stable", "change"],
                    "description": "默认 stable",
                },
                "timeout": {"type": "number", "description": "最长等待秒数，默认 3.0"},
            },
            "required": [],
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
    )

    registry.register(
        handler=_check_region,
        name="screen_check_region",
        description=(
            "只比对屏幕上指定矩形区域相对上一张截图是否变化。"
            "区域没动而整屏在动，通常说明上一步点空了。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "box": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "minItems": 4,
                    "maxItems": 4,
                    "description": "[left, top, right, bottom]，屏幕逻辑坐标",
                }
            },
            "required": ["box"],
        },
        permission_level=PermissionLevel.ALWAYS_ALLOW,
        is_read_only=True,
    )

    logger.info("Registered 9 screen control tools (screen_*)")
