"""手机无障碍控制的命令校验与转发。

链路：M35（或任意客户端）→ Butler `control_bridge` → 本模块校验 → 手机上的无障碍落地端
→ 读屏 / 模拟点击 / 输入 → 结果回传 Butler 与 M35。

为什么单独一层校验：无障碍服务等于"能读整块屏、能点整块屏"，一旦被远端接管就是手机被接管。
所以这里不做"信任上游"的假设——

* 动作只认白名单，绝不转发 shell / 任意 Intent；
* 坐标必须是 0–1 归一化值（不认像素，避免不同分辨率下点错位置）；
* 输入文本禁止含密码、验证码、支付类词，且长度封顶；
* 敏感包名（设置页、支付、银行）一律拒，防止"让 Agent 自己去把权限打开"；
* 单次手势时长封顶，避免长按把系统菜单按出来。

真正执行的那一端（手机 App / AutoX.js / Tasker）不在这个仓库里，这里只定义并校验协议。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

#: 允许的动作。新增动作必须先想清楚它能不能被滥用。
ACTIONS: dict[str, str] = {
    "tap": "点击（selector 或归一化坐标）",
    "long_press": "长按（selector 或归一化坐标）",
    "swipe": "滑动（两组归一化坐标）",
    "type": "向当前焦点输入文本",
    "back": "系统返回",
    "home": "回桌面",
    "recents": "最近任务",
    "read": "读取当前窗口的可见文本节点",
    "find": "按 selector 查找节点，只返回是否命中与位置",
    "wait": "等待界面变化（毫秒）",
}

MAX_TEXT = 500
MAX_DURATION_MS = 10_000
MAX_WAIT_MS = 30_000

#: 出现这些词就拒绝输入，宁可让用户手动打，也不让密码从远端流过去。
SENSITIVE_WORDS = (
    "password",
    "passwd",
    "密码",
    "验证码",
    "动态码",
    "支付",
    "付款",
    "转账",
    "otp",
    "cvv",
    "wallet",
    "bank",
    "身份证",
)

#: 这些包不放行：让 Agent 操作系统设置等于让它自己给自己开权限。
DENY_PACKAGES = (
    "com.android.settings",
    "com.android.permissioncontroller",
    "com.eg.android.AlipayGphone",
    "com.unionpay",
)


class UiCommandError(ValueError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.message = message


@dataclass
class UiCommand:
    action: str
    selector: dict[str, Any] = field(default_factory=dict)
    x: float | None = None
    y: float | None = None
    x2: float | None = None
    y2: float | None = None
    text: str = ""
    duration_ms: int = 0
    wait_ms: int = 0
    package: str = ""

    def to_payload(self) -> dict:
        data: dict[str, Any] = {"action": self.action}
        if self.selector:
            data["selector"] = self.selector
        for key in ("x", "y", "x2", "y2"):
            value = getattr(self, key)
            if value is not None:
                data[key] = round(value, 4)
        if self.text:
            data["text"] = self.text
        if self.duration_ms:
            data["duration_ms"] = self.duration_ms
        if self.wait_ms:
            data["wait_ms"] = self.wait_ms
        if self.package:
            data["package"] = self.package
        return data


def _norm(value: Any, name: str) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        raise UiCommandError("bad_coordinate", f"{name} 必须是 0–1 的数字") from None
    if not (0.0 <= num <= 1.0):
        raise UiCommandError("bad_coordinate", f"{name} 超出 0–1")
    return num


def _check_text(text: str) -> str:
    if not text:
        raise UiCommandError("text_required", "type 动作必须带 text")
    if len(text) > MAX_TEXT:
        raise UiCommandError("text_too_long", f"文本超过 {MAX_TEXT} 字符")
    lowered = text.lower()
    for word in SENSITIVE_WORDS:
        if word in lowered:
            raise UiCommandError("sensitive_text", "文本含密码/支付类字样，拒绝远端输入")
    return text


def validate(raw: dict | bytes | str) -> UiCommand:
    """把外部 JSON 校验成可执行命令；不合法一律抛 UiCommandError。"""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", "ignore")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except json.JSONDecodeError:
            raise UiCommandError("bad_json", "body 不是合法 JSON") from None
    if not isinstance(raw, dict):
        raise UiCommandError("bad_payload", "body 必须是对象")

    action = str(raw.get("action", "")).strip().lower()
    if action not in ACTIONS:
        raise UiCommandError("unknown_action", f"不支持的动作：{action or '(空)'}")

    package = str(raw.get("package", "")).strip()
    if package and any(package.startswith(p) for p in DENY_PACKAGES):
        raise UiCommandError("package_denied", "该应用不允许被远端操作")

    selector = raw.get("selector") or {}
    if selector and not isinstance(selector, dict):
        raise UiCommandError("bad_selector", "selector 必须是对象")
    selector = {
        k: str(v)[:200]
        for k, v in selector.items()
        if k in ("text", "desc", "id", "class") and str(v)
    }

    cmd = UiCommand(action=action, selector=selector, package=package)

    if action in ("tap", "long_press"):
        has_point = raw.get("x") is not None and raw.get("y") is not None
        if not has_point and not selector:
            raise UiCommandError("target_required", "tap/long_press 需要 selector 或坐标")
        if has_point:
            cmd.x = _norm(raw.get("x"), "x")
            cmd.y = _norm(raw.get("y"), "y")
        if raw.get("duration_ms") is not None:
            try:
                duration = int(raw["duration_ms"])
            except (TypeError, ValueError):
                raise UiCommandError("bad_duration", "duration_ms 必须是整数") from None
            if not (0 <= duration <= MAX_DURATION_MS):
                raise UiCommandError("bad_duration", f"duration_ms 超出 0–{MAX_DURATION_MS}")
            cmd.duration_ms = duration

    elif action == "swipe":
        for name in ("x", "y", "x2", "y2"):
            if raw.get(name) is None:
                raise UiCommandError("target_required", "swipe 需要四个坐标")
            setattr(cmd, name, _norm(raw.get(name), name))
        if raw.get("duration_ms") is not None:
            cmd.duration_ms = max(0, min(MAX_DURATION_MS, int(raw["duration_ms"])))

    elif action == "type":
        cmd.text = _check_text(str(raw.get("text", "")))

    elif action == "read":
        if not selector and raw.get("full") is not True:
            raise UiCommandError(
                "target_required", "read 需要 selector，或显式 full=true 读整屏（会脱敏）"
            )

    elif action == "find":
        if not selector:
            raise UiCommandError("target_required", "find 需要 selector")

    elif action == "wait":
        try:
            wait_ms = int(raw.get("wait_ms", 0))
        except (TypeError, ValueError):
            raise UiCommandError("bad_wait", "wait_ms 必须是整数") from None
        if not (0 <= wait_ms <= MAX_WAIT_MS):
            raise UiCommandError("bad_wait", f"wait_ms 超出 0–{MAX_WAIT_MS}")
        cmd.wait_ms = wait_ms

    return cmd


class PhoneUiProxy:
    """把校验过的命令交给手机落地端；transport 由调用方注入（HTTP / WS / 队列都行）。"""

    def __init__(self, transport: Callable[[dict], dict]) -> None:
        self._transport = transport

    def send(self, payload: dict) -> dict:
        cmd = validate(payload.get("body") or b"{}")
        result = self._transport(cmd.to_payload()) or {}
        return {"action": cmd.action, "result": result}

    def bind(self, bridge) -> None:
        """把 phone.ui.* 全部挂到控制桥上（未注入 transport 前调用会 501）。"""
        for action in ACTIONS:
            bridge.register(f"phone.ui.{action}", self.send)


def register_commands() -> None:
    """占位：命令名登记在 control_bridge.DEFAULT_COMMANDS，这里只做一致性校验。"""
    from butler.core.remote.control_bridge import DEFAULT_COMMANDS

    for action in ACTIONS:
        name = f"phone.ui.{action}"
        if name not in DEFAULT_COMMANDS:  # pragma: no cover - 防御性检查
            raise RuntimeError(f"control_bridge 未登记命令：{name}")
