"""Runs once per backend — Postgres and in-memory (decision 0002)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from alma_api.domain.enums import LeadEventType, LeadState, UserRole
from alma_api.domain.lead import Lead, LeadEvent
from alma_api.domain.user import User
from alma_api.domain.value_objects import EmailAddress, PersonName
from alma_api.ports.lead_repository import LeadRepository
from alma_api.ports.unit_of_work import Transaction, UnitOfWork
from alma_api.ports.user_repository import UserRepository

pytestmark = pytest.mark.integration


def _lead(**overrides: object) -> Lead:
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


def _submitted_event(**overrides: object) -> LeadEvent:
    defaults: dict[str, object] = {
        "event_type": LeadEventType.SUBMITTED,
        "created_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    return LeadEvent(**defaults)  # type: ignore[arg-type]


async def _new_attorney(tx: Transaction, user_repo: UserRepository) -> object:
    """An attorney persisted, since `assigned_to_id` FK-references `users`
    for real in Postgres — the in-memory fake tolerates a bare uuid, but the
    contract must exercise what Postgres actually enforces.
    """
    user = User(
        id=uuid4(),
        email=EmailAddress(f"{uuid4().hex}@example.com"),
        full_name=PersonName("Attorney"),
        hashed_password="hashed",
        role=UserRole.ATTORNEY,
    )
    await user_repo.add(tx, user)
    return user.id


async def test_add_then_get_round_trips(uow: UnitOfWork, lead_repo: LeadRepository) -> None:
    lead = _lead()

    async with uow.transaction() as tx:
        await lead_repo.add(tx, lead, [_submitted_event()])
        fetched = await lead_repo.get(tx, lead.id)

    assert fetched is not None
    assert fetched.email.value == lead.email.value
    assert fetched.state is LeadState.PENDING


async def test_get_missing_or_deleted_lead_returns_none(
    uow: UnitOfWork, lead_repo: LeadRepository
) -> None:
    deleted = _lead(deleted_at=datetime.now(UTC))

    async with uow.transaction() as tx:
        await lead_repo.add(tx, deleted, [_submitted_event()])
        assert await lead_repo.get(tx, uuid4()) is None
        assert await lead_repo.get(tx, deleted.id) is None


async def test_list_events_is_oldest_first(
    uow: UnitOfWork, lead_repo: LeadRepository, user_repo: UserRepository
) -> None:
    lead = _lead()
    now = datetime.now(UTC)

    async with uow.transaction() as tx:
        attorney_id = await _new_attorney(tx, user_repo)
        assigned = LeadEvent(
            event_type=LeadEventType.ASSIGNED, created_at=now, to_assignee_id=attorney_id
        )
        await lead_repo.add(tx, lead, [_submitted_event(created_at=now - timedelta(seconds=1))])
        await lead_repo.assign(tx, lead.id, attorney_id, now=now, event=assigned)
        events = await lead_repo.list_events(tx, lead.id)

    assert [e.event_type for e in events] == [LeadEventType.SUBMITTED, LeadEventType.ASSIGNED]


async def test_count_other_submissions_excludes_self_deleted_and_is_case_insensitive(
    uow: UnitOfWork, lead_repo: LeadRepository
) -> None:
    local = uuid4().hex
    this_lead = _lead(email=EmailAddress(f"{local}@Example.com"))
    other_live = _lead(email=EmailAddress(f"{local}@EXAMPLE.COM"))
    other_deleted = _lead(email=EmailAddress(f"{local}@example.com"), deleted_at=datetime.now(UTC))

    async with uow.transaction() as tx:
        for lead in (this_lead, other_live, other_deleted):
            await lead_repo.add(tx, lead, [_submitted_event()])
        count = await lead_repo.count_other_submissions(tx, this_lead.id, this_lead.email)

    assert count == 1


async def test_list_queued_is_fifo_and_excludes_assigned(
    uow: UnitOfWork, lead_repo: LeadRepository, user_repo: UserRepository
) -> None:
    now = datetime.now(UTC)
    older = _lead(created_at=now - timedelta(minutes=5))
    newer = _lead(created_at=now - timedelta(minutes=1))

    async with uow.transaction() as tx:
        attorney_id = await _new_attorney(tx, user_repo)
        already_assigned = _lead(
            created_at=now - timedelta(minutes=10), assigned_to_id=attorney_id, assigned_at=now
        )
        for lead in (newer, older, already_assigned):
            await lead_repo.add(tx, lead, [_submitted_event()])
        queued = await lead_repo.list_queued(tx, limit=10)

    assert [lid for lid in queued if lid in (older.id, newer.id, already_assigned.id)] == [
        older.id,
        newer.id,
    ]


async def test_assign_then_save_transition_accumulate_events(
    uow: UnitOfWork, lead_repo: LeadRepository, user_repo: UserRepository
) -> None:
    lead = _lead()
    t0 = datetime.now(UTC)

    async with uow.transaction() as tx:
        attorney_id = await _new_attorney(tx, user_repo)
        assigned = LeadEvent(
            event_type=LeadEventType.ASSIGNED,
            created_at=t0 + timedelta(seconds=1),
            to_assignee_id=attorney_id,
        )
        await lead_repo.add(tx, lead, [_submitted_event(created_at=t0)])
        await lead_repo.assign(tx, lead.id, attorney_id, now=assigned.created_at, event=assigned)
        fetched = await lead_repo.get(tx, lead.id)
        assert fetched is not None
        event = fetched.mark_reached_out(actor_id=attorney_id, now=t0 + timedelta(seconds=2))
        assert event is not None
        await lead_repo.save_transition(tx, fetched, event)

        refetched = await lead_repo.get(tx, lead.id)
        events = await lead_repo.list_events(tx, lead.id)

    assert refetched is not None
    assert refetched.assigned_to_id == attorney_id
    assert refetched.state is LeadState.REACHED_OUT
    assert [e.event_type for e in events] == [
        LeadEventType.SUBMITTED,
        LeadEventType.ASSIGNED,
        LeadEventType.STATE_CHANGED,
    ]
