"""Chunk 2's integration contract: the harness can reach real infrastructure.

There is no application behaviour to test yet. What these assert is that the
test *plumbing* works — an isolated database exists, Postgres has the extensions
the schema depends on, and Redis is reachable and isolated. Establishing this
before there is anything to test is the point of chunk 2: TDD without a working
test command is theatre.
"""

from __future__ import annotations

import asyncpg
import pytest
from redis.asyncio import Redis

pytestmark = pytest.mark.integration


async def test_postgres_is_reachable(pool: asyncpg.Pool) -> None:
    assert await pool.fetchval("SELECT 1") == 1


async def test_run_gets_its_own_database(pool: asyncpg.Pool) -> None:
    """Isolation is what lets runs happen concurrently without interfering."""
    name = await pool.fetchval("SELECT current_database()")

    assert name.startswith("alma_test_")


async def test_required_extensions_are_installable(pool: asyncpg.Pool) -> None:
    """citext and pgcrypto are load-bearing for the schema (docs/SCHEMA.md).

    Better to find out here than in the first migration.
    """
    await pool.execute("CREATE EXTENSION IF NOT EXISTS citext")
    await pool.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    installed = await pool.fetchval(
        "SELECT count(*) FROM pg_extension WHERE extname = ANY($1::text[])",
        ["citext", "pgcrypto"],
    )
    assert installed == 2


async def test_postgres_supports_skip_locked(pool: asyncpg.Pool) -> None:
    """`FOR UPDATE SKIP LOCKED` is the mechanism the whole assignment queue
    rests on (decision 0010). Assert the server actually supports it rather
    than discovering otherwise in chunk 3.
    """
    await pool.execute("CREATE TABLE _probe (id int PRIMARY KEY)")
    await pool.execute("INSERT INTO _probe VALUES (1)")

    rows = await pool.fetch("SELECT id FROM _probe ORDER BY id FOR UPDATE SKIP LOCKED")

    assert [r["id"] for r in rows] == [1]
    await pool.execute("DROP TABLE _probe")


async def test_redis_is_reachable_and_isolated(redis: Redis, test_redis_db: int) -> None:
    await redis.set("probe", "value")

    assert await redis.get("probe") == "value"
    # Never database 0 — that is the application's, and the flushdb in teardown
    # would wipe real queued jobs.
    assert redis.connection_pool.connection_kwargs["db"] == test_redis_db
    assert test_redis_db != 0
