# -*- coding: utf-8 -*-
"""REST API 端到端加密端点测试。"""

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from butler.core.e2e_crypto import decrypt_payload, encrypt_payload  # noqa: E402

SECRET = "api-e2e-unit-test-secret-0123456789"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("BUTLER_API_TOKEN", SECRET)
    monkeypatch.delenv("BUTLER_API_E2E_SECRET", raising=False)
    from butler.core import api

    # 避免 SecretVault 中旧的 token 覆盖测试值
    monkeypatch.setattr(api, "_expected_api_token", lambda: SECRET)
    return TestClient(api.app)


def _auth():
    return {"Authorization": f"Bearer {SECRET}"}


def test_e2e_info(client):
    resp = client.get("/api/e2e/info", headers=_auth())
    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is True
    assert body["alg"] == "AES-256-GCM"
    assert body["key_id"]


def test_e2e_exec_roundtrip(client):
    envelope = encrypt_payload(
        {"query": "status", "limit": 1}, SECRET, context="rest"
    )
    resp = client.post("/api/e2e/exec/cmd/lookup", json=envelope, headers=_auth())
    assert resp.status_code == 200
    result = decrypt_payload(resp.json(), SECRET, context="rest")
    assert "commands" in result


def test_e2e_rejects_plaintext(client):
    resp = client.post("/api/e2e/exec/cmd/lookup", json={"query": "x"},
                       headers=_auth())
    assert resp.status_code == 400


def test_e2e_rejects_wrong_token(client):
    envelope = encrypt_payload({"query": "x"}, SECRET, context="rest")
    resp = client.post(
        "/api/e2e/exec/cmd/lookup",
        json=envelope,
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert resp.status_code in (401, 403)
