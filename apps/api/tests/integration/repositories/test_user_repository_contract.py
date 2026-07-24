"""Runs once per backend — Postgres and in-memory — via the `backend` fixture
in conftest.py. Every assertion here must hold for both, or the fake has
drifted from what it claims to fake (decision 0002).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from alma_api.domain.enums import UserRole
from alma_api.domain.user import User
from alma_api.domain.value_objects import EmailAddress, PersonName
from alma_api.ports.unit_of_work import UnitOfWork
from alma_api.ports.user_repository import UserRepository

pytestmark = pytest.mark.integration


def _user(**overrides: object) -> User:
    defaults: dict[str, object] = {
        "id": uuid4(),
        "email": EmailAddress(f"{uuid4().hex}@example.com"),
        "full_name": PersonName("Dana Attorney"),
        "hashed_password": "hashed",
        "role": UserRole.ATTORNEY,
        "is_active": True,
    }
    defaults.update(overrides)
    return User(**defaults)  # type: ignore[arg-type]


async def test_add_then_get_round_trips(uow: UnitOfWork, user_repo: UserRepository) -> None:
    user = _user()

    async with uow.transaction() as tx:
        await user_repo.add(tx, user)
        fetched = await user_repo.get(tx, user.id)

    assert fetched is not None
    assert fetched.id == user.id
    assert fetched.email.value == user.email.value
    assert fetched.role is UserRole.ATTORNEY
    assert fetched.is_active is True


async def test_get_by_unknown_id_returns_none(uow: UnitOfWork, user_repo: UserRepository) -> None:
    async with uow.transaction() as tx:
        assert await user_repo.get(tx, uuid4()) is None


async def test_get_by_email_is_case_insensitive(uow: UnitOfWork, user_repo: UserRepository) -> None:
    user = _user(email=EmailAddress(f"Case-{uuid4().hex}@Example.com"))

    async with uow.transaction() as tx:
        await user_repo.add(tx, user)
        found = await user_repo.get_by_email(tx, EmailAddress(user.email.value.upper()))

    assert found is not None
    assert found.id == user.id


async def test_claim_next_attorney_returns_none_with_no_active_attorneys(
    uow: UnitOfWork, user_repo: UserRepository
) -> None:
    async with uow.transaction() as tx:
        claimed = await user_repo.claim_next_attorney(tx, now=datetime.now(UTC))

    assert claimed is None


async def test_claim_next_attorney_skips_a_deactivated_one(
    uow: UnitOfWork, user_repo: UserRepository
) -> None:
    inactive = _user(is_active=False)
    active = _user(is_active=True)

    async with uow.transaction() as tx:
        await user_repo.add(tx, inactive)
        await user_repo.add(tx, active)
        claimed = await user_repo.claim_next_attorney(tx, now=datetime.now(UTC))

    assert claimed == active.id


async def test_claim_next_attorney_ignores_admins(
    uow: UnitOfWork, user_repo: UserRepository
) -> None:
    admin = _user(role=UserRole.ADMIN)

    async with uow.transaction() as tx:
        await user_repo.add(tx, admin)
        claimed = await user_repo.claim_next_attorney(tx, now=datetime.now(UTC))

    assert claimed is None


async def test_claim_next_attorney_stamps_last_assigned_at(
    uow: UnitOfWork, user_repo: UserRepository
) -> None:
    attorney = _user()
    now = datetime(2026, 7, 23, 12, tzinfo=UTC)

    async with uow.transaction() as tx:
        await user_repo.add(tx, attorney)
        claimed = await user_repo.claim_next_attorney(tx, now=now)
        fetched = await user_repo.get(tx, attorney.id)

    assert claimed == attorney.id
    assert fetched is not None
    assert fetched.last_assigned_at == now


async def test_claim_next_attorney_prefers_never_assigned_over_recently_assigned(
    uow: UnitOfWork, user_repo: UserRepository
) -> None:
    """NULLS FIRST: a never-assigned attorney is picked before someone who was
    assigned a moment ago, even if that moment was very recent (decision 0010).
    """
    recently_assigned = _user(last_assigned_at=datetime(2000, 1, 1, tzinfo=UTC))
    never_assigned = _user(last_assigned_at=None)

    async with uow.transaction() as tx:
        await user_repo.add(tx, recently_assigned)
        await user_repo.add(tx, never_assigned)
        claimed = await user_repo.claim_next_attorney(tx, now=datetime.now(UTC))

    assert claimed == never_assigned.id
