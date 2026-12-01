"""T11 dependency graphs, caching, and override behavior."""

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_application_settings, get_dependency_leaf
from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def client():
    settings = Settings(_env_file=None, environment="test")
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_dependency_graph_reuses_cached_leaf_but_fresh_dependency_runs_again(client):
    response = client.get("/api/v1/dependencies/cache")

    assert response.status_code == 200
    assert response.json() == {
        "cached_a": "cached:leaf",
        "cached_b": "cached:leaf",
        "fresh": "fresh:leaf",
        "leaf_evaluations": 2,
    }


def test_application_dependency_override_is_applied_and_cleared(client):
    override_settings = Settings(
        _env_file=None,
        environment="test",
        app_name="Overridden application",
    )
    client.app.dependency_overrides[get_application_settings] = (
        lambda: override_settings
    )

    try:
        response = client.get("/api/v1/dependencies/cache")
        assert response.status_code == 200
    finally:
        client.app.dependency_overrides.clear()

    assert get_application_settings not in client.app.dependency_overrides


def test_dependency_override_can_replace_leaf(client):
    client.app.dependency_overrides[get_dependency_leaf] = lambda: "override"

    try:
        response = client.get("/api/v1/dependencies/cache")
        assert response.status_code == 200
        assert response.json()["cached_a"] == "cached:override"
        assert response.json()["fresh"] == "fresh:override"
    finally:
        client.app.dependency_overrides.clear()
