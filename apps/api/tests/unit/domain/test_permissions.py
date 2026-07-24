from __future__ import annotations

import pytest

from alma_api.domain.enums import Permission, UserRole
from alma_api.domain.permissions import ROLE_PERMISSIONS, has_permission

pytestmark = pytest.mark.unit


def test_admin_holds_every_attorney_permission() -> None:
    """The property that matters most: an admin can never accidentally lack an
    attorney capability, because ADMIN is defined as a superset rather than a
    parallel list (decision 0003).
    """
    assert ROLE_PERMISSIONS[UserRole.ATTORNEY] <= ROLE_PERMISSIONS[UserRole.ADMIN]


def test_attorney_lacks_admin_only_permissions() -> None:
    admin_only = ROLE_PERMISSIONS[UserRole.ADMIN] - ROLE_PERMISSIONS[UserRole.ATTORNEY]

    assert admin_only == {
        Permission.LEAD_ASSIGN,
        Permission.LEAD_DELETE,
        Permission.USER_MANAGE,
        Permission.AUDIT_READ,
    }
    for permission in admin_only:
        assert not has_permission(UserRole.ATTORNEY, permission)


@pytest.mark.parametrize("permission", [Permission.LEAD_READ, Permission.LEAD_TRANSITION])
def test_attorney_holds_the_baseline_permissions(permission: Permission) -> None:
    assert has_permission(UserRole.ATTORNEY, permission)


def test_every_permission_is_granted_to_at_least_one_role() -> None:
    """A permission nobody holds would be dead code — this would catch it."""
    granted = ROLE_PERMISSIONS[UserRole.ATTORNEY] | ROLE_PERMISSIONS[UserRole.ADMIN]

    assert granted == set(Permission)
