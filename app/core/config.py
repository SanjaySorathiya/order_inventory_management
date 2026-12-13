"""Validated application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Process environment overrides the optional project-root .env file."""

    model_config = SettingsConfigDict(
        env_prefix="OIM_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        str_strip_whitespace=True,
    )

    app_name: str = Field(default="Order & Inventory Management API", min_length=1)
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = False
    upstream_url: str = Field(
        default="https://httpbin.org/delay/1",
        min_length=1,
    )
    upstream_timeout_seconds: float = Field(default=2.0, gt=0)
    upstream_max_connections: int = Field(default=20, gt=0)
    upstream_max_keepalive_connections: int = Field(default=10, ge=0)
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/order_inventory",
        min_length=1,
    )
    database_echo: bool = False
    database_pool_size: int = Field(default=5, gt=0)
    database_max_overflow: int = Field(default=10, ge=0)
    jwt_algorithm: Literal["RS256"] = "RS256"
    jwt_private_key_pem: str = ""
    jwt_public_key_pem: str = ""
    jwt_issuer: str = "order-inventory-mgmt"
    access_token_ttl_minutes: int = Field(default=30, gt=0, le=1440)
    cors_allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )
    cors_allowed_methods: list[str] = Field(
        default_factory=lambda: ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    )
    cors_allowed_headers: list[str] = Field(
        default_factory=lambda: ["Authorization", "Content-Type", "Accept"]
    )

    @property
    def jwt_access_token_minutes(self) -> int:
        return self.access_token_ttl_minutes

    @jwt_access_token_minutes.setter
    def jwt_access_token_minutes(self, value: int) -> None:
        self.access_token_ttl_minutes = value


@lru_cache
def get_settings() -> Settings:
    """Load once per process; restart after editing environment settings."""
    return Settings()
