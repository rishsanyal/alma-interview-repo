"""Role -> permission map (decision 0003).

ADMIN is defined as a superset of ATTORNEY rather than a parallel list, so an
admin can never accidentally lack an attorney capability — the failure mode of
scattering `if role == ADMIN` checks through handlers.
"""

from __future__ import annotations

from alma_api.domain.enums import Permission, UserRole

_ATTORNEY_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.LEAD_READ,
        Permission.LEAD_TRANSITION,
    }
)

ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.ATTORNEY: _ATTORNEY_PERMISSIONS,
    UserRole.ADMIN: _ATTORNEY_PERMISSIONS
    | {
        Permission.LEAD_ASSIGN,
        Permission.LEAD_DELETE,
        Permission.USER_MANAGE,
        Permission.AUDIT_READ,
    },
}


def has_permission(role: UserRole, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[role]
