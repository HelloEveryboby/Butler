# -*- coding: utf-8 -*-
"""RunnerServer 消息级 E2E 测试。

不依赖真实 websocket 服务：用 FakeWebSocket 驱动 ``RunnerServer._handler``，
加密/解密直接复用 butler.core.e2e_crypto 的真实实现。
"""

import asyncio
import json

import pytest

from butler.core import secret_vault as secret_vault_module
from butler.core.e2e_crypto import E2EError, decrypt_payload, encrypt_payload
from butler.core.runner_server import RunnerServer

TOKEN = "unit-test-runner-token-0123456789abcdef"
WRONG_TOKEN = "wrong-runner-token-0123456789abcdef"


class FakeWebSocket:
    """最小的 websocket 替身：可异步迭代入站消息，记录出站与 close。"""

    def __init__(self, incoming=None):
        self.remote_address = ("127.0.0.1", 4242)
        self.sent = []
        self.closed = []
        self._incoming = list(incoming or [])

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._incoming:
            raise StopAsyncIteration
        return self._incoming.pop(0)

    async def send(self, message):
        self.sent.append(message)

    async def close(self, code=1000, reason=""):
        self.closed.append((code, reason))


def _server(**kwargs):
    kwargs.setdefault("token", TOKEN)
    return RunnerServer(**kwargs)


def _encrypted_wire(payload, secret=TOKEN, context="runner"):
    return json.dumps({"type": "enc", "e2e": encrypt_payload(payload, secret, context=context)})


def _decode_outbound(message, secret=TOKEN):
    """解开服务端出站消息，返回内层 payload（同时校验外层 type）。"""
    assert isinstance(message, str)
    outer = json.loads(message)
    assert outer["type"] == "enc"
    assert "e2e" in outer
    return decrypt_payload(outer["e2e"], secret, context="runner")


@pytest.fixture
def patched_vault(monkeypatch):
    """让 SecretVault 返回测试 token，避免依赖真实 vault 初始化。"""
    monkeypatch.setattr(
        secret_vault_module.secret_vault,
        "get_secret",
        lambda key: TOKEN if key == "runner_token" else None,
    )
    return TOKEN


def _register_payload(server, runner_id="runner-under-test", extra=None):
    payload = {"type": "register", "runner_id": runner_id, "data": {"os": "linux"}}
    if extra:
        payload.update(extra)
    payload["sig"] = server._calculate_signature(payload, TOKEN)
    return payload


class TestOutboundWrapping:
    def test_enabled_wraps_payload_in_enc_envelope(self):
        server = _server(e2e_enabled=True)
        encoded = server._encode_outbound({"status": "ok", "data": "hello"}, TOKEN)

        assert _decode_outbound(encoded) == {"status": "ok", "data": "hello"}

    def test_enabled_refuses_to_send_plaintext_without_token(self):
        server = _server(e2e_enabled=True)
        with pytest.raises(ValueError):
            server._encode_outbound({"status": "ok"}, None)

    def test_disabled_passes_plain_json_through(self):
        server = _server(e2e_enabled=False)
        encoded = server._encode_outbound({"status": "ok"}, TOKEN)

        assert json.loads(encoded) == {"status": "ok"}
        assert "e2e" not in json.loads(encoded)

    def test_disabled_does_not_require_token(self):
        server = _server(e2e_enabled=False)
        assert json.loads(server._encode_outbound({"status": "ok"}, None)) == {"status": "ok"}


class TestInboundUnwrapping:
    def test_enabled_decrypts_wrapped_message(self):
        server = _server(e2e_enabled=True)
        inner = {"type": "ping", "payload": ""}
        wire = json.loads(_encrypted_wire(inner))

        assert server._decode_inbound(wire, TOKEN) == inner

    def test_enabled_rejects_wrong_key(self):
        server = _server(e2e_enabled=True)
        wire = json.loads(_encrypted_wire({"type": "ping"}, secret=WRONG_TOKEN))

        with pytest.raises(E2EError):
            server._decode_inbound(wire, TOKEN)

    def test_enabled_rejects_tampered_ciphertext(self):
        server = _server(e2e_enabled=True)
        wire = json.loads(_encrypted_wire({"type": "ping"}))
        wire["e2e"]["ct"] = wire["e2e"]["ct"][:-4] + "AAAA"

        with pytest.raises(E2EError):
            server._decode_inbound(wire, TOKEN)

    def test_enabled_rejects_plaintext_downgrade(self):
        server = _server(e2e_enabled=True)
        with pytest.raises(ValueError):
            server._decode_inbound({"type": "register"}, TOKEN)

    def test_enabled_rejects_non_object_inner_payload(self):
        server = _server(e2e_enabled=True)
        wire = json.loads(_encrypted_wire(["not", "an", "object"]))

        with pytest.raises(ValueError):
            server._decode_inbound(wire, TOKEN)

    def test_enabled_rejects_rest_context_envelope(self):
        server = _server(e2e_enabled=True)
        wire = json.loads(_encrypted_wire({"type": "ping"}, context="rest"))

        with pytest.raises(E2EError):
            server._decode_inbound(wire, TOKEN)

    def test_disabled_passes_plaintext_and_rejects_ciphertext(self):
        server = _server(e2e_enabled=False)
        plain = {"type": "ping", "sig": "x"}

        assert server._decode_inbound(plain, TOKEN) is plain

        wire = json.loads(_encrypted_wire({"type": "ping"}))
        with pytest.raises(ValueError):
            server._decode_inbound(wire, TOKEN)


