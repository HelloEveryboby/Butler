# -*- coding: utf-8 -*-
"""端到端加密信封与 API/Runner 安全配置测试。"""

import pytest

from butler.core.e2e_crypto import (
    E2EError,
    decrypt_payload,
    encrypt_payload,
    envelope_key_id,
    is_envelope,
)
from butler.core.config_model import ButlerConfig, load_config_from_env

SECRET = "unit-test-secret-0123456789abcdef"


class TestE2ECrypto:
    def test_roundtrip_json_payload(self):
        payload = {"module": "git", "action": "status", "text": "中文 ✓"}
        envelope = encrypt_payload(payload, SECRET, context="rest")

        assert is_envelope(envelope)
        assert envelope["alg"] == "AES-256-GCM"
        assert "ct" in envelope and "salt" in envelope and "nonce" in envelope
        assert decrypt_payload(envelope, SECRET, context="rest") == payload

    def test_wrong_secret_rejected(self):
        envelope = encrypt_payload({"ok": True}, SECRET)
        with pytest.raises(E2EError):
            decrypt_payload(envelope, "wrong-secret")

    def test_tampered_ciphertext_rejected(self):
        envelope = encrypt_payload({"ok": True}, SECRET)
        envelope["ct"] = envelope["ct"][:-4] + "AAAA"
        with pytest.raises(E2EError):
            decrypt_payload(envelope, SECRET)

    def test_expired_envelope_rejected(self):
        envelope = encrypt_payload({"ok": True}, SECRET)
        with pytest.raises(E2EError):
            decrypt_payload(envelope, SECRET, ttl=10, now=int(envelope["ts"]) + 11)

    def test_context_separation(self):
        envelope = encrypt_payload({"ok": True}, SECRET, context="rest")
        with pytest.raises(E2EError):
            decrypt_payload(envelope, SECRET, context="runner")

    def test_key_fingerprint_is_stable_and_not_secret(self):
        assert envelope_key_id(SECRET) == envelope_key_id(SECRET)
        assert SECRET not in envelope_key_id(SECRET)
        assert len(envelope_key_id(SECRET)) == 16

    def test_non_envelope_rejected(self):
        with pytest.raises(E2EError):
            decrypt_payload({"hello": "world"}, SECRET)


class TestSecurityConfig:
    def test_defaults(self):
        cfg = ButlerConfig()
        assert cfg.api_gateway.use_ssl is True
        assert cfg.api_gateway.e2e_enabled is True
        assert cfg.api_gateway.e2e_ttl_seconds == 300
        assert cfg.api_gateway.cors_origins
        assert cfg.runner_server.use_ssl is True
        assert cfg.runner_server.e2e_enabled is True

    def test_env_overrides(self, monkeypatch):
        monkeypatch.setenv("BUTLER_API_HOST", "0.0.0.0")
        monkeypatch.setenv("BUTLER_API_PORT", "5055")
        monkeypatch.setenv("BUTLER_API_USE_SSL", "false")
        monkeypatch.setenv("BUTLER_API_CORS_ORIGINS", "https://a.example, https://b.example")
        monkeypatch.setenv("BUTLER_API_E2E", "off")
        monkeypatch.setenv("BUTLER_RUNNER_USE_SSL", "0")
        monkeypatch.setenv("BUTLER_RUNNER_E2E", "yes")

        cfg = load_config_from_env()
        assert cfg.api_gateway.host == "0.0.0.0"
        assert cfg.api_gateway.port == 5055
        assert cfg.api_gateway.use_ssl is False
        assert cfg.api_gateway.cors_origins == ["https://a.example", "https://b.example"]
        assert cfg.api_gateway.e2e_enabled is False
        assert cfg.runner_server.use_ssl is False
        assert cfg.runner_server.e2e_enabled is True
