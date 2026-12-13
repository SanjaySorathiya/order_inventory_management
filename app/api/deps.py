"""Reusable dependencies for request settings, data, and caching examples."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

import httpx
import jwt
from fastapi import Depends, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import UserRead
from app.services.auth import (
    DatabaseCredentialVerifier,
    StaticCredentialVerifier,
    decode_access_token,
)
from app.services.inventory import InventoryStore

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/v1/auth/token",
    auto_error=False,
)

BearerCredentialsDependency = Annotated[str | None, Depends(oauth2_scheme)]


@dataclass(frozen=True)
class Pagination:
    limit: int
    offset: int


@dataclass(frozen=True)
class RequestResource:
    """Placeholder request-owned resource demonstrating T13 database setup."""

    name: str


def get_application_settings(request: Request) -> Settings:
    """Application configuration shared by the complete request."""
    return request.app.state.settings


SettingsDependency = Annotated[Settings, Depends(get_application_settings)]
DatabaseSessionDependency = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    request: Request,
    credentials: BearerCredentialsDependency,
    session: DatabaseSessionDependency,
) -> UserRead:
    if credentials is None:
        raise HTTPException(
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
            detail={"code": "missing_token", "message": "Bearer credentials are required."},
        )
    try:
        payload = decode_access_token(request.app.state.settings, credentials)
        user_id = int(payload["sub"])
        if user_id <= 0:
            raise ValueError("invalid subject")
        verifier = request.app.state.credential_verifier
        if isinstance(verifier, StaticCredentialVerifier):
            user, inactive = verifier.user_for_id(user_id)
            if inactive:
                raise HTTPException(
                    status_code=403,
                    detail={"code": "inactive_user", "message": "This account is inactive."},
                )
            if user is None:
                raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"}, detail={"code": "invalid_token", "message": "The bearer token is invalid."})
            if payload.get("username") != user.username or payload.get("role") != user.role:
                raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"}, detail={"code": "invalid_token", "message": "The bearer token is invalid."})
            return user
        if isinstance(verifier, DatabaseCredentialVerifier):
            user = await session.scalar(select(User).where(User.id == user_id))
            if user is None:
                raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"}, detail={"code": "invalid_token", "message": "The bearer token is invalid."})
            if not user.is_active:
                raise HTTPException(
                    status_code=403,
                    detail={"code": "inactive_user", "message": "This account is inactive."},
                )
            if payload.get("username") != user.username or payload.get("role") != user.role:
                raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"}, detail={"code": "invalid_token", "message": "The bearer token is invalid."})
            return UserRead(id=user.id, username=user.username, role=user.role)
        return UserRead(id=user_id, username=payload["username"], role=payload["role"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        raise HTTPException(
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
            detail={"code": "invalid_token", "message": "The bearer token is invalid."},
        )


async def get_current_active_user(
    current_user: Annotated[UserRead, Depends(get_current_user)],
) -> UserRead:
    """Current user is active because get_current_user verifies persisted account state."""
    return current_user


async def get_optional_current_user(
    request: Request,
    credentials: BearerCredentialsDependency,
    session: DatabaseSessionDependency,
) -> UserRead | None:
    if credentials is None:
        return None
    return await get_current_user(request, credentials, session)


async def require_admin(
    current_user: Annotated[UserRead, Depends(get_current_active_user)],
) -> UserRead:
    if current_user.role != "admin":
        raise HTTPException(
            status_code=403,
            detail={"code": "forbidden", "message": "Administrator access is required."},
        )
    return current_user


CurrentUserDependency = Annotated[UserRead, Depends(get_current_active_user)]
AdminUserDependency = Annotated[UserRead, Depends(require_admin)]
OptionalUserDependency = Annotated[UserRead | None, Depends(get_optional_current_user)]


def get_pagination(
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Pagination:
    return Pagination(limit=limit, offset=offset)


def get_dependency_leaf(request: Request) -> str:
    request.state.dependency_leaf_evaluations = (
        getattr(request.state, "dependency_leaf_evaluations", 0) + 1
    )
    return "leaf"


def get_cached_dependency(
    leaf: Annotated[str, Depends(get_dependency_leaf)],
) -> str:
    return f"cached:{leaf}"


def get_fresh_dependency(
    leaf: Annotated[
        str,
        Depends(get_dependency_leaf, use_cache=False),
    ],
) -> str:
    return f"fresh:{leaf}"


PaginationDependency = Annotated[Pagination, Depends(get_pagination)]


def get_inventory_store(request: Request) -> InventoryStore:
    return request.app.state.inventory_store


def get_upstream_client(request: Request) -> httpx.AsyncClient:
    return request.app.state.upstream_client


async def get_request_resource(request: Request) -> AsyncIterator[RequestResource]:
    """Yield a request-owned resource and always record its cleanup."""
    events = request.app.state.lifecycle_events
    resource = RequestResource(name="request-resource")
    events.append({"resource": resource.name, "phase": "opened"})
    try:
        yield resource
    finally:
        events.append({"resource": resource.name, "phase": "closed"})


def reject_repeated_query_parameters(request: Request) -> None:
    """Scalar query inputs must appear at most once, even with identical values."""
    seen: set[str] = set()
    errors = []
    for name, value in request.query_params.multi_items():
        if name in seen:
            errors.append(
                {
                    "type": "value_error",
                    "loc": ("query", name),
                    "msg": "Query parameter must not be repeated.",
                    "input": value,
                }
            )
        seen.add(name)
    if errors:
        raise RequestValidationError(errors)


def require_learning_environment(request: Request) -> None:
    """T03 writes have no identity checks; keep them disabled in production."""
    if request.app.state.settings.environment == "production":
        raise HTTPException(
            status_code=501,
            detail={
                "code": "inventory_administration_not_ready",
                "message": "Inventory administration requires T15-T16 authentication.",
            },
        )
