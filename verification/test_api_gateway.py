from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import butler.core.api as api_module
from butler.core.api import app
from butler.core.secret_vault import SecretVault

client = TestClient(app)


@pytest.fixture(autouse=True)
def setup_vault(tmp_path, monkeypatch):
    import butler.core.secret_vault as secret_vault_module

    vault = SecretVault(str(tmp_path / "secrets.db"))
    vault.initialize("testmasterpassword")
    monkeypatch.setattr(secret_vault_module, "secret_vault", vault)
    monkeypatch.setattr(api_module, "secret_vault", vault)
    return vault


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_sensor_data_unauthorized():
    # Attempting to post sensor data without authorization header should fail with 401
    response = client.post("/sensor/data", json={"sensor": "distance", "value": 30})
    assert response.status_code == 401


def test_sensor_data_invalid_token():
    # Attempting to post with an invalid bearer token should fail with 401
    headers = {"Authorization": "Bearer invalid_token"}
    response = client.post(
        "/sensor/data", json={"sensor": "distance", "value": 30}, headers=headers
    )
    assert response.status_code == 401


def test_sensor_data_authorized(monkeypatch, setup_vault):
    # Get the token generated in vault
    token = setup_vault.get_secret("rest_api_bearer_token")
    assert token is not None

    # Mock SensingAPI and initialize
    mock_sensing_api = MagicMock()
    monkeypatch.setattr(api_module, "sensing_api", mock_sensing_api)

    # Post with valid token
    headers = {"Authorization": f"Bearer {token}"}
    response = client.post(
        "/sensor/data", json={"sensor": "distance", "value": 45}, headers=headers
    )

    assert response.status_code == 200
    assert response.json()["status"] == "success"

    # Verify that the sensing_api process_sensor_data was called
    mock_sensing_api.process_sensor_data.assert_called_once()
