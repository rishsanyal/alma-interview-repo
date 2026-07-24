"""The Lead aggregate and its state machine (decisions 0007, 0010).

Explicit state machine + append-only event log, not event sourcing: two states
and one legal transition do not justify treating events as the source of truth
(0007 rejects that option outright as disproportionate).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from alma_api.domain.enums import LeadEventType, LeadState
from alma_api.domain.value_objects import EmailAddress, PersonName

# The only legal transition. Generalised as a set of (from, to) pairs rather
# than a single hardcoded check, so a second lifecycle stage would extend a
# table instead of rewriting a conditional.
_ALLOWED_TRANSITIONS: frozenset[tuple[LeadState, LeadState]] = frozenset(
    {(LeadState.PENDING, LeadState.REACHED_OUT)}
)


class InvalidTransitionError(Exception):
    """Raised for any (from, to) pair not in the allowed set — including a
    same-state pair. Re-marking an already-REACHED_OUT lead is handled as
    idempotent success one layer up, in `Lead.mark_reached_out`, which checks
    state before ever calling `validate`. The machine itself stays strict:
    every pair is either the one legal transition or an error, with no
    special-cased exceptions baked into the table.
    """


class LeadStateMachine:
    @staticmethod
    def validate(from_state: LeadState, to_state: LeadState) -> None:
        if (from_state, to_state) not in _ALLOWED_TRANSITIONS:
            raise InvalidTransitionError(
                f"cannot transition a lead from {from_state} to {to_state}"
            )


@dataclass(frozen=True, slots=True)
class LeadEvent:
    """One row of the lead_events timeline (docs/SCHEMA.md).

    `lead_id` is deliberately absent: this object is returned by domain methods
    before the lead is necessarily persisted, and it is the repository's job to
    associate it with a lead id at insert time.
    """

    event_type: LeadEventType
    created_at: datetime
    actor_id: UUID | None = None  # None = the system acted
    from_state: LeadState | None = None
    to_state: LeadState | None = None
    from_assignee_id: UUID | None = None
    to_assignee_id: UUID | None = None


@dataclass(slots=True)
class Lead:
    id: UUID
    first_name: PersonName
    last_name: PersonName
    email: EmailAddress
    resume_key: str
    resume_filename: str
    resume_content_type: str
    resume_size_bytes: int
    resume_sha256: str
    state: LeadState = LeadState.PENDING
    assigned_to_id: UUID | None = None
    assigned_at: datetime | None = None
    reached_out_at: datetime | None = None
    reached_out_by_id: UUID | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    deleted_at: datetime | None = None

    def mark_reached_out(self, *, actor_id: UUID, now: datetime) -> LeadEvent | None:
        """Idempotent by design (decision 0007): re-marking an already
        REACHED_OUT lead is a no-op, not an error — the caller's intent is
        already satisfied, and raising would be a lie about the world. Returns
        `None` in that case so the service layer knows to skip writing an
        audit row rather than recording a transition that did not happen.
        """
        if self.state is LeadState.REACHED_OUT:
            return None

        LeadStateMachine.validate(self.state, LeadState.REACHED_OUT)

        event = LeadEvent(
            event_type=LeadEventType.STATE_CHANGED,
            actor_id=actor_id,
            from_state=self.state,
            to_state=LeadState.REACHED_OUT,
            created_at=now,
        )
        self.state = LeadState.REACHED_OUT
        self.reached_out_at = now
        self.reached_out_by_id = actor_id
        self.updated_at = now
        return event
