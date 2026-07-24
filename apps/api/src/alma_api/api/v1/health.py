"""Liveness and readiness.

These are two different questions and conflating them is a classic operational
mistake: liveness answers "is this process alive" (restart me if not), readiness
answers "can this process serve traffic" (stop routing to me if not). A liveness
probe that checks the database restarts the API every time Postgres hiccups,
which is precisely the wrong response.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response, status

from alma_api import __version__
from alma_api.infra import db as db_infra
from alma_api.infra import redis_client

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness. Deliberately checks nothing external."""
    return {"status": "ok", "service": "alma-api", "version": __version__}


@router.get("/health/ready")
async def ready(request: Request, response: Response) -> dict[str, Any]:
    """Readiness. Reports each dependency separately so a failure names itself."""
    checks: dict[str, str] = {}

    pool = getattr(request.app.state, "db", None)
    if pool is None:
        checks["postgres"] = "unavailable: no pool"
    else:
        try:
            checks["postgres"] = "ok" if await db_infra.ping(pool) else "unexpected response"
        except Exception as exc:
            checks["postgres"] = f"unavailable: {type(exc).__name__}"

    client = getattr(request.app.state, "redis", None)
    if client is None:
        checks["redis"] = "unavailable: no client"
    else:
        try:
            checks["redis"] = "ok" if await redis_client.ping(client) else "unexpected response"
        except Exception as exc:
            checks["redis"] = f"unavailable: {type(exc).__name__}"

    healthy = all(v == "ok" for v in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ready" if healthy else "degraded", "checks": checks}