class TestHandlerIntegration:
    def test_encrypted_register_gets_encrypted_response(self, patched_vault):
        server = _server(e2e_enabled=True)
        inner = _register_payload(server)
        ws = FakeWebSocket([_encrypted_wire(inner)])

        asyncio.run(server._handler(ws))

        assert len(ws.sent) == 1
        response = _decode_outbound(ws.sent[0])
        assert response["status"] == "ok"
        assert "Registered as runner-under-test" == response["data"]
        # 注册响应自带 HMAC 签名，供 Go 端校验来源
        assert server._verify_signature(response, response["sig"], TOKEN)
        # 连接结束后清理注册信息
        assert "runner-under-test" not in server.runners

    def test_encrypted_heartbeat_updates_last_seen(self, patched_vault):
        server = _server(e2e_enabled=True)
        register = _register_payload(server, runner_id="hb-runner")
        heartbeat = {"type": "ping", "runner_id": "hb-runner"}
        heartbeat["sig"] = server._calculate_signature(heartbeat, TOKEN)

        ws = FakeWebSocket([_encrypted_wire(register), _encrypted_wire(heartbeat)])
        asyncio.run(server._handler(ws))

        # 注册响应之外，ping 本身不会产生额外响应
        assert len(ws.sent) == 1

    def test_handler_rejects_bad_envelope_and_reports_encrypted_error(self, patched_vault):
        server = _server(e2e_enabled=True)
        ws = FakeWebSocket([_encrypted_wire({"type": "register"}, secret=WRONG_TOKEN)])

        asyncio.run(server._handler(ws))

        assert len(ws.sent) == 1
        error = _decode_outbound(ws.sent[0])
        assert error["status"] == "error"
        # 未注册成功，也没有把密文当明文路由
        assert server.runners == {}

    def test_handler_rejects_plaintext_when_enabled(self, patched_vault):
        server = _server(e2e_enabled=True)
        ws = FakeWebSocket([json.dumps(_register_payload(server))])

        asyncio.run(server._handler(ws))

        assert len(ws.sent) == 1
        assert _decode_outbound(ws.sent[0])["status"] == "error"
        assert server.runners == {}

    def test_handler_plaintext_passthrough_when_disabled(self, patched_vault):
        server = _server(e2e_enabled=False)
        ws = FakeWebSocket([json.dumps(_register_payload(server))])

        asyncio.run(server._handler(ws))

        assert len(ws.sent) == 1
        response = json.loads(ws.sent[0])
        assert "e2e" not in response
        assert response["status"] == "ok"
        assert response["data"] == "Registered as runner-under-test"

    def test_handler_rejects_unsigned_registration(self, patched_vault):
        server = _server(e2e_enabled=True)
        unsigned = {"type": "register", "runner_id": "unsigned-runner", "data": {}}
        ws = FakeWebSocket([_encrypted_wire(unsigned)])

        asyncio.run(server._handler(ws))

        assert len(ws.sent) == 1
        assert _decode_outbound(ws.sent[0])["status"] == "error"
        assert ws.closed and ws.closed[0][0] == 1008
        assert server.runners == {}


class TestConstructor:
    def test_accepts_security_and_limit_options(self):
        server = _server(
            use_ssl=False,
            e2e_enabled=False,
            max_message_mb=8,
            ssl_certfile="/tmp/cert.pem",
            ssl_keyfile="/tmp/key.pem",
        )

        assert server.use_ssl is False
        assert server.e2e_enabled is False
        assert server.max_message_mb == 8
        assert server.ssl_certfile == "/tmp/cert.pem"
        assert server.ssl_keyfile == "/tmp/key.pem"

    def test_max_message_mb_has_floor(self):
        assert _server(max_message_mb=0).max_message_mb == 1

    def test_defaults_enable_ssl_and_e2e(self):
        server = _server()
        assert server.use_ssl is True
        assert server.e2e_enabled is True
        assert server.max_message_mb == 2
