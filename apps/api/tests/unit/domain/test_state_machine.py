from __future__ import annotations

import pytest

from alma_api.domain.enums import LeadState
from alma_api.domain.lead import InvalidTransitionError, LeadStateMachine

pytestmark = pytest.mark.unit


def test_pending_to_reached_out_is_allowed() -> None:
    LeadStateMachine.validate(LeadState.PENDING, LeadState.REACHED_OUT)  # does not raise


def test_reached_out_to_reached_out_is_rejected() -> None:
    """The machine itself stays strict about same-state pairs. Idempotency for
    a repeat mark-as-reached-out lives one layer up, in `Lead.mark_reached_out`,
    which checks state before ever reaching this validator (decision 0007).
    """
    with pytest.raises(InvalidTransitionError):
        LeadStateMachine.validate(LeadState.REACHED_OUT, LeadState.REACHED_OUT)


def test_reached_out_to_pending_is_rejected() -> None:
    """There is no walking a lead backwards — an unknown/unsupported target."""
    with pytest.raises(InvalidTransitionError):
        LeadStateMachine.validate(LeadState.REACHED_OUT, LeadState.PENDING)


def test_pending_to_pending_is_rejected() -> None:
    with pytest.raises(InvalidTransitionError):
        LeadStateMachine.validate(LeadState.PENDING, LeadState.PENDING)
