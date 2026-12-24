"""边说边点：把正在做的动作说成人话，交给语音通道播报。

人操作电脑时嘴是不闲着的——「我先点一下这里」「好了，进去了」。屏幕上动手
却一声不吭，用户就只能盯着看，不知道机器在干什么、下一步要干嘛。

这里只负责**把动作翻译成一句话**，以及把这句话交给上层注入的播报函数。
它不认识语音引擎，也不认识 TUI：谁想听就 `set_narrator(voice_service.speak)`，
没人注入就什么也不发生。

两条硬约束：

- **不阻塞**：播报要合成音频，可能几百毫秒。动作不能等它，所以走单线程队列，
  说不上就不说。
- **不失败**：播报挂了是「没听见」，不是「点错了」。异常一律吞掉只记日志，
  绝不影响工具返回值。
"""

from __future__ import annotations

import concurrent.futures
import logging
import threading
from collections.abc import Callable

logger = logging.getLogger(__name__)

Narrator = Callable[[str], None]

_narrator: Narrator | None = None
_verbose = False
_lock = threading.Lock()
_pool: concurrent.futures.ThreadPoolExecutor | None = None
_last: str = ""


def set_narrator(fn: Narrator | None, *, verbose: bool = False) -> None:
    """注入播报函数。

    ``verbose=True`` 时连截屏、等待这类不改变界面的动作也念出来；
    默认只念真正的操作，免得一直有人在耳边报流水账。
    """
    global _narrator, _verbose, _last
    with _lock:
        _narrator = fn
        _verbose = bool(verbose)
        _last = ""


def get_narrator() -> Narrator | None:
    return _narrator


def is_verbose() -> bool:
    return _verbose


def _executor() -> concurrent.futures.ThreadPoolExecutor:
    global _pool
    with _lock:
        if _pool is None:
            _pool = concurrent.futures.ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="narrate"
            )
        return _pool


def say(text: str, *, force: bool = False) -> bool:
    """异步说一句。返回是否真的排进了队列。"""
    global _last
    fn = _narrator
    if fn is None or not text:
        return False
    if not force and not _verbose and text == _last:
        return False
    _last = text

    def _run() -> None:
        try:
            fn(text)
        except Exception as exc:  # noqa: BLE001 - 播报失败只是没听见
            logger.debug("播报失败: %s", exc)

    try:
        _executor().submit(_run)
    except Exception as exc:  # noqa: BLE001 - 队列都满了也不该影响动作
        logger.debug("播报排队失败: %s", exc)
        return False
    return True


def is_chatty(action: str) -> bool:
    """这个动作值不值得念。截屏、等待、读坐标属于「看一眼」，念出来是噪音。"""
    return action not in ("screenshot", "cursor", "wait", "check_region")


_BUTTON_WORDS = {"left": "左键", "right": "右键", "double": "双击", "middle": "中键"}


def describe_action(action: str, arguments: dict) -> str:
    """把一次工具调用说成一句人话。"""
    if action == "click":
        word = _BUTTON_WORDS.get(str(arguments.get("button", "left")).lower(), "左键")
        return f"点一下{word}，坐标 {arguments.get('x')} {arguments.get('y')}"
    if action == "type":
        text = str(arguments.get("text", ""))
        preview = text if len(text) <= 24 else text[:24] + "…"
        return f"输入「{preview}」"
    if action == "key":
        return f"按下 {arguments.get('key')}"
    if action == "drag":
        src = arguments.get("from") or {}
        return f"从 {src.get('x')} {src.get('y')} 拖到 {arguments.get('x')} {arguments.get('y')}"
    if action == "move":
        return f"鼠标移到 {arguments.get('x')} {arguments.get('y')}"
    if action == "screenshot":
        return "看一眼当前屏幕"
    if action == "wait":
        return "等一下界面"
    return action


def describe_result(action: str, result: dict) -> str:
    """动作之后补一句「成了没」。失败要说清原因，别让用户以为成功了。"""
    if not result.get("success", True):
        reason = str(result.get("content") or "").split("。")[0]
        return f"没做成：{reason}" if reason else "没做成"

    meta = result.get("metadata") or {}
    if action in ("click", "type", "key", "drag"):
        if meta.get("stable") is False:
            return "界面还在动，我再看看"
        if meta.get("changed") is False:
            return "画面没变化，可能点空了"
        if meta.get("changed") is True:
            return "界面有反应了"
    return ""
