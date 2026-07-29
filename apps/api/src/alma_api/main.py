"""FastAPI application factory and process lifecycle."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from alma_api import __version__
from alma_api.api.v1 import health
from alma_api.api.v1 import router as api_v1_router
from alma_api.config import Settings, get_settings
from alma_api.infra import db as db_infra
from alma_api.infra import redis_client
from alma_api.infra.queue.arq_job_queue import ArqJobQueue
from alma_api.infra.storage.local_disk import LocalDiskStorage

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings

    # Connections are opened best-effort. A dependency being down should surface
    # on /health/ready as a degraded check, not prevent the process from
    # starting — a container that will not boot cannot tell you why it is sad.
    try:
        app.state.db = await db_infra.create_pool(settings.database_url)
    except Exception:
        logger.exception("could not connect to postgres at startup")
        app.state.db = None

    try:
        app.state.redis = redis_client.create_client(settings.redis_url)
        await redis_client.ping(app.state.redis)
    except Exception:
        logger.exception("could not connect to redis at startup")
        app.state.redis = None

    # The producer-side ARQ pool this process enqueues jobs onto — the worker
    # process (workers/main.py) is what actually runs them (decision 0004).
    try:
        arq_pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        app.state.job_queue = ArqJobQueue(arq_pool)
    except Exception:
        logger.exception("could not connect to redis for the job queue at startup")
        arq_pool = None
        app.state.job_queue = None

    # Storage has no external dependency to fail against — a local volume
    # always "connects".
    app.state.storage = LocalDiskStorage(settings.upload_root)

    try:
        yield
    finally:
        if getattr(app.state, "db", None) is not None:
            await app.state.db.close()
        if getattr(app.state, "redis", None) is not None:
            await app.state.redis.aclose()
        if arq_pool is not None:
            await arq_pool.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    app = FastAPI(
        title="Alma — Lead Management API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,  # required: auth rides on httpOnly cookies (0003)
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(api_v1_router)
    return app


app = create_app()
