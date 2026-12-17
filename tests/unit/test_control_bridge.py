"""远程控制桥：白名单、签名、重放、异常收敛。"""

from __future__ import annotations

import pytest

from butler.core.remote.control_bridge import ControlBridge, sign

CLIENT = "phone"
SECRET = "s3cret"


def _bridge(**kwargs) -> ControlBridge:
    bridge = ControlBridge({CLIENT: SECRET}, **kwargs)
    return bridge


def _auth(
    seq: int,
    path: str = "/control/link.status",
    method: str = "GET",
    body: bytes = b"",
    secret: str = SECRET,
    client: str = CLIENT,
) -> dict:
    return {"Authorization": f"BTL {client}:{seq}:{sign(secret, method, path, client, seq, body)}"}


def test_status_command_ok():
    bridge = _bridge()
    reply = bridge.handle("GET", "/control/link.status", _auth(1))
    assert reply.status == 200
    assert reply.payload["reachable"] is True


def test_missing_authorization():
    bridge = _bridge()
    assert bridge.handle("GET", "/control/link.status", {}).status == 401


def test_anonymous_allowed_when_enabled():
    bridge = _bridge(allow_anonymous=True)
    assert bridge.handle("GET", "/control/link.status", {}).status == 200


def test_bad_signature():
    bridge = _bridge()
    headers = {"Authorization": f"BTL {CLIENT}:1:{'0' * 64}"}
    reply = bridge.handle("GET", "/control/link.status", headers)
    assert reply.status == 401
    assert reply.payload["err"] == "bad_signature"


def test_unknown_client():
    bridge = _bridge()
    reply = bridge.handle("GET", "/control/link.status", _auth(1, client="stranger"))
    assert reply.status == 403


def test_replay_rejected():
    bridge = _bridge()
    assert bridge.handle("GET", "/control/link.status", _auth(5)).status == 200
    replay = bridge.handle("GET", "/control/link.status", _auth(5))
    assert replay.status == 409
    assert replay.payload["err"] == "replay"


def test_unknown_command_404():
    bridge = _bridge()
    assert bridge.handle("GET", "/control/rm.rf", _auth(1)).status == 404


def test_path_prefix_required():
    bridge = _bridge()
    assert bridge.handle("GET", "/admin", _auth(1)).status == 404


def test_registered_but_unbound():
    bridge = _bridge()
    reply = bridge.handle(
        "POST",
        "/control/m35.record.start",
        _auth(1, path="/control/m35.record.start", method="POST"),
    )
    assert reply.status == 501


def test_register_and_call():
    bridge = _bridge()
    calls = []

    def handler(payload):
        calls.append(payload["client"])
        return {"ok": True}

    bridge.register("m35.record.start", handler)
    path = "/control/m35.record.start"
    reply = bridge.handle("POST", path, _auth(1, path=path, method="POST"))
    assert reply.status == 200
    assert calls == [CLIENT]


def test_register_rejects_unknown_command():
    bridge = _bridge()
    with pytest.raises(ValueError):
        bridge.register("shell.exec", lambda _p: {})


def test_handler_exception_is_opaque():
    bridge = _bridge()

    def boom(_payload):
        raise RuntimeError("internal path /etc/passwd")

    bridge.register("m35.speak", boom)
    path = "/control/m35.speak"
    reply = bridge.handle("POST", path, _auth(1, path=path, method="POST"))
    assert reply.status == 500
    assert "passwd" not in str(reply.payload)


def test_body_too_large():
    bridge = _bridge()
    assert bridge.handle("POST", "/control/link.status", {}, b"x" * (256 * 1024 + 1)).status == 413


def test_body_is_signed():
    bridge = _bridge()
    bridge.register("host.session.status", lambda _p: {"ok": True})
    path = "/control/host.session.status"
    body = b'{"ask":"status"}'
    assert (
        bridge.handle("POST", path, _auth(1, path=path, method="POST", body=body), body).status
        == 200
    )
    # 换 body 不换签名必须失败
    tampered = bridge.handle(
        "POST", path, _auth(2, path=path, method="POST", body=body), b'{"ask":"x"}'
    )
    assert tampered.status == 401


def test_commands_listing_and_stats():
    bridge = _bridge()
    listed = {item["command"] for item in bridge.commands()}
    assert "m35.record.start" in listed
    assert bridge.stats()["clients"] == 1
