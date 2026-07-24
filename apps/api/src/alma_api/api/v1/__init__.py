"""Aggregates every `/api/v1` router. `health` is mounted separately by
`main.py`, unprefixed (decision 0008 — liveness/readiness live at `/health`,
not versioned alongside the rest of the surface).
"""

from __future__ import annotations

from fastapi import APIRouter

from alma_api.api.v1 import auth, leads

router = APIRouter(prefix="/api/v1")
router.include_router(auth.router)
router.include_router(leads.router)
