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

from . import frames, screen_narrate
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
    """记下这张截图的尺寸，供后续把「截图坐标」换回「屏幕坐标」。

    这里必须记**发给模型的那张图**的尺寸：模型是按它看见的图给坐标的。
    如果把原始 1920 宽的图和缩到 1280 宽的图混着记，换算会系统性偏移。
    """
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


def _remember_model_frame(img: frames.ModelImage | None) -> Shot | None:
    """把「发给模型的那张图」记成坐标基准与比对基准。

    两者必须同源同尺寸：区域断言先用 ``_last_shot`` 把屏幕区域换到截图坐标，
    再拿 ``_last_frame`` 去比。若一者是原图、一者是缩图，区域就会偏。
    """
    global _last_shot, _last_frame
    display = _display()
    if img is None or display is None:
        return _last_shot
    try:
        _last_shot = Shot(width=img.width, height=img.height, display=display)
    except Exception as exc:  # noqa: BLE001
        logger.debug("记录截图尺寸失败: %s", exc)
        return _last_shot
    try:
        _last_frame = base64.b64decode(img.data)
    except Exception:  # noqa: BLE001 - 解不回来就只丢比对基准，坐标仍可用
        logger.debug("模型图无法回转字节，跳过比对基准")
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
    """截屏并把图**真的交给模型**。

    L1 时这里只回了一段文字（尺寸 + 指纹），模型根本看不见屏幕，所以「看屏幕
    自己决定点哪」无从谈起。现在图随 tool_result 一起进上下文；同时把这张图的
    尺寸记成坐标基准——模型是按它看见的图给坐标的。
    """
    tool, err = _get_computer()
    if err:
        return _fail(err)

    raw = _raw_shot()
    if raw is None:
        return _fail("截屏失败：系统未返回图像")

    max_width = arguments.get("max_width")
    try:
        width_cap = int(max_width) if max_width else frames.MAX_WIDTH
    except (TypeError, ValueError):
        width_cap = frames.MAX_WIDTH

    img = frames.encode_for_model(raw, max_width=max(320, min(width_cap, 2400)))
    if img is None:
        return _fail("截屏失败：图像无法编码")

    shot = _remember_model_frame(img)
    scale_note = ""
    if shot and not shot.is_identity:
        scale_note = f"；截图坐标 × {shot.scale_x:.3f} 即为屏幕坐标"

    attach = arguments.get("attach", True) is not False
    payload: dict[str, Any] = {
        "success": True,
        "content": (
            f"已截屏：{img.describe()}，屏幕 {tool.width}x{tool.height} 逻辑像素"
            f"{scale_note}。画面指纹 {_fingerprint(raw)}。"
            "坐标可直接用这张图的像素；也可先传 coords_from='shot' 让工具换回屏幕坐标。"
        ),
        "metadata": {
            "shot_width": img.width,
            "shot_height": img.height,
            "source_width": img.source_width,
            "source_height": img.source_height,
            "display_width": tool.width,
            "display_height": tool.height,
            "bytes": img.size,
            "mime": img.mime,
            "fingerprint": _fingerprint(raw),
            "attached": attach,
        },
    }
    if attach:
        payload["images"] = (img.data,)
    return payload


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

    payload: dict[str, Any] = {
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

    # 需要看清结果时把动作后的画面附回去——「点完抬头看一眼」是人在真实操作里的
    # 基本动作，缺了它就只剩文字汇报，模型没法判断下一步往哪点。
    if arguments.get("attach_shot"):
        payload["images"] = _attach_after(after)
    return payload


def _attach_after(png: bytes | None) -> tuple[str, ...]:
    """把动作后的一帧编码成可附图；失败就不附，不能因此把动作判成失败。"""
    img = frames.encode_for_model(png)
    return (img.data,) if img else ()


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
        "coords_from": {
            "type": "string",
            "enum": ["screen", "shot"],
            "description": (
                "坐标依据：'screen'=屏幕逻辑像素（默认）；"
                "'shot'=按最近一次 screen_screenshot 给你的那张图的像素，工具会自动换算成屏幕坐标。"
                "看着截图点的，用 'shot' 最省心。"
            ),
        },
    },
    "required": ["x", "y"],
}

