"""Shared integration fixtures using the ASGI lifespan explicitly."""

import httpx
import pytest
import pytest_asyncio

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    return Settings(_env_file=None, environment="test")


@pytest_asyncio.fixture
async def async_app(test_settings: Settings):
    app = create_app(test_settings)
    async with app.router.lifespan_context(app):
        yield app
        app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def async_client(async_app):
    transport = httpx.ASGITransport(app=async_app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test.local",
    ) as client:
        yield client
