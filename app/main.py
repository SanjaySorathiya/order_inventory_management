"""ASGI entry point, versioned routers, and the public liveness endpoint."""

from contextlib import asynccontextmanager

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import get_application_settings
from app.api.errors import validation_error_response
from app.api.v1 import router
from app.core.config import Settings, get_settings
from app.db.session import create_database_engine, create_sessionmaker
from app.services.auth import DatabaseCredentialVerifier, StaticCredentialVerifier
from app.services.inventory import InventoryStore


def ensure_jwt_keys(settings: Settings) -> None:
    if settings.jwt_private_key_pem and settings.jwt_public_key_pem:
        return
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    settings.jwt_private_key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    settings.jwt_public_key_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build an application with fresh temporary inventory and validated settings."""
    if settings is None:
        settings = get_settings()
    ensure_jwt_keys(settings)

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
            "T16 order and inventory API with Argon2 credentials, verified "
            "RS256 bearer tokens, and active-user role authorization."
        ),
        lifespan=lifespan,
    )
    application.add_exception_handler(RequestValidationError, validation_error_response)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=settings.cors_allowed_methods,
        allow_headers=settings.cors_allowed_headers,
    )
    application.state.settings = settings
    application.state.inventory_store = InventoryStore()
    if settings.environment == "test":
        application.state.credential_verifier = StaticCredentialVerifier()
    else:
        application.state.credential_verifier = DatabaseCredentialVerifier()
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
