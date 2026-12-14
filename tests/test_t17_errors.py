"""T17 correlation, middleware, and consistent exception contract tests."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def client():
    settings = Settings(_env_file=None, environment="test")
    with TestClient(create_app(settings)) as test_client:
        login = test_client.post(
            "/api/v1/auth/token",
            data={"username": "admin", "password": "password", "grant_type": "password"},
        )
        test_client.headers.update(
            {"Authorization": f"Bearer {login.json()['access_token']}"}
        )
        yield test_client


def test_correlation_id_is_generated_and_returned(client) -> None:
    response = client.get("/health")
    request_id = response.headers["X-Request-ID"]
    assert len(request_id) >= 32


def test_valid_client_request_id_is_reused_but_invalid_is_ignored(client) -> None:
    valid = client.get("/health", headers={"X-Request-ID": "valid_request-17"})
    invalid = client.get("/health", headers={"X-Request-ID": "bad id"})
    assert valid.headers["X-Request-ID"] == "valid_request-17"
    assert invalid.headers["X-Request-ID"] != "bad id"


def test_validation_and_not_found_errors_use_standard_envelope(client) -> None:
    validation = client.get("/api/v1/inventory/0")
    missing = client.get("/api/v1/inventory/999")
    assert validation.status_code == 422
    assert validation.headers["X-Request-ID"]
    assert validation.json()["error"]["code"] == "validation_error"
    assert validation.json()["error"]["fields"]
    assert missing.status_code == 404
    assert missing.headers["X-Request-ID"]
    assert missing.json()["error"]["code"] == "inventory_item_not_found"


def test_domain_conflict_and_method_not_allowed_use_standard_envelope(client) -> None:
    payload = {
        "sku": "T17-001",
        "name": "T17 item",
        "unit_price_minor": 100,
        "stock": 1,
    }
    first = client.post("/api/v1/inventory", json=payload)
    duplicate = client.post("/api/v1/inventory", json=payload)
    unsupported = client.post("/health")
    assert first.status_code == 201
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_sku"
    assert unsupported.status_code == 405
    assert unsupported.headers["allow"] == "GET"
    assert unsupported.json()["error"]["code"] == "http_error"
    assert unsupported.headers["X-Request-ID"]


def test_unexpected_failure_is_generic_and_correlated() -> None:
    app = create_app(Settings(_env_file=None, environment="test"))

    @app.get("/unexpected-t17")
    async def unexpected():
        raise RuntimeError("sensitive implementation detail")

    with TestClient(app, raise_server_exceptions=False) as test_client:
        login = test_client.post(
            "/api/v1/auth/token",
            data={"username": "admin", "password": "password", "grant_type": "password"},
        )
        assert login.status_code == 200
        response = test_client.get("/unexpected-t17")

    assert response.status_code == 500
    assert response.headers["X-Request-ID"]
    assert response.json() == {
        "error": {
            "code": "internal_server_error",
            "message": "An unexpected internal error occurred.",
        }
    }
    assert "sensitive implementation detail" not in response.text
