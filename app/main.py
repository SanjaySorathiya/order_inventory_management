"""ASGI entry point, versioned routers, and the public liveness endpoint."""

from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError

from app.api.deps import get_application_settings
from app.api.errors import validation_error_response
from app.api.v1 import router
from app.core.config import Settings, get_settings
from app.db.session import create_database_engine, create_sessionmaker
from app.services.inventory import InventoryStore


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build an application with fresh temporary inventory and validated settings."""
    if settings is None:
        settings = get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        timeout = httpx.Timeout(settings.upstream_timeout_seconds)
        limits = httpx.Limits(
            max_connections=settings.upstream_max_connections,
            max_keepalive_connections=settings.upstream_max_keepalive_connections,
        )
        engine = create_database_engine(settings)
        session_factory = create_sessionmaker(engine)
        application.state.db_engine = engine
        application.state.db_session_factory = session_factory
        async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
            application.state.upstream_client = client
            try:
                yield
            finally:
                application.state.upstream_client = None
                await engine.dispose()
                application.state.db_engine = None
                application.state.db_session_factory = None

    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        debug=settings.debug,
        dependencies=[Depends(get_application_settings)],
        description=(
            "T03 learning API: inventory uses process-local memory. "
            "Inventory writes are unauthenticated in development/test and disabled "
            "in production until T15-T16. Auth and order routes return 501."
        ),
        lifespan=lifespan,
    )
    application.add_exception_handler(RequestValidationError, validation_error_response)
    application.state.settings = settings
    application.state.inventory_store = InventoryStore()
    application.state.lifecycle_events = []
    application.include_router(router)

    @application.get(
        "/health",
        tags=["Health"],
        summary="Check application liveness",
        description="Confirms the app responds; does not check external resources.",
    )
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return application


app = create_app()
