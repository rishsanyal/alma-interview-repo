from __future__ import annotations

import pytest

from alma_api.domain.value_objects import (
    EmailAddress,
    InvalidEmailError,
    InvalidNameError,
    PersonName,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("raw", ["prospect@example.com", "  spaced@example.com  ", "a@b.co"])
def test_valid_emails_are_accepted_and_whitespace_trimmed(raw: str) -> None:
    assert EmailAddress(raw).value == raw.strip()


@pytest.mark.parametrize(
    "raw", ["", "not-an-email", "missing-domain@", "@missing-local.com", "a b@example.com"]
)
def test_invalid_emails_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidEmailError):
        EmailAddress(raw)


def test_email_does_not_lowercase_itself() -> None:
    """citext owns case-insensitive comparison at the database layer
    (docs/SCHEMA.md); the domain object must not duplicate that rule, or the
    two could someday disagree about what "equal" means.
    """
    assert EmailAddress("Prospect@Example.com").value == "Prospect@Example.com"


@pytest.mark.parametrize("raw", ["Dana", "  Priya  ", "O'Brien"])
def test_valid_names_are_accepted_and_trimmed(raw: str) -> None:
    assert PersonName(raw).value == raw.strip()


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_empty_or_whitespace_only_names_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidNameError):
        PersonName(raw)
