import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from butler.core.e2e_crypto import E2EError, decrypt_payload, encrypt_payload  # noqa: E402

SECRET = "remote-pwa-unit-test-secret-0123456789"


class FakeAgent:
    def __init__(self):
        self.calls = []

    def run_task(self, message, session_id=None, resume=False):
        self.calls.append((message, session_id, resume))
        return {
            "id": "task_remote",
            "status": "completed",
            "response": f"本地回复: {message}",
            "session_id": session_id,
            "turns": 1,
        }


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("BUTLER_API_TOKEN", SECRET)
    monkeypatch.delenv("BUTLER_API_E2E_SECRET", raising=False)
    from butler.core import api

    monkeypatch.setattr(api, "_expected_api_token", lambda: SECRET)
    agent = FakeAgent()
    api.app.state.remote_agent = agent
    return TestClient(api.app), agent


def auth():
    return {"Authorization": f"Bearer {SECRET}"}


def test_remote_pwa_shell_and_service_worker_are_served(client):
    http, _agent = client

    page = http.get("/remote")
    assert page.status_code == 200
    assert 'id="chat-form"' in page.text
    assert "/remote/static/remote.js" in page.text
    assert http.get("/remote/").status_code == 200

    manifest = http.get("/remote/static/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.json()["start_url"] == "/remote"

    worker = http.get("/remote-sw.js")
    assert worker.status_code == 200
    assert worker.headers["service-worker-allowed"] == "/remote"
    assert "/api/" in worker.text


def test_remote_chat_roundtrip_uses_local_agent(client):
    http, agent = client
    envelope = encrypt_payload(
        {"message": "  你好 Butler  ", "session_id": "phone-1", "resume": True},
        SECRET,
        context="rest",
    )

    response = http.post("/api/e2e/chat", json=envelope, headers=auth())

    assert response.status_code == 200
    result = decrypt_payload(response.json(), SECRET, context="rest")
    assert result["response"] == "本地回复: 你好 Butler"
    assert result["status"] == "completed"
    assert agent.calls == [("你好 Butler", "phone-1", True)]


def test_remote_chat_rejects_plaintext_and_empty_message(client):
    http, agent = client

    plaintext = http.post("/api/e2e/chat", json={"message": "hello"}, headers=auth())
    assert plaintext.status_code == 400

    envelope = encrypt_payload({"message": "  "}, SECRET, context="rest")
    empty = http.post("/api/e2e/chat", json=envelope, headers=auth())
    assert empty.status_code == 200
    result = decrypt_payload(empty.json(), SECRET, context="rest")
    assert result["status"] == "invalid"
    assert agent.calls == []


def test_remote_chat_requires_auth(client):
    http, _agent = client
    envelope = encrypt_payload({"message": "hello"}, SECRET, context="rest")

    response = http.post(
        "/api/e2e/chat",
        json=envelope,
        headers={"Authorization": "Bearer wrong-token"},
    )

    assert response.status_code in (401, 403)


def test_remote_supports_separate_e2e_secret(client, monkeypatch):
    http, agent = client
    relay_visible_token = SECRET
    private_e2e_secret = "not-sent-to-relay-e2e-secret-987654321"
    monkeypatch.setenv("BUTLER_API_E2E_SECRET", private_e2e_secret)
    envelope = encrypt_payload({"message": "只给本地 Butler"}, private_e2e_secret, context="rest")

    response = http.post("/api/e2e/chat", json=envelope, headers=auth())

    assert response.status_code == 200
    result = decrypt_payload(response.json(), private_e2e_secret, context="rest")
    assert result["response"] == "本地回复: 只给本地 Butler"
    assert agent.calls[-1][0] == "只给本地 Butler"
    with pytest.raises(E2EError):
        decrypt_payload(envelope, relay_visible_token, context="rest")
