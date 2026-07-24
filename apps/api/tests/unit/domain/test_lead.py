from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from alma_api.domain.enums import LeadEventType, LeadState
from alma_api.domain.lead import Lead
from alma_api.domain.value_objects import EmailAddress, PersonName

pytestmark = pytest.mark.unit


def _lead(**overrides: object) -> Lead:
    defaults: dict[str, object] = {
        "id": uuid4(),
        "first_name": PersonName("Priya"),
        "last_name": PersonName("Sharma"),
        "email": EmailAddress("priya@example.com"),
        "resume_key": "ab/cd/lead-id/resume.pdf",
        "resume_filename": "priya-cv.pdf",
        "resume_content_type": "application/pdf",
        "resume_size_bytes": 1024,
        "resume_sha256": "0" * 64,
    }
    defaults.update(overrides)
    return Lead(**defaults)  # type: ignore[arg-type]


def test_new_lead_is_pending() -> None:
    assert _lead().state is LeadState.PENDING


def test_mark_reached_out_transitions_and_stamps_actor_and_time() -> None:
    lead = _lead()
    actor_id = uuid4()
    now = datetime(2026, 7, 23, tzinfo=UTC)

    event = lead.mark_reached_out(actor_id=actor_id, now=now)

    assert lead.state is LeadState.REACHED_OUT
    assert lead.reached_out_by_id == actor_id
    assert lead.reached_out_at == now
    assert lead.updated_at == now
    assert event is not None
    assert event.event_type is LeadEventType.STATE_CHANGED
    assert event.actor_id == actor_id
    assert event.from_state is LeadState.PENDING
    assert event.to_state is LeadState.REACHED_OUT
    assert event.created_at == now


def test_mark_reached_out_emits_exactly_one_event() -> None:
    lead = _lead()

    event = lead.mark_reached_out(actor_id=uuid4(), now=datetime.now(UTC))

    assert event is not None  # a single, unambiguous event — not a list to iterate


def test_marking_an_already_reached_out_lead_is_a_silent_noop() -> None:
    """Idempotent by design (decision 0007): re-marking is success, not an
    error, because the caller's intent is already satisfied.
    """
    lead = _lead()
    first_actor, second_actor = uuid4(), uuid4()
    first_time = datetime(2026, 7, 23, 9, tzinfo=UTC)
    second_time = datetime(2026, 7, 23, 10, tzinfo=UTC)
    lead.mark_reached_out(actor_id=first_actor, now=first_time)

    event = lead.mark_reached_out(actor_id=second_actor, now=second_time)

    assert event is None  # nothing to write to the audit log
    # The second call must not overwrite who genuinely did it and when.
    assert lead.reached_out_by_id == first_actor
    assert lead.reached_out_at == first_time
