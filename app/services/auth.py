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
_DEMO_CUSTOMER_USERNAME = "customer"
_DEMO_CUSTOMER_PASSWORD = "password"
_DEMO_CUSTOMER = UserRead(id=2, username=_DEMO_CUSTOMER_USERNAME, role="customer")
_DEMO_INACTIVE_USERNAME = "inactive"
_DEMO_INACTIVE_PASSWORD = "password"
_DEMO_INACTIVE = UserRead(id=3, username=_DEMO_INACTIVE_USERNAME, role="customer")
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
        status = self.authenticate_status(credentials)
        if status == "ok":
            return self.user_for_username(credentials.username)
        return None

    def authenticate_status(self, credentials: LoginInput) -> str:
        account = self._account_for_username(credentials.username)
        if account is None:
            return "invalid"
        try:
            if not PasswordHasher().verify(account[1], credentials.password):
                return "invalid"
        except (VerifyMismatchError, VerificationError):
            return "invalid"
        if account[2]:
            return "inactive"
        return "ok"

    def user_for_username(self, username: str) -> UserRead | None:
        account = self._account_for_username(username)
        if account is None or account[2]:
            return None
        return account[0]

    def user_for_id(self, user_id: int) -> tuple[UserRead | None, bool]:
        for user, password_hash, inactive in self._accounts:
            if user.id == user_id:
                return (None if inactive else user), inactive
        return None, False

    def _account_for_username(
        self, username: str
    ) -> tuple[UserRead, str, bool] | None:
        for account in self._accounts:
            if account[0].username == username:
                return account
        return None

    @property
    def _accounts(self) -> tuple[tuple[UserRead, str, bool], ...]:
        return (
            (_DEMO_USER, self._admin_password_hash, False),
            (_DEMO_CUSTOMER, self._customer_password_hash, False),
            (_DEMO_INACTIVE, self._inactive_password_hash, True),
        )

    @property
    def password_hash(self) -> str:
        return self._admin_password_hash

    def __init__(self) -> None:
        hasher = PasswordHasher()
        self._admin_password_hash = hasher.hash(_DEMO_PASSWORD)
        self._customer_password_hash = hasher.hash(_DEMO_CUSTOMER_PASSWORD)
        self._inactive_password_hash = hasher.hash(_DEMO_INACTIVE_PASSWORD)


class DatabaseCredentialVerifier:
    """Verify credentials against persisted, active User records."""

    def __init__(self) -> None:
        self.password_hasher = PasswordHasher()

    async def authenticate(self, session, username: str, password: str) -> User | None:
        status, user = await self.authenticate_status(session, username, password)
        return user if status == "ok" else None

    async def authenticate_status(
        self,
        session,
        username: str,
        password: str,
    ) -> tuple[str, User | None]:
        result = await session.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()
        if user is None:
            return "invalid", None
        if not user.is_active:
            return "inactive", user
        try:
            if not self.password_hasher.verify(user.password_hash, password):
                return "invalid", None
        except (VerifyMismatchError, VerificationError):
            return "invalid", None
        return "ok", user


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
