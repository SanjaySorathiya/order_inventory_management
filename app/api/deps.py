"""Reusable dependencies for request settings, data, and caching examples."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import get_db
from app.services.inventory import InventoryStore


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
