"""asyncpg connection pool.

No ORM (decision 0011): repositories in this package write SQL directly, and
this module only owns the pool's lifecycle.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

from alma_api.ports.unit_of_work import Transaction


async def create_pool(dsn: str, *, min_size: int = 2, max_size: int = 10) -> asyncpg.Pool:
    pool = await asyncpg.create_pool(dsn, min_size=min_size, max_size=max_size)
    if pool is None:  # pragma: no cover - asyncpg only returns None on misuse
        raise RuntimeError(f"could not create a connection pool for {dsn!r}")
    return pool


async def ping(pool: asyncpg.Pool) -> bool:
    """Cheapest possible liveness probe for readiness checks."""
    # Annotated rather than returned directly: asyncpg ships no type
    # information, so its return is `Any` and would silently widen ours.
    value: object = await pool.fetchval("SELECT 1")
    return value == 1


class PgUnitOfWork:
    """The real `UnitOfWork` (ports/unit_of_work.py): one pool checkout, one
    transaction. `asyncpg.Connection` is never named in the port — it merely
    happens to satisfy `Transaction` structurally, which is what lets
    `ports/` stay free of any asyncpg import.
    """

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Transaction]:
        async with self._pool.acquire() as conn, conn.transaction():
            yield conn
