"""Consistent HTTP exception rendering and domain errors."""

import logging
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("app.errors")


class DomainError(Exception):
    """A stable, safe business-rule or domain-resource failure."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers


def _error(code: str, message: str, **extra: Any) -> dict[str, object]:
    payload: dict[str, object] = {"code": code, "message": message}
    payload.update(extra)
    return {"error": payload}


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "unknown")


async def domain_error_response(
    request: Request,
    exc: DomainError,
) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=_error(exc.code, exc.message),
        headers={
            "X-Request-ID": _request_id(request),
            **(exc.headers or {}),
        },
    )


async def starlette_http_error_response(
    request: Request,
    exc: StarletteHTTPException,
) -> JSONResponse:
    detail = exc.detail
    if isinstance(detail, dict):
        code = str(detail.get("code", "http_error"))
        message = str(detail.get("message", exc.detail))
    else:
        code = "http_error"
        message = str(detail)
    return JSONResponse(
        status_code=exc.status_code,
        content=_error(code, message),
        headers={
            "X-Request-ID": _request_id(request),
            **(exc.headers or {}),
        },
    )


async def validation_error_response(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    fields = [
        {key: error[key] for key in ("loc", "msg", "type")}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=_error(
            "validation_error",
            "Request validation failed.",
            fields=fields,
        ),
        headers={"X-Request-ID": _request_id(request)},
    )


async def unexpected_error_response(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    logger.exception(
        "unexpected_error request_id=%s method=%s path=%s",
        _request_id(request),
        request.method,
        request.url.path,
    )
    return JSONResponse(
        status_code=500,
        content=_error(
            "internal_server_error",
            "An unexpected internal error occurred.",
        ),
        headers={"X-Request-ID": _request_id(request)},
    )
