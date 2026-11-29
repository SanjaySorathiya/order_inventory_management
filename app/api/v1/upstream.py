"""Outbound HTTP example using a reusable asynchronous client."""

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.deps import get_upstream_client

router = APIRouter(prefix="/upstream", tags=["Upstream"])
UpstreamClient = Annotated[httpx.AsyncClient, Depends(get_upstream_client)]


@router.get(
    "",
    summary="Call the configured upstream",
    description="Uses the application-owned AsyncClient, explicit timeout, and pool limits.",
    responses={
        502: {
            "description": "Upstream HTTP failure, network failure, or invalid JSON.",
        },
        504: {
            "description": "The upstream request timed out.",
        },
    },
)
async def call_upstream(
    request: Request,
    client: UpstreamClient,
) -> dict[str, object]:
    """Return normalized upstream data or a structured API error."""
    settings = request.app.state.settings

    try:
        response = await client.get(settings.upstream_url)
        response.raise_for_status()
        try:
            body = response.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=502,
                detail={
                    "code": "upstream_invalid_response",
                    "message": "The upstream returned invalid JSON.",
                },
            ) from exc
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=504,
            detail={
                "code": "upstream_timeout",
                "message": "The upstream request timed out.",
            },
        ) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "upstream_http_error",
                "message": "The upstream returned an unsuccessful HTTP response.",
            },
        ) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "upstream_unavailable",
                "message": "The upstream could not be reached.",
            },
        ) from exc

    return {
        "upstream_status": response.status_code,
        "body": body,
    }
