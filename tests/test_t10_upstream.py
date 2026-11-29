"""T10 reusable AsyncClient and upstream failure-contract checks."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def client():
    settings = Settings(
        _env_file=None,
        environment="test",
        upstream_url="https://upstream.example.test/status",
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def replace_upstream_transport(client, handler):
    client.app.state.upstream_client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    )


def test_upstream_success_returns_status_and_json(client):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://upstream.example.test/status"
        return httpx.Response(200, json={"ok": True})

    replace_upstream_transport(client, handler)
    response = client.get("/api/v1/upstream")

    assert response.status_code == 200
    assert response.json() == {
        "upstream_status": 200,
        "body": {"ok": True},
    }


def test_upstream_timeout_uses_structured_504(client):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("slow upstream", request=request)

    replace_upstream_transport(client, handler)
    response = client.get("/api/v1/upstream")

    assert response.status_code == 504
    assert response.json()["detail"]["code"] == "upstream_timeout"


def test_upstream_http_error_uses_structured_502(client):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "busy"})

    replace_upstream_transport(client, handler)
    response = client.get("/api/v1/upstream")

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "upstream_http_error"
