from __future__ import annotations

import pytest

from alma_api.config import Settings


@pytest.fixture
def settings() -> Settings:
    """Settings with test-safe defaults. No env file, no I/O."""
    return Settings(environment="test")
