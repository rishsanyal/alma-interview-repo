from __future__ import annotations

from datetime import datetime
from typing import Protocol
from uuid import UUID

from alma_api.domain.lead import Lead, LeadEvent
from alma_api.domain.value_objects import EmailAddress
from alma_api.ports.unit_of_work import Transaction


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
