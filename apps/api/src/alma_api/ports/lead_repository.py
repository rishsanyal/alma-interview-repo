from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from alma_api.domain.enums import LeadState
from alma_api.domain.lead import Lead, LeadEvent
from alma_api.domain.value_objects import EmailAddress
from alma_api.ports.unit_of_work import Transaction


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """One `lead_events` row plus the `lead_id` `LeadEvent` deliberately omits
    (domain/lead.py) — the cross-lead audit log needs it, a per-lead timeline
    does not. `id` is the row's own identity, used as the pagination
    tie-breaker the same way `Lead.id` is for the leads list.
    """

    id: UUID
    lead_id: UUID
    event: LeadEvent


class LeadRepository(Protocol):
    async def add(self, tx: Transaction, lead: Lead, events: list[LeadEvent]) -> None:
        """Insert the lead and its initial event(s) together."""
        ...

    async def get(self, tx: Transaction, lead_id: UUID) -> Lead | None:
        """`None` for a missing id and for a soft-deleted one alike — the
        caller cannot tell the difference, by design (404 over 403, 0008).
        """
        ...

    async def list_events(self, tx: Transaction, lead_id: UUID) -> list[LeadEvent]:
        """Oldest first: the order the timeline is meant to be read in."""
        ...

    async def count_other_submissions(
        self, tx: Transaction, lead_id: UUID, email: EmailAddress
    ) -> int:
        """How many other live leads share this email (decision 0012)."""
        ...

    async def list_queued(self, tx: Transaction, *, limit: int) -> list[UUID]:
        """Up to `limit` unassigned lead ids, oldest first, locked so a
        concurrent drain cannot claim the same lead twice (decision 0010).
        """
        ...

    async def assign(
        self,
        tx: Transaction,
        lead_id: UUID,
        attorney_id: UUID,
        *,
        now: datetime,
        event: LeadEvent,
    ) -> None:
        """Record that `attorney_id` now owns this lead, plus the event."""
        ...

    async def save_transition(self, tx: Transaction, lead: Lead, event: LeadEvent) -> None:
        """Persist a lead already mutated in memory (e.g. by
        `Lead.mark_reached_out`) plus the event it produced.
        """
        ...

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
        """Newest-first (`created_at DESC, id DESC`), cursor-paginated over
        `(created_at, id)` (decision 0008). Soft-deleted rows are excluded,
        same as `get`. `q` matches against name/email (case-insensitive
        substring). `unassigned_only` takes precedence over `assigned_to_id`
        if a caller somehow sets both. Returns `(page, next_cursor)` —
        `next_cursor` is `None` on the last page. Raises
        `ports.pagination.InvalidCursorError` for a tampered cursor.
        """
        ...

    async def soft_delete(self, tx: Transaction, lead_id: UUID, *, now: datetime) -> None:
        """Sets `deleted_at`. `lead_events` rows are left exactly as they
        are — the schema's `ON DELETE CASCADE` on `lead_id` never fires here
        because this is a soft delete, not a row delete (docs/SCHEMA.md).
        """
        ...

    async def unassign_all_for_attorney(
        self, tx: Transaction, attorney_id: UUID, *, now: datetime, actor_id: UUID
    ) -> list[UUID]:
        """Returns *every* one of `attorney_id`'s non-deleted leads to the
        queue — `REACHED_OUT` ones included (decision 0010: assignment models
        ownership of the relationship, not just who acts next). Writes one
        `UNASSIGNED` `LeadEvent` per affected lead (`lead_events_shape`,
        docs/SCHEMA.md). Returns the affected lead ids so the caller can drain
        the queue immediately afterwards.
        """
        ...

    async def list_all_events(
        self, tx: Transaction, *, cursor: str | None, limit: int
    ) -> tuple[list[AuditEntry], str | None]:
        """Cross-lead event log, newest-first, cursor-paginated the same way
        as `list_leads` (decision 0008) — the audit view's source.
        """
        ...
