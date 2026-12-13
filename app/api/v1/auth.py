"""Password-form login and signed bearer-token issuance."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import ValidationError

from app.api.deps import DatabaseSessionDependency
from app.schemas.auth import LoginInput, TokenRead, UserRead
from app.services.auth import (
    DatabaseCredentialVerifier,
    StaticCredentialVerifier,
    create_access_token,
)

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post(
    "/token",
    summary="Login and issue a bearer access token",
    description="Accept an OAuth2 password form and return a signed RS256 access token.",
    response_model=TokenRead,
    responses={
        401: {"description": "Invalid credentials or inactive account."},
        403: {"description": "The persisted account is inactive."},
        422: {"description": "Malformed or unsupported login form."},
    },
)
async def issue_token(
    request: Request,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: DatabaseSessionDependency,
) -> TokenRead:
    if form.grant_type != "password":
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_grant",
                "message": "grant_type must be password.",
            },
        )
    if form.scopes:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "unsupported_scope",
                "message": "Scopes are not supported.",
            },
        )

    try:
        credentials = LoginInput(
            username=form.username,
            password=form.password,
            grant_type="password",
            scope="",
        )
    except ValidationError:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_login",
                "message": "Invalid username or password format.",
            },
        )

    verifier = request.app.state.credential_verifier
    if isinstance(verifier, StaticCredentialVerifier):
        status = verifier.authenticate_status(credentials)
        authenticated = verifier.authenticate(credentials) if status == "ok" else None
        if status == "inactive":
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "inactive_user",
                    "message": "This account is inactive.",
                },
            )
    elif isinstance(verifier, DatabaseCredentialVerifier):
        status, persisted = await verifier.authenticate_status(
            session,
            credentials.username,
            credentials.password,
        )
        if status == "inactive":
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "inactive_user",
                    "message": "This account is inactive.",
                },
            )
        authenticated = (
            UserRead(id=persisted.id, username=persisted.username, role=persisted.role)
            if status == "ok" and persisted is not None
            else None
        )
    else:
        authenticated = verifier.authenticate(credentials)

    if authenticated is None:
        raise HTTPException(
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
            detail={
                "code": "invalid_credentials",
                "message": "Invalid username or password.",
            },
        )

    token, expires_in = create_access_token(request.app.state.settings, authenticated)
    return TokenRead(access_token=token, expires_in=expires_in)