# 动作后参数只给会改变屏幕状态的点击用，避免干扰 move / drag 的参数面
_POST_ACTION_PARAMS = {
    "settle": {
        "type": "boolean",
        "description": "动作后是否等界面稳定再比对，默认 true。对明确无响应的操作可设 false。",
    },
    "settle_timeout": {"type": "number", "description": "等待稳定的上限秒数，默认 2.0"},
    "attach_shot": {
        "type": "boolean",
        "description": "动作后是否把结果截图附回给你看，默认 false。需要看清结果时打开。",
    },
}

_ATTACH_HELP = (
    "这是「看着屏幕操作」的闭环：screen_screenshot 会真的把屏幕图返回给你，"
    "你按图上看到的文字与按钮决定点哪里，点完再用 screen_check_region 或再截一张图确认。"
    "看不到图的时候不要凭猜点。"
)

SCREEN_GUIDE = """Screen control (only if screen_* tools are listed):
- Never click blind. Call screen_screenshot first; it returns the screen image itself.
- Coordinates with coords_from="shot" are pixels in that image; the tool maps them to the screen for you. Prefer this over hand-computing screen coordinates.
- Aim at the center of a target, not its edge, and leave a margin from window borders.
- After a click, confirm with screen_check_region on a box around the target, or repeat screenshot with attach_shot=true. Text like "changed" alone is not proof you hit the right thing.
- If the target region did not change while the rest of the screen did, you missed. Re-screenshot and re-derive the coordinates instead of clicking twice.
- Typing goes to whatever window has focus. If text did not land, click the field first, then type.
- When a step depends on the previous one, do them one at a time and look after each; do not batch clicks."""


def _narrated(action: str, fn: Callable[..., dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    """给动作套上「边说边点」：动手前说一句，动完补一句结果。

    播报不改变返回值，也不参与成功判定——它只是让用户知道机器在干什么。
    包在注册处而不是函数内部，是为了让直接调用（测试、脚本）保持安静。
    """

    def wrapper(arguments: dict[str, Any], **ctx: Any) -> dict[str, Any]:
        chatty = screen_narrate.is_chatty(action)
        if chatty:
            screen_narrate.say(screen_narrate.describe_action(action, arguments))
        result = fn(arguments, **ctx)
        if chatty:
            tail = screen_narrate.describe_result(action, result)
            if tail:
                screen_narrate.say(tail)
        return result

    wrapper.__name__ = getattr(fn, "__name__", action)
    wrapper.__doc__ = fn.__doc__
    return wrapper


def register_screen_tools(registry: ToolRegistry) -> None:
    """把屏幕控制工具注册进注册表。

    点击、输入、按键会改变屏幕状态，一律 REQUIRE_CONFIRM；截屏与读光标是只读，
    允许自动执行。注册本身不触碰 pyautogui，没有桌面的机器上也能正常注册，
    只有真调用时才报「屏幕控制不可用」。
    """
    registry.register(
        handler=_screenshot,
        name="screen_screenshot",
        description=(
            "截取当前屏幕，并**把屏幕图像返回给你**。看界面、找按钮、确认操作结果都用它。"
            "返回里会说明图的实际尺寸与缩放比例；用 coords_from='shot' 时坐标按这张图的像素给。"
        ),
        parameters={
            "type": "object",
            "properties": {
                "max_width": {
                    "type": "integer",
                    "description": "图像最大宽度，默认 1280。要看清小字可调到 1600~2000，代价是更贵。",
                },
                "attach": {
                    "type": "boolean",
                    "description": "是否把图像带回给你，默认 true。只要尺寸信息时可设 false 省 token。",
                },
            },
            "required": [],
        },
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
        handler=_narrated("click", _click),
        name="screen_click",
        description="在指定坐标点击鼠标，并回报点击后画面是否发生变化。",
        parameters={
            "type": "object",
            "properties": {
                **_COORD_PARAMS["properties"],
                **_POST_ACTION_PARAMS,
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
        handler=_narrated("move", _move),
        name="screen_move",
        description="移动鼠标到指定坐标。",
        parameters=_COORD_PARAMS,
        permission_level=PermissionLevel.REQUIRE_CONFIRM,
    )

    registry.register(
        handler=_narrated("drag", _drag),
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
        handler=_narrated("type", _type_text),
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
        handler=_narrated("key", _press_key),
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
