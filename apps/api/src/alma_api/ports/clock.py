"""Time as a port.

Every domain method that stamps `now()` takes it as a parameter rather than
calling `datetime.now()` itself — that is what lets `Lead.mark_reached_out`
(domain/lead.py) be tested with an exact, controllable timestamp instead of a
`freeze_time` decorator. `Clock` is the service-layer equivalent: one call site
per request, injected, fakeable.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FixedClock:
    """Advances only when told to. The fake half of the Clock contract."""

    def __init__(self, start: datetime) -> None:
        self._current = start

    def now(self) -> datetime:
        return self._current

    def advance(self, **timedelta_kwargs: float) -> None:
        from datetime import timedelta

        self._current += timedelta(**timedelta_kwargs)
