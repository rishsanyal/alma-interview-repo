from __future__ import annotations

import pytest
from pydantic import ValidationError

from alma_api.config import DEV_JWT_SECRET, Settings

pytestmark = pytest.mark.unit


def test_defaults_are_usable_without_any_environment() -> None:
    """The unit suite must run with no env file and no services."""
    settings = Settings(environment="test")

    assert settings.max_upload_bytes == 5 * 1024 * 1024
    assert settings.email_transport == "filesystem"


def test_production_refuses_the_development_signing_key() -> None:
    """A dev secret reaching production is a silent, total auth compromise.

    Cheap to check at startup, catastrophic to miss.
    """
    with pytest.raises(ValidationError, match="development default"):
        Settings(environment="production", jwt_secret=DEV_JWT_SECRET)


def test_production_accepts_a_real_signing_key() -> None:
    settings = Settings(environment="production", jwt_secret="a" * 64)

    assert settings.jwt_secret != DEV_JWT_SECRET
