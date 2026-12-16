"""ASGI entry point, versioned routers, and the public liveness endpoint."""

import logging
import re
import time
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.deps import get_application_settings
from app.api.errors import (
    DomainError,
    domain_error_response,
    starlette_http_error_response,
    unexpected_error_response,
    validation_error_response,
)
from app.api.v1 import router
from app.core.config import Settings, get_settings
from app.db.session import create_database_engine, create_sessionmaker
from app.services.auth import DatabaseCredentialVerifier, StaticCredentialVerifier
from app.services.inventory import InventoryStore
from app.services.tracking import OrderStatusBroadcaster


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
            "T17 order and inventory API with operational request tracing, "
            "consistent error envelopes, Argon2 credentials, and role authorization."
        ),
        lifespan=lifespan,
    )

    request_id_pattern = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

    @application.middleware("http")
    async def operational_middleware(request, call_next):
        supplied = request.headers.get("X-Request-ID")
        request_id = (
            supplied
            if supplied and request_id_pattern.fullmatch(supplied)
            else str(uuid4())
        )
        request.state.request_id = request_id
        started = time.perf_counter()
        response = None
        try:
            response = await call_next(request)
            return response
        finally:
            duration_ms = (time.perf_counter() - started) * 1000
            status_code = response.status_code if response is not None else 500
            if response is not None:
                response.headers["X-Request-ID"] = request_id
            logging.getLogger("app.requests").info(
                "request_completed method=%s path=%s status=%d "
                "duration_ms=%.3f request_id=%s",
                request.method,
                request.url.path,
                status_code,
                duration_ms,
                request_id,
            )

    application.add_exception_handler(RequestValidationError, validation_error_response)
    application.add_exception_handler(DomainError, domain_error_response)
    application.add_exception_handler(
        StarletteHTTPException,
        starlette_http_error_response,
    )
    application.add_exception_handler(Exception, unexpected_error_response)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=settings.cors_allowed_methods,
        allow_headers=settings.cors_allowed_headers,
    )
    application.state.settings = settings
    application.state.inventory_store = InventoryStore()
    application.state.order_status_broadcaster = OrderStatusBroadcaster()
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
