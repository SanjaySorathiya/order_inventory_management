import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def client():
    settings = Settings(_env_file=None, environment="test")
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def login(client, username: str) -> str:
    response = client.post(
        "/api/v1/auth/token",
        data={"username": username, "password": "password", "grant_type": "password"},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def test_customer_is_forbidden_from_inventory_administration(client) -> None:
    token = login(client, "customer")
    response = client.post(
        "/api/v1/inventory",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "sku": "T16-001",
            "name": "T16 item",
            "unit_price_minor": 100,
            "stock": 1,
        },
    )
    assert response.status_code == 403
    assert response.headers.get("www-authenticate") is None


def test_admin_can_administrate_inventory(client) -> None:
    token = login(client, "admin")
    response = client.post(
        "/api/v1/inventory",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "sku": "T16-002",
            "name": "T16 item",
            "unit_price_minor": 100,
            "stock": 1,
        },
    )
    assert response.status_code == 201


def test_missing_and_invalid_tokens_return_401_on_protected_routes(client) -> None:
    missing = client.post(
        "/api/v1/inventory",
        json={
            "sku": "T16-003",
            "name": "T16 item",
            "unit_price_minor": 100,
            "stock": 1,
        },
    )
    invalid = client.post(
        "/api/v1/inventory",
        headers={"Authorization": "Bearer malformed"},
        json={
            "sku": "T16-004",
            "name": "T16 item",
            "unit_price_minor": 100,
            "stock": 1,
        },
    )
    assert missing.status_code == 401
    assert missing.headers["www-authenticate"] == "Bearer"
    assert invalid.status_code == 401
    assert invalid.headers["www-authenticate"] == "Bearer"


def test_inactive_login_is_403_and_cors_is_explicit(client) -> None:
    login_response = client.post(
        "/api/v1/auth/token",
        data={"username": "inactive", "password": "password", "grant_type": "password"},
    )
    assert login_response.status_code == 403

    permitted = client.options(
        "/api/v1/inventory",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert permitted.status_code == 200
    assert permitted.headers["access-control-allow-origin"] == "http://localhost:3000"

    disallowed = client.get(
        "/api/v1/inventory",
        headers={"Origin": "https://disallowed.example"},
    )
    assert "access-control-allow-origin" not in disallowed.headers
