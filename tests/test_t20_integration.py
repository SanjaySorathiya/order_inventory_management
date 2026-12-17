"""T20 integration-fixture and API-documentation consolidation checks."""

import pytest

from app.api.deps import get_application_settings


@pytest.mark.asyncio
async def test_async_client_runs_explicit_lifespan_and_cleans_overrides(
    async_app,
    async_client,
) -> None:
    assert async_app.state.upstream_client is not None
    response = await async_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Request-ID"]

    marker = object()
    async_app.dependency_overrides[get_application_settings] = lambda: marker
    assert async_app.dependency_overrides[get_application_settings]() is marker
    async_app.dependency_overrides.clear()
    assert get_application_settings not in async_app.dependency_overrides


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/openapi.json", 200),
        ("/docs", 200),
        ("/redoc", 200),
    ],
)
async def test_documentation_endpoints_are_served(
    async_client,
    path: str,
    status: int,
) -> None:
    response = await async_client.get(path)
    assert response.status_code == status


@pytest.mark.asyncio
async def test_openapi_matches_live_auth_and_tracking_contract(async_client) -> None:
    response = await async_client.get("/openapi.json")
    assert response.status_code == 200
    spec = response.json()

    assert spec["components"]["securitySchemes"]["OAuth2PasswordBearer"] == {
        "type": "oauth2",
        "flows": {"password": {"scopes": {}, "tokenUrl": "/api/v1/auth/token"}},
    }
    events = spec["paths"]["/api/v1/orders/{order_id}/events"]["get"]
    assert events["tags"] == ["Orders"]
    assert events["responses"]["200"]["content"]["text/event-stream"]
