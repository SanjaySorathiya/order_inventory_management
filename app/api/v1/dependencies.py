"""Demonstrations of dependency reuse and override behavior."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import (
    RequestResource,
    get_cached_dependency,
    get_fresh_dependency,
    get_request_resource,
)

router = APIRouter(prefix="/dependencies", tags=["Dependencies"])


@router.get(
    "/cache",
    summary="Demonstrate dependency caching",
    description="Shows cached and uncached dependency evaluation within one request.",
)
async def dependency_cache_demo(
    request: Request,
    cached_a: Annotated[str, Depends(get_cached_dependency)],
    cached_b: Annotated[str, Depends(get_cached_dependency)],
    fresh: Annotated[str, Depends(get_fresh_dependency)],
) -> dict[str, object]:
    return {
        "cached_a": cached_a,
        "cached_b": cached_b,
        "fresh": fresh,
        "leaf_evaluations": getattr(
            request.state,
            "dependency_leaf_evaluations",
            0,
        ),
    }


@router.get(
    "/lifecycle/success",
    summary="Demonstrate successful request cleanup",
    description="Opens and closes a request-owned demonstration resource successfully.",
)
async def lifecycle_success(
    resource: Annotated[RequestResource, Depends(get_request_resource)],
) -> dict[str, str]:
    return {"resource": resource.name, "handler": "success"}


@router.get(
    "/lifecycle/failure",
    summary="Demonstrate failure cleanup",
    description="Raises after opening a request-owned resource to verify finally cleanup.",
    responses={500: {"description": "Intentional handler failure"}},
)
async def lifecycle_failure(
    resource: Annotated[RequestResource, Depends(get_request_resource)],
) -> dict[str, str]:
    raise RuntimeError(f"{resource.name} handler failure")
