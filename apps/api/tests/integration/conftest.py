"""Integration fixtures: a real Postgres and a real Redis.

Isolation comes from a freshly created database per run rather than
testcontainers (see the chunk 2 revision in decision 0002): tests run inside the
api container, and testcontainers there would need the Docker socket mounted in
to start a database beside the one compose already runs.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlparse, urlunparse
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio
from redis.asyncio import Redis

from alma_api.infra.migrations import apply_pending

pytestmark = pytest.mark.integration

# .../apps/api/tests/integration/conftest.py -> .../apps/api/migrations
MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"

# Redis has no databases-per-run equivalent, so integration tests get their own
# numbered database, flushed at session start. Never database 0 — that is the
# application's.
TEST_REDIS_DB = 15


@pytest.fixture(scope="session")
def test_redis_db() -> int:
    return TEST_REDIS_DB


def _with_database(dsn: str, name: str) -> str:
    parts = urlparse(dsn)
    return urlunparse(parts._replace(path=f"/{name}"))


@pytest.fixture(scope="session")
def admin_dsn() -> str:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        pytest.skip("DATABASE_URL is not set — run via `make test-integration`")
    return dsn


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def test_dsn(admin_dsn: str) -> AsyncIterator[str]:
    """Create a throwaway database for this run, and drop it afterwards."""
    name = f"alma_test_{uuid4().hex[:12]}"

    admin = await asyncpg.connect(admin_dsn)
    try:
        # CREATE DATABASE cannot be parameterised, so the name is interpolated.
        # It is generated from uuid4 and never derived from input — the one
        # place in this codebase where an identifier reaches SQL as a literal.
        await admin.execute(f'CREATE DATABASE "{name}"')
    finally:
        await admin.close()

    try:
        yield _with_database(admin_dsn, name)
    finally:
        admin = await asyncpg.connect(admin_dsn)
        try:
            # FORCE terminates any connection we failed to close, so a leaked
            # pool cannot leave an undroppable database behind for the next run.
            await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        finally:
            await admin.close()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def pool(test_dsn: str) -> AsyncIterator[asyncpg.Pool]:
    pool = await asyncpg.create_pool(test_dsn, min_size=1, max_size=5)
    assert pool is not None
    try:
        yield pool
    finally:
        await pool.close()


@pytest.fixture(scope="session")
def migrations_dir() -> Path:
    return MIGRATIONS_DIR


@pytest_asyncio.fixture(loop_scope="session")
async def scratch_pool(admin_dsn: str) -> AsyncIterator[asyncpg.Pool]:
    """A fresh, empty, function-scoped database.

    Distinct from the session-scoped `pool`: tests of the migration mechanism
    itself (apply-from-empty, checksum guard, rollback-on-failure) need a
    private sandbox per test, not the shared schema the rest of the suite
    builds on.
    """
    name = f"alma_scratch_{uuid4().hex[:12]}"

    admin = await asyncpg.connect(admin_dsn)
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
    finally:
        await admin.close()

    scratch = await asyncpg.create_pool(_with_database(admin_dsn, name), min_size=1, max_size=2)
    assert scratch is not None
    try:
        yield scratch
    finally:
        await scratch.close()
        admin = await asyncpg.connect(admin_dsn)
        try:
            await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        finally:
            await admin.close()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def migrated_pool(pool: asyncpg.Pool) -> asyncpg.Pool:
    """The per-run database, with every migration applied.

    Most tests want a real schema to work against and do not care about the
    migration mechanism itself — this fixture is for those. `test_migrations.py`
    uses `pool` (unmigrated) directly, because it *is* testing the mechanism.
    """
    await apply_pending(pool, MIGRATIONS_DIR)
    return pool


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def redis() -> AsyncIterator[Redis]:
    url = os.environ.get("REDIS_URL")
    if not url:
        pytest.skip("REDIS_URL is not set — run via `make test-integration`")

    parts = urlparse(url)
    client = Redis.from_url(
        urlunparse(parts._replace(path=f"/{TEST_REDIS_DB}")), decode_responses=True
    )
    await client.flushdb()
    try:
        yield client
    finally:
        await client.flushdb()
        await client.aclose()
