from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from alma_api.domain.enums import Permission, UserRole
from alma_api.domain.permissions import has_permission
from alma_api.domain.value_objects import EmailAddress, PersonName


@dataclass(slots=True)
class User:
    id: UUID
    email: EmailAddress
    full_name: PersonName
    hashed_password: str
    role: UserRole
    is_active: bool = field(default=True)
    last_assigned_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def can(self, permission: Permission) -> bool:
        return has_permission(self.role, permission)
