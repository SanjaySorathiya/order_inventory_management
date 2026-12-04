"""T12 application and request resource lifecycle checks."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def client():
    settings = Settings(_env_file=None, environment="test")
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_sync_fixture_runs_lifespan(client):
    assert client.app.state.upstream_client is not None
    assert client.get("/health").json() == {"status": "ok"}


def test_sync_fixture_closes_lifespan_resource():
    app = create_app(Settings(_env_file=None, environment="test"))

    with TestClient(app) as test_client:
        upstream_client = test_client.app.state.upstream_client
        assert upstream_client is not None
        assert test_client.get("/health").status_code == 200

    assert upstream_client.is_closed
    assert app.state.upstream_client is None


def test_yield_dependency_cleans_up_after_success(client):
    client.app.state.lifecycle_events = []

    response = client.get("/api/v1/dependencies/lifecycle/success")

    assert response.status_code == 200
    assert response.json() == {
        "resource": "request-resource",
        "handler": "success",
    }
    assert client.app.state.lifecycle_events == [
        {"resource": "request-resource", "phase": "opened"},
        {"resource": "request-resource", "phase": "closed"},
    ]


def test_yield_dependency_cleans_up_after_handler_failure(client):
    client.app.state.lifecycle_events = []

    with TestClient(client.app, raise_server_exceptions=False) as failure_client:
        response = failure_client.get("/api/v1/dependencies/lifecycle/failure")

    assert response.status_code == 500
    assert client.app.state.lifecycle_events == [
        {"resource": "request-resource", "phase": "opened"},
        {"resource": "request-resource", "phase": "closed"},
    ]


@pytest.mark.asyncio
async def test_async_httpx_transport_runs_explicit_lifespan():
    app = create_app(Settings(_env_file=None, environment="test"))
    transport = httpx.ASGITransport(app=app)

    async with app.router.lifespan_context(app):
        upstream_client = app.state.upstream_client
        assert upstream_client is not None
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://t12.local",
        ) as test_client:
            response = await test_client.get("/health")
            assert response.status_code == 200
            assert response.json() == {"status": "ok"}

    assert upstream_client.is_closed
    assert app.state.upstream_client is None
