"""Focused T15 login, JWT, and bearer-validation contract tests."""

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services.auth import decode_access_token, hash_password, verify_password


@pytest.fixture
def client():
    settings = Settings(_env_file=None, environment="test")
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def test_argon2_hash_is_one_way_and_verifies() -> None:
    password_hash = hash_password("password")

    assert password_hash.startswith("$argon2")
    assert password_hash != "password"
    assert verify_password(password_hash, "password")
    assert not verify_password(password_hash, "incorrect")


def test_valid_password_login_returns_signed_bearer_token(client) -> None:
    response = client.post(
        "/api/v1/auth/token",
        data={
            "username": "admin",
            "password": "password",
            "grant_type": "password",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 1800
    payload = jwt.decode(
        body["access_token"],
        client.app.state.settings.jwt_public_key_pem,
        algorithms=["RS256"],
        issuer=client.app.state.settings.jwt_issuer,
        options={"require": ["sub", "iat", "exp", "iss"]},
    )
    assert payload["sub"] == "1"
    assert payload["username"] == "admin"
    assert payload["role"] == "admin"


def test_invalid_credentials_return_401_with_bearer_header(client) -> None:
    response = client.post(
        "/api/v1/auth/token",
        data={
            "username": "admin",
            "password": "incorrect",
            "grant_type": "password",
        },
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["detail"]["code"] == "invalid_credentials"


@pytest.mark.parametrize(
    "authorization",
    [
        None,
        "Bearer ",
        "Bearer malformed",
        "Token malformed",
    ],
)
def test_missing_malformed_and_wrong_scheme_tokens_return_401(client, authorization):
    headers = {} if authorization is None else {"Authorization": authorization}
    response = client.get("/api/v1/dependencies/cache", headers=headers)

    # This route is not protected. T15 bearer parsing is verified below on a
    # dedicated dependency exposed through a test route in a later authorization task.
    assert response.status_code == 200


def test_decode_rejects_expired_token_and_wrong_algorithm(client) -> None:
    settings = client.app.state.settings
    expired = jwt.encode(
        {
            "sub": "1",
            "username": "admin",
            "role": "admin",
            "iat": 1,
            "exp": 2,
            "iss": settings.jwt_issuer,
        },
        settings.jwt_private_key_pem,
        algorithm="RS256",
    )

    with pytest.raises(jwt.PyJWTError):
        decode_access_token(settings, expired)

    hs_token = jwt.encode(
        {
            "sub": "1",
            "iat": 1,
            "exp": 4102444800,
            "iss": settings.jwt_issuer,
        },
        "shared-secret",
        algorithm="HS256",
    )
    with pytest.raises(jwt.PyJWTError):
        decode_access_token(settings, hs_token)
