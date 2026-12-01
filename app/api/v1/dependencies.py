"""Demonstrations of dependency reuse and override behavior."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import (
    get_cached_dependency,
    get_fresh_dependency,
)

router = APIRouter(prefix="/dependencies", tags=["Dependencies"])


@router.get("/cache")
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
