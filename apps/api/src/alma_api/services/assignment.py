"""Assignment selector and queue drain (decision 0010).

Pure orchestration over `LeadRepository`/`UserRepository` — no framework
imports, so it passes `test_architecture.py`. Chunk 5 wires `drain_queue` into
an ARQ job; chunk 6 wires `assign_or_queue` into lead submission. Chunk 3 tests
it directly, ahead of either caller existing.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from alma_api.domain.enums import LeadEventType
from alma_api.domain.lead import LeadEvent
from alma_api.ports.lead_repository import LeadRepository
from alma_api.ports.unit_of_work import Transaction
from alma_api.ports.user_repository import UserRepository


async def assign_or_queue(
    tx: Transaction,
    lead_repo: LeadRepository,
    user_repo: UserRepository,
    lead_id: UUID,
    *,
    now: datetime,
) -> UUID | None:
    """Claim the next attorney for one lead. Leaves the lead queued — never an
    error — if no active attorney exists.
    """
    attorney_id = await user_repo.claim_next_attorney(tx, now=now)
    if attorney_id is None:
        return None

    event = LeadEvent(event_type=LeadEventType.ASSIGNED, created_at=now, to_assignee_id=attorney_id)
    await lead_repo.assign(tx, lead_id, attorney_id, now=now, event=event)
    return attorney_id


async def drain_queue(
    tx: Transaction,
    lead_repo: LeadRepository,
    user_repo: UserRepository,
    *,
    now: datetime,
    batch_size: int = 100,
) -> int:
    """Assign queued leads FIFO until either the queue or the attorney pool
    runs out. A no-op, not an error, when there is nothing to drain either way.
    """
    queued = await lead_repo.list_queued(tx, limit=batch_size)
    assigned = 0
    for i, lead_id in enumerate(queued):
        # Each claim gets its own instant, one tick apart. Reusing a single
        # `now` for the whole batch ties every attorney's last_assigned_at
        # together after the first rotation, collapsing round-robin onto
        # whichever attorney sorts first by id (caught by
        # test_drain_queue_distributes_evenly_across_attorneys).
        claimed_at = now + timedelta(microseconds=i)
        if await assign_or_queue(tx, lead_repo, user_repo, lead_id, now=claimed_at) is None:
            break
        assigned += 1
    return assigned
