"""Fixtures for the contract suite: the same tests, run against both the real
Postgres repositories and the in-memory fakes (decision 0002).

Each test gets a Postgres transaction that is *always* rolled back at
teardown, however many `async with uow.transaction() as tx:` blocks it opens —
asyncpg nests same-connection transactions as savepoints. That is what lets a
test assert something as global-looking as "no active attorney exists" without
being poisoned by every other test that has run against the shared session
database.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg
import pytest
import pytest_asyncio

from alma_api.infra.repositories.in_memory import (
    InMemoryLeadRepository,
    InMemoryUnitOfWork,
    InMemoryUserRepository,
)
from alma_api.infra.repositories.pg_lead_repository import PgLeadRepository
from alma_api.infra.repositories.pg_user_repository import PgUserRepository
from alma_api.ports.lead_repository import LeadRepository
from alma_api.ports.unit_of_work import Transaction, UnitOfWork
from alma_api.ports.user_repository import UserRepository

pytestmark = pytest.mark.integration


class _RollbackOnlyUnitOfWork:
    def __init__(self, conn: asyncpg.Connection) -> None:
        self._conn = conn

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Transaction]:
        async with self._conn.transaction():
            yield self._conn


@pytest_asyncio.fixture
async def _rolled_back_connection(migrated_pool: asyncpg.Pool) -> AsyncIterator[asyncpg.Connection]:
    conn = await migrated_pool.acquire()
    outer = conn.transaction()
    await outer.start()
    try:
        yield conn
    finally:
        await outer.rollback()
        await migrated_pool.release(conn)


@pytest.fixture(params=["postgres", "memory"])
def backend(
    request: pytest.FixtureRequest, _rolled_back_connection: asyncpg.Connection
) -> tuple[UnitOfWork, LeadRepository, UserRepository]:
    if request.param == "postgres":
        return (
            _RollbackOnlyUnitOfWork(_rolled_back_connection),
            PgLeadRepository(),
            PgUserRepository(),
        )
    return InMemoryUnitOfWork(), InMemoryLeadRepository(), InMemoryUserRepository()


@pytest.fixture
def uow(backend: tuple[UnitOfWork, LeadRepository, UserRepository]) -> UnitOfWork:
    return backend[0]


@pytest.fixture
def lead_repo(backend: tuple[UnitOfWork, LeadRepository, UserRepository]) -> LeadRepository:
    return backend[1]


@pytest.fixture
def user_repo(backend: tuple[UnitOfWork, LeadRepository, UserRepository]) -> UserRepository:
    return backend[2]
