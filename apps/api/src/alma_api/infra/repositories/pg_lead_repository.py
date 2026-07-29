"""Hand-written SQL (decision 0011). `docs/SCHEMA.md` is the reference."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from alma_api.domain.enums import LeadEventType, LeadState
from alma_api.domain.lead import Lead, LeadEvent
from alma_api.domain.value_objects import EmailAddress, PersonName
from alma_api.ports.lead_repository import AuditEntry
from alma_api.ports.pagination import decode_cursor, encode_cursor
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
        conditions = ["deleted_at IS NULL"]
        params: list[Any] = []

        if state is not None:
            params.append(state.value)
            conditions.append(f"state = ${len(params)}")
        if q:
            params.append(f"%{q}%")
            idx = len(params)
            conditions.append(
                f"(first_name ILIKE ${idx} OR last_name ILIKE ${idx} OR email ILIKE ${idx})"
            )
        if unassigned_only:
            conditions.append("assigned_to_id IS NULL")
        elif assigned_to_id is not None:
            params.append(assigned_to_id)
            conditions.append(f"assigned_to_id = ${len(params)}")
        if cursor is not None:
            cursor_created_at, cursor_id = decode_cursor(cursor)
            params.append(cursor_created_at)
            params.append(cursor_id)
            conditions.append(f"(created_at, id) < (${len(params) - 1}, ${len(params)})")

        params.append(limit + 1)
        query = (
            "SELECT * FROM leads WHERE "
            + " AND ".join(conditions)
            + f" ORDER BY created_at DESC, id DESC LIMIT ${len(params)}"
        )
        rows = await tx.fetch(query, *params)
        leads = [_row_to_lead(r) for r in rows[:limit]]
        next_cursor = None
        if len(rows) > limit:
            last = leads[-1]
            assert last.created_at is not None
            next_cursor = encode_cursor(last.created_at, last.id)
        return leads, next_cursor

    async def soft_delete(self, tx: Transaction, lead_id: UUID, *, now: datetime) -> None:
        await tx.execute(
            "UPDATE leads SET deleted_at = $1, updated_at = $1 WHERE id = $2", now, lead_id
        )

    async def unassign_all_for_attorney(
        self, tx: Transaction, attorney_id: UUID, *, now: datetime, actor_id: UUID
    ) -> list[UUID]:
        rows = await tx.fetch(
            "UPDATE leads SET assigned_to_id = NULL, assigned_at = NULL, updated_at = $1 "
            "WHERE assigned_to_id = $2 AND deleted_at IS NULL "
            "RETURNING id",
            now,
            attorney_id,
        )
        lead_ids = [r["id"] for r in rows]
        for lead_id in lead_ids:
            event = LeadEvent(
                event_type=LeadEventType.UNASSIGNED,
                created_at=now,
                actor_id=actor_id,
                from_assignee_id=attorney_id,
            )
            await _insert_event(tx, lead_id, event)
        return lead_ids

    async def list_all_events(
        self, tx: Transaction, *, cursor: str | None, limit: int
    ) -> tuple[list[AuditEntry], str | None]:
        conditions = ["true"]
        params: list[Any] = []

        if cursor is not None:
            cursor_created_at, cursor_id = decode_cursor(cursor)
            params.append(cursor_created_at)
            params.append(cursor_id)
            conditions.append(f"(created_at, id) < (${len(params) - 1}, ${len(params)})")

        params.append(limit + 1)
        query = (
            "SELECT id, lead_id, event_type, actor_id, from_state, to_state, "
            "from_assignee_id, to_assignee_id, created_at FROM lead_events WHERE "
            + " AND ".join(conditions)
            + f" ORDER BY created_at DESC, id DESC LIMIT ${len(params)}"
        )
        rows = await tx.fetch(query, *params)
        entries = [
            AuditEntry(id=row["id"], lead_id=row["lead_id"], event=_row_to_event(row))
            for row in rows[:limit]
        ]
        next_cursor = None
        if len(rows) > limit:
            last_row = rows[limit - 1]
            next_cursor = encode_cursor(last_row["created_at"], last_row["id"])
        return entries, next_cursor
