"""Small validated wrappers around primitive strings.

Validation happens once, at construction, rather than being re-checked (or
forgotten) at every call site that touches an email or a name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Deliberately permissive: format validity only, not deliverability. Confirming
# an address is real is the job of double opt-in, which decision 0012
# explicitly rejects — friction on this form directly costs prospects.
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class InvalidEmailError(ValueError):
    pass


class InvalidNameError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class EmailAddress:
    value: str

    def __post_init__(self) -> None:
        candidate = self.value.strip()
        if not _EMAIL_RE.match(candidate):
            raise InvalidEmailError(f"{self.value!r} is not a valid email address")
        # citext handles case-insensitive comparison and storage (docs/SCHEMA.md);
        # the domain object normalises whitespace only, so it does not duplicate
        # a comparison rule the database already owns.
        object.__setattr__(self, "value", candidate)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class PersonName:
    value: str

    def __post_init__(self) -> None:
        candidate = self.value.strip()
        if not candidate:
            raise InvalidNameError("a name cannot be empty or only whitespace")
        object.__setattr__(self, "value", candidate)

    def __str__(self) -> str:
        return self.value
