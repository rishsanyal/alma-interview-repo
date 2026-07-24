"""Hand-written SQL (decision 0011). `docs/SCHEMA.md` is the reference."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from alma_api.domain.enums import LeadEventType, LeadState
from alma_api.domain.lead import Lead, LeadEvent
from alma_api.domain.value_objects import EmailAddress, PersonName
from alma_api.ports.unit_of_work import Transaction


def _row_to_lead(row: Any) -> Lead:
    return Lead(
        id=row["id"],
        first_name=PersonName(row["first_name"]),
        last_name=PersonName(row["last_name"]),
        email=EmailAddress(row["email"]),
        resume_key=row["resume_key"],
        resume_filename=row["resume_filename"],
        resume_content_type=row["resume_content_type"],
        resume_size_bytes=row["resume_size_bytes"],
        resume_sha256=row["resume_sha256"],
        state=LeadState(row["state"]),
        assigned_to_id=row["assigned_to_id"],
        assigned_at=row["assigned_at"],
        reached_out_at=row["reached_out_at"],
        reached_out_by_id=row["reached_out_by_id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        deleted_at=row["deleted_at"],
    )


def _row_to_event(row: Any) -> LeadEvent:
    return LeadEvent(
        event_type=LeadEventType(row["event_type"]),
        created_at=row["created_at"],
        actor_id=row["actor_id"],
        from_state=LeadState(row["from_state"]) if row["from_state"] else None,
        to_state=LeadState(row["to_state"]) if row["to_state"] else None,
        from_assignee_id=row["from_assignee_id"],
        to_assignee_id=row["to_assignee_id"],
    )


async def _insert_event(tx: Transaction, lead_id: UUID, event: LeadEvent) -> None:
    await tx.execute(
        "INSERT INTO lead_events "
        "(lead_id, event_type, actor_id, from_state, to_state, "
        " from_assignee_id, to_assignee_id, created_at) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
        lead_id,
        event.event_type.value,
        event.actor_id,
        event.from_state.value if event.from_state else None,
        event.to_state.value if event.to_state else None,
        event.from_assignee_id,
        event.to_assignee_id,
        event.created_at,
    )


class PgLeadRepository:
    async def add(self, tx: Transaction, lead: Lead, events: list[LeadEvent]) -> None:
        # created_at/updated_at are taken from `lead`, not the column DEFAULT:
        # a repeat submission's ordering in the queue (decision 0010) depends
        # on the moment the service layer stamped via the Clock port, which a
        # DB-side now() cannot reproduce for a fake Clock in tests.
        await tx.execute(
            "INSERT INTO leads "
            "(id, first_name, last_name, email, state, assigned_to_id, assigned_at, "
            " resume_key, resume_filename, resume_content_type, resume_size_bytes, "
            " resume_sha256, reached_out_at, reached_out_by_id, created_at, updated_at, "
            " deleted_at) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17)",
            lead.id,
            str(lead.first_name),
            str(lead.last_name),
            str(lead.email),
            lead.state.value,
            lead.assigned_to_id,
            lead.assigned_at,
            lead.resume_key,
            lead.resume_filename,
            lead.resume_content_type,
            lead.resume_size_bytes,
            lead.resume_sha256,
            lead.reached_out_at,
            lead.reached_out_by_id,
            lead.created_at,
            lead.updated_at,
            lead.deleted_at,
        )
        for event in events:
            await _insert_event(tx, lead.id, event)

    async def get(self, tx: Transaction, lead_id: UUID) -> Lead | None:
        # Soft-deleted rows are invisible here, not just filtered at the API —
        # a missing id and a deleted one must be indistinguishable to every
        # caller (404 over 403, decision 0008).
        row = await tx.fetchrow("SELECT * FROM leads WHERE id = $1 AND deleted_at IS NULL", lead_id)
        return _row_to_lead(row) if row else None

    async def list_events(self, tx: Transaction, lead_id: UUID) -> list[LeadEvent]:
        rows = await tx.fetch(
            "SELECT * FROM lead_events WHERE lead_id = $1 ORDER BY created_at, id", lead_id
        )
        return [_row_to_event(r) for r in rows]

    async def count_other_submissions(
        self, tx: Transaction, lead_id: UUID, email: EmailAddress
    ) -> int:
        count = await tx.fetchval(
            "SELECT count(*) FROM leads WHERE email = $1 AND id <> $2 AND deleted_at IS NULL",
            str(email),
            lead_id,
        )
        return int(count)

    async def list_queued(self, tx: Transaction, *, limit: int) -> list[UUID]:
        rows = await tx.fetch(
            "SELECT id FROM leads "
            "WHERE assigned_to_id IS NULL AND deleted_at IS NULL "
            "ORDER BY created_at, id LIMIT $1 FOR UPDATE SKIP LOCKED",
            limit,
        )
        return [r["id"] for r in rows]

    async def assign(
        self,
        tx: Transaction,
        lead_id: UUID,
        attorney_id: UUID,
        *,
        now: datetime,
        event: LeadEvent,
    ) -> None:
        await tx.execute(
            "UPDATE leads SET assigned_to_id = $1, assigned_at = $2 WHERE id = $3",
            attorney_id,
            now,
            lead_id,
        )
        await _insert_event(tx, lead_id, event)

    async def save_transition(self, tx: Transaction, lead: Lead, event: LeadEvent) -> None:
        await tx.execute(
            "UPDATE leads SET state = $1, reached_out_at = $2, reached_out_by_id = $3 "
            "WHERE id = $4",
            lead.state.value,
            lead.reached_out_at,
            lead.reached_out_by_id,
            lead.id,
        )
        await _insert_event(tx, lead.id, event)
