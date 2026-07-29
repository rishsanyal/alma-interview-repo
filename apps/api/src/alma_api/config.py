"""Application configuration, read from the environment.

Every setting has a default that is correct for local development and tests, so
nothing needs an env file to run the unit suite. The one setting that must never
silently keep its default in production — the JWT signing key — is checked at
startup instead.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-do-not-use-in-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=False, extra="ignore")

    environment: Literal["development", "test", "production"] = "development"

    database_url: str = "postgresql://alma:alma@localhost:5432/alma"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = DEV_JWT_SECRET
    access_token_ttl_seconds: int = 15 * 60
    refresh_token_ttl_seconds: int = 7 * 24 * 60 * 60

    # Résumé storage (decision 0006).
    upload_root: Path = Path("/var/lib/alma/uploads")
    max_upload_bytes: int = 5 * 1024 * 1024

    # Email (decisions 0004, 0005). Nothing is ever actually sent.
    mail_root: Path = Path("/var/lib/alma/mail")
    email_transport: Literal["filesystem", "memory"] = "filesystem"
    email_from: str = "no-reply@alma.example"
    lead_fallback_email: str = "intake@alma.example"

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    # Deep links in attorney notification emails (decision 0009's /leads/[id]).
    web_base_url: str = "http://localhost:3000"

    @model_validator(mode="after")
    def _reject_dev_secret_in_production(self) -> Settings:
        if self.environment == "production" and self.jwt_secret == DEV_JWT_SECRET:
            raise ValueError(
                "JWT_SECRET is still the development default. Generate one with "
                "`openssl rand -hex 32` before running in production."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
