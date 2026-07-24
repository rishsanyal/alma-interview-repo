"""Enum values mirror the Postgres enum labels exactly (docs/SCHEMA.md), so
mapping a row to a domain object is identity, never translation.
"""

from __future__ import annotations

from enum import StrEnum


class UserRole(StrEnum):
    ATTORNEY = "ATTORNEY"
    ADMIN = "ADMIN"


class LeadState(StrEnum):
    PENDING = "PENDING"
    REACHED_OUT = "REACHED_OUT"


class LeadEventType(StrEnum):
    SUBMITTED = "SUBMITTED"
    ASSIGNED = "ASSIGNED"
    UNASSIGNED = "UNASSIGNED"
    STATE_CHANGED = "STATE_CHANGED"


class Permission(StrEnum):
    """Endpoints declare a permission, never a role (decision 0003).

    Adding a role becomes a dict entry in ROLE_PERMISSIONS rather than a hunt
    through handlers for a missed `if role == ...` check.
    """

    LEAD_READ = "LEAD_READ"
    LEAD_TRANSITION = "LEAD_TRANSITION"
    LEAD_ASSIGN = "LEAD_ASSIGN"
    LEAD_DELETE = "LEAD_DELETE"
    USER_MANAGE = "USER_MANAGE"
    AUDIT_READ = "AUDIT_READ"
