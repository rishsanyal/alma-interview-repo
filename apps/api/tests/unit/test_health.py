"""Liveness must not depend on anything external.

This is the assertion that stops someone 'improving' the liveness probe by
having it check the database — which would restart the API every time Postgres
hiccups, turning a brief dependency blip into a crash loop.
"""

from __future__ import annotations

import httpx
import pytest

from alma_api.config import Settings
from alma_api.main import create_app

pytestmark = pytest.mark.unit


@pytest.fixture
def client() -> httpx.AsyncClient:
    # ASGITransport does not run the lifespan, so no pool or client is ever
    # created — which is exactly the condition we want to assert under.
    app = create_app(Settings(environment="test"))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_health_is_ok_with_no_database_and_no_redis(client: httpx.AsyncClient) -> None:
    async with client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_readiness_reports_degraded_when_dependencies_are_missing(
    client: httpx.AsyncClient,
) -> None:
    async with client:
        response = await client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    # Each dependency names itself, so an alert says which one broke.
    assert set(body["checks"]) == {"postgres", "redis"}
