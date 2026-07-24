"""In-memory fakes: the other half of every contract suite (decision 0002).

No locking, no real transactions — a single Python process has no need for
either. What these must get right is the *behavioural* contract (what does
`claim_next_attorney` return, in what order does `list_queued` come back), not
Postgres's concurrency mechanics, which only the real adapter can demonstrate
and which the Postgres-only tests in test_assignment.py cover directly.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
from typing import Any
from uuid import UUID

from alma_api.domain.lead import Lead, LeadEvent
from alma_api.domain.user import User
from alma_api.domain.value_objects import EmailAddress
from alma_api.ports.unit_of_work import Transaction


class _NullTransaction:
    """Satisfies the `Transaction` Protocol structurally. In-memory
    repositories never call any of these — they touch Python dicts directly —
    so every method exists only to make the type checker happy about the
    fakes sharing a call signature with the real repositories.
    """

    async def execute(self, query: str, *args: Any) -> str:  # pragma: no cover
        raise NotImplementedError("the in-memory fake never issues SQL")

    async def fetch(self, query: str, *args: Any) -> list[Any]:  # pragma: no cover
        raise NotImplementedError("the in-memory fake never issues SQL")

    async def fetchrow(self, query: str, *args: Any) -> Any | None:  # pragma: no cover
        raise NotImplementedError("the in-memory fake never issues SQL")

    async def fetchval(self, query: str, *args: Any) -> Any:  # pragma: no cover
        raise NotImplementedError("the in-memory fake never issues SQL")


class InMemoryUnitOfWork:
    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Transaction]:
        yield _NullTransaction()


class InMemoryUserRepository:
    def __init__(self) -> None:
        self._users: dict[UUID, User] = {}

    async def add(self, tx: Transaction, user: User) -> None:
        self._users[user.id] = deepcopy(user)

    async def get(self, tx: Transaction, user_id: UUID) -> User | None:
        user = self._users.get(user_id)
        return deepcopy(user) if user else None

    async def get_by_email(self, tx: Transaction, email: EmailAddress) -> User | None:
        target = email.value.lower()
        for user in self._users.values():
            if user.email.value.lower() == target:
                return deepcopy(user)
        return None

    async def claim_next_attorney(self, tx: Transaction, *, now: datetime) -> UUID | None:
        from alma_api.domain.enums import UserRole

        candidates = [
            u for u in self._users.values() if u.role is UserRole.ATTORNEY and u.is_active
        ]
        if not candidates:
            return None

        # Mirrors `ORDER BY last_assigned_at ASC NULLS FIRST, id`: None sorts
        # first, so a never-assigned attorney is picked before anyone who has
        # ever been picked before.
        chosen = min(
            candidates,
            key=lambda u: (u.last_assigned_at is not None, u.last_assigned_at, u.id),
        )
        self._users[chosen.id].last_assigned_at = now
        return chosen.id


class InMemoryLeadRepository:
    def __init__(self) -> None:
        self._leads: dict[UUID, Lead] = {}
        self._events: dict[UUID, list[LeadEvent]] = {}

    async def add(self, tx: Transaction, lead: Lead, events: list[LeadEvent]) -> None:
        self._leads[lead.id] = deepcopy(lead)
        self._events[lead.id] = list(events)

    async def get(self, tx: Transaction, lead_id: UUID) -> Lead | None:
        lead = self._leads.get(lead_id)
        if lead is None or lead.deleted_at is not None:
            return None
        return deepcopy(lead)

    async def list_events(self, tx: Transaction, lead_id: UUID) -> list[LeadEvent]:
        return list(self._events.get(lead_id, []))

    async def count_other_submissions(
        self, tx: Transaction, lead_id: UUID, email: EmailAddress
    ) -> int:
        target = email.value.lower()
        return sum(
            1
            for lead in self._leads.values()
            if lead.id != lead_id and lead.deleted_at is None and lead.email.value.lower() == target
        )

    async def list_queued(self, tx: Transaction, *, limit: int) -> list[UUID]:
        queued = [
            lead
            for lead in self._leads.values()
            if lead.assigned_to_id is None and lead.deleted_at is None
        ]
        queued.sort(key=lambda lead: (lead.created_at, lead.id))
        return [lead.id for lead in queued[:limit]]

    async def assign(
        self,
        tx: Transaction,
        lead_id: UUID,
        attorney_id: UUID,
        *,
        now: datetime,
        event: LeadEvent,
    ) -> None:
        lead = self._leads[lead_id]
        self._leads[lead_id] = replace(lead, assigned_to_id=attorney_id, assigned_at=now)
        self._events.setdefault(lead_id, []).append(event)

    async def save_transition(self, tx: Transaction, lead: Lead, event: LeadEvent) -> None:
        self._leads[lead.id] = deepcopy(lead)
        self._events.setdefault(lead.id, []).append(event)
