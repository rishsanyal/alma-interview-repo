"""Assignment selector + queue drain (decision 0010), against real Postgres
only — the mechanism under test *is* row-locking behaviour the in-memory fake
cannot meaningfully imitate (see infra/repositories/in_memory.py).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import asyncpg
import pytest
import pytest_asyncio

from alma_api.domain.enums import UserRole
from alma_api.domain.lead import Lead
from alma_api.domain.user import User
from alma_api.domain.value_objects import EmailAddress, PersonName
from alma_api.infra.repositories.pg_lead_repository import PgLeadRepository
from alma_api.infra.repositories.pg_user_repository import PgUserRepository
from alma_api.services.assignment import assign_or_queue, drain_queue

pytestmark = pytest.mark.integration

lead_repo = PgLeadRepository()
user_repo = PgUserRepository()


def _attorney(**overrides: object) -> User:
    defaults: dict[str, object] = {
        "id": uuid4(),
        "email": EmailAddress(f"{uuid4().hex}@example.com"),
        "full_name": PersonName("Attorney"),
        "hashed_password": "hashed",
        "role": UserRole.ATTORNEY,
    }
    defaults.update(overrides)
    return User(**defaults)  # type: ignore[arg-type]


def _queued_lead(**overrides: object) -> Lead:
    now = datetime.now(UTC)
    defaults: dict[str, object] = {
        "id": uuid4(),
        "first_name": PersonName("Prospect"),
        "last_name": PersonName("Person"),
        "email": EmailAddress(f"{uuid4().hex}@example.com"),
        "resume_key": f"{uuid4().hex}/resume.pdf",
        "resume_filename": "resume.pdf",
        "resume_content_type": "application/pdf",
        "resume_size_bytes": 1024,
        "resume_sha256": "a" * 64,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return Lead(**defaults)  # type: ignore[arg-type]


@pytest_asyncio.fixture
async def conn(migrated_pool: asyncpg.Pool) -> AsyncIterator[asyncpg.Connection]:
    """One rolled-back transaction — enough for the sequential tests, which
    exercise the selector's logic rather than cross-transaction locking.
    """
    c = await migrated_pool.acquire()
    tr = c.transaction()
    await tr.start()
    try:
        yield c
    finally:
        await tr.rollback()
        await migrated_pool.release(c)


async def test_round_robin_distributes_12_leads_evenly_across_3_attorneys(
    conn: asyncpg.Connection,
) -> None:
    attorneys = [_attorney() for _ in range(3)]
    for a in attorneys:
        await user_repo.add(conn, a)
    leads = [_queued_lead() for _ in range(12)]
    for lead in leads:
        await lead_repo.add(conn, lead, [])

    start = datetime.now(UTC)
    for i, lead in enumerate(leads):
        # Each submission stamps its own moment, same as a real Clock would —
        # a fixed `now` for the whole batch would make every post-rotation
        # tie break toward the same attorney by id, which is a test artefact,
        # not the real selector's behaviour.
        now = start + timedelta(microseconds=i)
        assert await assign_or_queue(conn, lead_repo, user_repo, lead.id, now=now) is not None

    rows = await conn.fetch(
        "SELECT assigned_to_id, count(*) FROM leads WHERE id = ANY($1) GROUP BY assigned_to_id",
        [lead.id for lead in leads],
    )
    assert sorted(r["count"] for r in rows) == [4, 4, 4]


async def test_never_assigned_attorney_is_preferred_over_recently_assigned(
    conn: asyncpg.Connection,
) -> None:
    busy = _attorney(last_assigned_at=datetime(2000, 1, 1, tzinfo=UTC))
    fresh = _attorney()  # last_assigned_at NULL — created "just now"
    await user_repo.add(conn, busy)
    await user_repo.add(conn, fresh)
    lead = _queued_lead()
    await lead_repo.add(conn, lead, [])

    chosen = await assign_or_queue(conn, lead_repo, user_repo, lead.id, now=datetime.now(UTC))

    assert chosen == fresh.id


async def test_drain_queue_is_a_noop_with_zero_active_attorneys(
    conn: asyncpg.Connection,
) -> None:
    leads = [_queued_lead() for _ in range(2)]
    for lead in leads:
        await lead_repo.add(conn, lead, [])

    assigned_count = await drain_queue(conn, lead_repo, user_repo, now=datetime.now(UTC))

    assert assigned_count == 0
    still_queued = await lead_repo.list_queued(conn, limit=10)
    assert {lead.id for lead in leads} <= set(still_queued)


async def test_drain_queue_assigns_every_queued_lead_once_capacity_exists(
    conn: asyncpg.Connection,
) -> None:
    await user_repo.add(conn, _attorney())
    leads = [_queued_lead() for _ in range(5)]
    for lead in leads:
        await lead_repo.add(conn, lead, [])

    assigned_count = await drain_queue(conn, lead_repo, user_repo, now=datetime.now(UTC))

    assert assigned_count == 5
    assert await lead_repo.list_queued(conn, limit=10) == []


async def test_drain_queue_distributes_evenly_across_attorneys(
    conn: asyncpg.Connection,
) -> None:
    attorneys = [_attorney() for _ in range(3)]
    for a in attorneys:
        await user_repo.add(conn, a)
    leads = [_queued_lead() for _ in range(12)]
    for lead in leads:
        await lead_repo.add(conn, lead, [])

    assigned_count = await drain_queue(conn, lead_repo, user_repo, now=datetime.now(UTC))

    assert assigned_count == 12
    rows = await conn.fetch(
        "SELECT count(*) FROM leads WHERE id = ANY($1) GROUP BY assigned_to_id",
        [lead.id for lead in leads],
    )
    assert sorted(r["count"] for r in rows) == [4, 4, 4]


# ---------------------------------------------------------------------------
# Real concurrency: separate connections, real commits, manual cleanup.
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def committed(migrated_pool: asyncpg.Pool) -> AsyncIterator[list[UUID]]:
    """Tracks ids created by a concurrency test so they can be deleted after —
    these tests commit for real, so there is no transaction to roll back.
    """
    created: list[UUID] = []
    yield created
    async with migrated_pool.acquire() as c:
        await c.execute("DELETE FROM lead_events WHERE lead_id = ANY($1)", created)
        await c.execute("DELETE FROM leads WHERE id = ANY($1)", created)
        await c.execute("DELETE FROM users WHERE id = ANY($1)", created)


async def test_concurrent_submissions_never_award_the_same_attorney_twice(
    migrated_pool: asyncpg.Pool, committed: list[UUID]
) -> None:
    attorneys = [_attorney() for _ in range(4)]
    leads = [_queued_lead() for _ in range(4)]
    committed.extend(a.id for a in attorneys)
    committed.extend(lead.id for lead in leads)

    async with migrated_pool.acquire() as setup:
        for a in attorneys:
            await user_repo.add(setup, a)
        for lead in leads:
            await lead_repo.add(setup, lead, [])

    async def _submit(lead_id: UUID) -> UUID | None:
        async with migrated_pool.acquire() as c, c.transaction():
            return await assign_or_queue(c, lead_repo, user_repo, lead_id, now=datetime.now(UTC))

    results = await asyncio.gather(*(_submit(lead.id) for lead in leads))

    assert set(results) == {a.id for a in attorneys}


async def test_concurrent_drains_never_double_assign_a_lead(
    migrated_pool: asyncpg.Pool, committed: list[UUID]
) -> None:
    attorneys = [_attorney() for _ in range(2)]
    leads = [_queued_lead(created_at=datetime.now(UTC) - timedelta(seconds=i)) for i in range(6)]
    committed.extend(a.id for a in attorneys)
    committed.extend(lead.id for lead in leads)

    async with migrated_pool.acquire() as setup:
        for a in attorneys:
            await user_repo.add(setup, a)
        for lead in leads:
            await lead_repo.add(setup, lead, [])

    async def _drain() -> int:
        async with migrated_pool.acquire() as c, c.transaction():
            return await drain_queue(c, lead_repo, user_repo, now=datetime.now(UTC), batch_size=6)

    await asyncio.gather(_drain(), _drain())

    async with migrated_pool.acquire() as check:
        event_counts = await check.fetch(
            "SELECT lead_id, count(*) FROM lead_events "
            "WHERE lead_id = ANY($1) AND event_type = 'ASSIGNED' GROUP BY lead_id",
            [lead.id for lead in leads],
        )
    assert all(r["count"] == 1 for r in event_counts)
