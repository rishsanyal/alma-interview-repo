from __future__ import annotations

from datetime import datetime
from typing import Protocol
from uuid import UUID

from alma_api.domain.user import User
from alma_api.domain.value_objects import EmailAddress
from alma_api.ports.unit_of_work import Transaction


class UserRepository(Protocol):
    async def add(self, tx: Transaction, user: User) -> None: ...
    async def get(self, tx: Transaction, user_id: UUID) -> User | None: ...
    async def get_by_email(self, tx: Transaction, email: EmailAddress) -> User | None: ...

    async def claim_next_attorney(self, tx: Transaction, *, now: datetime) -> UUID | None:
        """Atomically pick the least-recently-assigned active attorney and
        stamp `last_assigned_at = now` (decision 0010). One call claims one
        attorney for one lead. Returns `None` if no active attorney exists —
        never an error; the caller queues the lead instead.
        """
        ...
