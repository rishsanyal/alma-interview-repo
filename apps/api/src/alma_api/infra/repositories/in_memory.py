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
from uuid import UUID, uuid4

from alma_api.domain.enums import LeadEventType, LeadState
from alma_api.domain.lead import Lead, LeadEvent
from alma_api.domain.user import User
from alma_api.domain.value_objects import EmailAddress
from alma_api.ports.lead_repository import AuditEntry
from alma_api.ports.pagination import decode_cursor, encode_cursor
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

    async def list_all(self, tx: Transaction) -> list[User]:
        users = sorted(
            self._users.values(),
            key=lambda u: (u.created_at is not None, u.created_at, u.id),
            reverse=True,
        )
        return [deepcopy(u) for u in users]

    async def update(self, tx: Transaction, user: User, *, now: datetime) -> None:
        # Mirrors the Pg adapter's SET clause exactly: only the columns it
        # touches (full_name, role, is_active, last_assigned_at, updated_at)
        # change here — `email`/`hashed_password` on the stored row are left
        # alone even if the caller's `user` object happens to carry different
        # values, same as the real UPDATE statement would.
        existing = self._users.get(user.id)
        if existing is None:
            return
        self._users[user.id] = replace(
            existing,
            full_name=user.full_name,
            role=user.role,
            is_active=user.is_active,
            last_assigned_at=user.last_assigned_at,
            updated_at=now,
        )


class InMemoryLeadRepository:
    def __init__(self) -> None:
        self._leads: dict[UUID, Lead] = {}
        self._events: dict[UUID, list[LeadEvent]] = {}
        # Insertion-ordered, id-tagged copy of every event ever recorded,
        # across every lead — `list_events` (per-lead) has no need for this,
        # but `list_all_events` (the cross-lead audit log) does, since
        # `LeadEvent` deliberately carries neither its own id nor `lead_id`
        # (domain/lead.py).
        self._event_log: list[tuple[UUID, UUID, LeadEvent]] = []

    def _record_event(self, lead_id: UUID, event: LeadEvent) -> None:
        self._events.setdefault(lead_id, []).append(event)
        self._event_log.append((uuid4(), lead_id, event))

    async def add(self, tx: Transaction, lead: Lead, events: list[LeadEvent]) -> None:
        self._leads[lead.id] = deepcopy(lead)
        self._events[lead.id] = []
        for event in events:
            self._record_event(lead.id, event)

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
        self._record_event(lead_id, event)

    async def save_transition(self, tx: Transaction, lead: Lead, event: LeadEvent) -> None:
        self._leads[lead.id] = deepcopy(lead)
        self._record_event(lead.id, event)

    async def list_leads(
        self,
        tx: Transaction,
        *,
        cursor: str | None,
        limit: int,
        state: LeadState | None = None,
        q: str | None = None,
        assigned_to_id: UUID | None = None,
        unassigned_only: bool = False,
    ) -> tuple[list[Lead], str | None]:
        candidates = [lead for lead in self._leads.values() if lead.deleted_at is None]

        if state is not None:
            candidates = [lead for lead in candidates if lead.state is state]
        if q:
            needle = q.lower()
            candidates = [
                lead
                for lead in candidates
                if needle in lead.first_name.value.lower()
                or needle in lead.last_name.value.lower()
                or needle in lead.email.value.lower()
            ]
        if unassigned_only:
            candidates = [lead for lead in candidates if lead.assigned_to_id is None]
        elif assigned_to_id is not None:
            candidates = [lead for lead in candidates if lead.assigned_to_id == assigned_to_id]

        candidates.sort(key=lambda lead: (lead.created_at, lead.id), reverse=True)

        if cursor is not None:
            cursor_created_at, cursor_id = decode_cursor(cursor)
            candidates = [
                lead
                for lead in candidates
                if (lead.created_at, lead.id) < (cursor_created_at, cursor_id)
            ]

        page = candidates[:limit]
        next_cursor = None
        if len(candidates) > limit:
            last = page[-1]
            assert last.created_at is not None
            next_cursor = encode_cursor(last.created_at, last.id)
        return [deepcopy(lead) for lead in page], next_cursor

    async def soft_delete(self, tx: Transaction, lead_id: UUID, *, now: datetime) -> None:
        lead = self._leads.get(lead_id)
        if lead is not None:
            self._leads[lead_id] = replace(lead, deleted_at=now, updated_at=now)

    async def unassign_all_for_attorney(
        self, tx: Transaction, attorney_id: UUID, *, now: datetime, actor_id: UUID
    ) -> list[UUID]:
        affected: list[UUID] = []
        for lead_id, lead in list(self._leads.items()):
            if lead.assigned_to_id == attorney_id and lead.deleted_at is None:
                self._leads[lead_id] = replace(
                    lead, assigned_to_id=None, assigned_at=None, updated_at=now
                )
                event = LeadEvent(
                    event_type=LeadEventType.UNASSIGNED,
                    created_at=now,
                    actor_id=actor_id,
                    from_assignee_id=attorney_id,
                )
                self._record_event(lead_id, event)
                affected.append(lead_id)
        return affected

    async def list_all_events(
        self, tx: Transaction, *, cursor: str | None, limit: int
    ) -> tuple[list[AuditEntry], str | None]:
        records = sorted(self._event_log, key=lambda r: (r[2].created_at, r[0]), reverse=True)

        if cursor is not None:
            cursor_created_at, cursor_id = decode_cursor(cursor)
            records = [
                r for r in records if (r[2].created_at, r[0]) < (cursor_created_at, cursor_id)
            ]

        page = records[:limit]
        next_cursor = None
        if len(records) > limit:
            last_id, _, last_event = page[-1]
            next_cursor = encode_cursor(last_event.created_at, last_id)
        return [
            AuditEntry(id=event_id, lead_id=lead_id, event=deepcopy(event))
            for event_id, lead_id, event in page
        ], next_cursor
