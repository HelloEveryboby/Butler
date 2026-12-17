"""手机无障碍命令：白名单、坐标归一化、敏感词与敏感包拦截、转发。"""

from __future__ import annotations

import pytest

from butler.core.remote.control_bridge import ControlBridge, sign
from butler.core.remote.ui_command import (
    ACTIONS,
    PhoneUiProxy,
    UiCommandError,
    validate,
)


def _bridge_with_proxy(sent: list) -> ControlBridge:
    bridge = ControlBridge({"phone": "k"})
    PhoneUiProxy(lambda cmd: sent.append(cmd) or {"ok": True}).bind(bridge)
    return bridge


def _headers(seq: int, path: str, body: bytes = b"") -> dict:
    return {"Authorization": f"BTL phone:{seq}:{sign('k', 'POST', path, 'phone', seq, body)}"}


# ---------------------------------------------------------------- 校验


def test_tap_by_selector():
    cmd = validate({"action": "tap", "selector": {"text": "发送"}})
    assert cmd.action == "tap"
    assert cmd.to_payload()["selector"] == {"text": "发送"}


def test_tap_by_point():
    cmd = validate({"action": "tap", "x": 0.5, "y": 0.25})
    assert cmd.to_payload()["x"] == 0.5


def test_tap_needs_target():
    with pytest.raises(UiCommandError) as err:
        validate({"action": "tap"})
    assert err.value.code == "target_required"


def test_pixel_coordinates_rejected():
    with pytest.raises(UiCommandError) as err:
        validate({"action": "tap", "x": 540, "y": 1200})
    assert err.value.code == "bad_coordinate"


def test_unknown_action_rejected():
    with pytest.raises(UiCommandError) as err:
        validate({"action": "shell"})
    assert err.value.code == "unknown_action"


def test_swipe_needs_four_points():
    with pytest.raises(UiCommandError):
        validate({"action": "swipe", "x": 0.1, "y": 0.2})
    cmd = validate(
        {"action": "swipe", "x": 0.1, "y": 0.9, "x2": 0.1, "y2": 0.2, "duration_ms": 300}
    )
    assert cmd.duration_ms == 300


def test_type_rejects_sensitive_text():
    with pytest.raises(UiCommandError) as err:
        validate({"action": "type", "text": "我的密码是123456"})
    assert err.value.code == "sensitive_text"


def test_type_rejects_long_text():
    with pytest.raises(UiCommandError) as err:
        validate({"action": "type", "text": "字" * 600})
    assert err.value.code == "text_too_long"


def test_type_ok():
    assert validate({"action": "type", "text": "明天八点提醒我"}).text == "明天八点提醒我"


def test_denied_package():
    with pytest.raises(UiCommandError) as err:
        validate({"action": "tap", "x": 0.5, "y": 0.5, "package": "com.android.settings"})
    assert err.value.code == "package_denied"


def test_read_requires_selector_or_full():
    with pytest.raises(UiCommandError):
        validate({"action": "read"})
    assert validate({"action": "read", "full": True}).action == "read"


def test_wait_bounds():
    assert validate({"action": "wait", "wait_ms": 1500}).wait_ms == 1500
    with pytest.raises(UiCommandError):
        validate({"action": "wait", "wait_ms": 999999})


def test_bad_json():
    with pytest.raises(UiCommandError) as err:
        validate(b"not json")
    assert err.value.code == "bad_json"


# ---------------------------------------------------------------- 端到端


def test_bridge_forwards_valid_command():
    sent: list = []
    bridge = _bridge_with_proxy(sent)
    path = "/control/phone.ui.tap"
    body = b'{"action":"tap","selector":{"text":"\xe5\x8f\x91\xe9\x80\x81"}}'
    reply = bridge.handle("POST", path, _headers(1, path, body), body)
    assert reply.status == 200
    assert sent[0]["action"] == "tap"
    assert sent[0]["selector"]["text"] == "发送"


def test_bridge_blocks_dangerous_command():
    sent: list = []
    bridge = _bridge_with_proxy(sent)
    path = "/control/phone.ui.type"
    body = '{"action":"type","text":"验证码 8899"}'.encode()
    reply = bridge.handle("POST", path, _headers(1, path, body), body)
    assert reply.status == 500  # 校验异常被收敛成 handler_failed，不回显原因
    assert sent == []


def test_all_actions_bound():
    bridge = _bridge_with_proxy([])
    # 1 条内置（link.status）+ 每个无障碍动作各一条
    assert bridge.stats()["commands"] == 1 + len(ACTIONS)
