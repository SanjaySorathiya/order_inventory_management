"""Authentication services with a replaceable credential verification boundary."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from sqlalchemy import select

from app.core.config import Settings
from app.models.user import User
from app.schemas.auth import LoginInput, UserRead

_DEMO_USERNAME = "admin"
_DEMO_PASSWORD = "password"
_DEMO_USER = UserRead(id=1, username=_DEMO_USERNAME, role="admin")
Argon2PasswordHasher = PasswordHasher


class CredentialVerifier(Protocol):
    """Interface for swapping demo credentials for persisted users later."""

    def authenticate(self, credentials: LoginInput) -> UserRead | None:
        """Return the public user on success, otherwise None."""
        ...


class StaticCredentialVerifier:
    """Local learning verifier for the agreed static admin/password account."""

    def authenticate(self, credentials: LoginInput) -> UserRead | None:
        """Check demo credentials; production auth will use a different provider."""
        if credentials.username != _DEMO_USERNAME:
            return None
        try:
            if not PasswordHasher().verify(self.password_hash, credentials.password):
                return None
        except (VerifyMismatchError, VerificationError):
            return None
        return _DEMO_USER

    @property
    def password_hash(self) -> str:
        return self._password_hash

    def __init__(self) -> None:
        self._password_hash = PasswordHasher().hash(_DEMO_PASSWORD)


class DatabaseCredentialVerifier:
    """Verify credentials against persisted, active User records."""

    def __init__(self) -> None:
        self.password_hasher = PasswordHasher()

    async def authenticate(self, session, username: str, password: str) -> User | None:
        result = await session.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()
        if user is None or not user.is_active:
            return None
        try:
            if not self.password_hasher.verify(user.password_hash, password):
                return None
        except (VerifyMismatchError, VerificationError):
            return None
        return user


def hash_password(password: str) -> str:
    """Hash a password with Argon2; never retain or log the plaintext."""
    return PasswordHasher().hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return PasswordHasher().verify(password_hash, password)
    except (VerifyMismatchError, VerificationError):
        return False


def create_access_token(
    settings: Settings,
    user: UserRead,
    *,
    now: datetime | None = None,
) -> tuple[str, int]:
    issued_at = now or datetime.now(UTC)
    expires_in = settings.access_token_ttl_minutes * 60
    expires_at = issued_at + timedelta(seconds=expires_in)
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "role": user.role,
        "iat": issued_at,
        "exp": expires_at,
        "iss": settings.jwt_issuer,
    }
    token = jwt.encode(
        payload,
        settings.jwt_private_key_pem,
        algorithm="RS256",
        headers={"typ": "JWT"},
    )
    return token, expires_in


def decode_access_token(settings: Settings, token: str) -> dict:
    """Decode only RS256 tokens and require identity and lifetime claims."""
    return jwt.decode(
        token,
        settings.jwt_public_key_pem,
        algorithms=["RS256"],
        issuer=settings.jwt_issuer,
        options={
            "require": ["sub", "iat", "exp", "iss"],
            "verify_signature": True,
            "verify_exp": True,
            "verify_iat": True,
            "verify_issuer": True,
        },
    )
