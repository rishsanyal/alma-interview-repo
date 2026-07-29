"""Hand-written SQL (decision 0011). `docs/SCHEMA.md` is the reference."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from alma_api.domain.enums import UserRole
from alma_api.domain.user import User
from alma_api.domain.value_objects import EmailAddress, PersonName
from alma_api.ports.unit_of_work import Transaction


def _row_to_user(row: Any) -> User:
    return User(
        id=row["id"],
        email=EmailAddress(row["email"]),
        full_name=PersonName(row["full_name"]),
        hashed_password=row["hashed_password"],
        role=UserRole(row["role"]),
        is_active=row["is_active"],
        last_assigned_at=row["last_assigned_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class PgUserRepository:
    async def add(self, tx: Transaction, user: User) -> None:
        await tx.execute(
            "INSERT INTO users "
            "(id, email, full_name, hashed_password, role, is_active, last_assigned_at) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7)",
            user.id,
            str(user.email),
            str(user.full_name),
            user.hashed_password,
            user.role.value,
            user.is_active,
            user.last_assigned_at,
        )

    async def get(self, tx: Transaction, user_id: UUID) -> User | None:
        row = await tx.fetchrow("SELECT * FROM users WHERE id = $1", user_id)
        return _row_to_user(row) if row else None

    async def get_by_email(self, tx: Transaction, email: EmailAddress) -> User | None:
        # citext makes this comparison case-insensitive at the database level
        # (docs/SCHEMA.md) — nothing extra needed here.
        row = await tx.fetchrow("SELECT * FROM users WHERE email = $1", str(email))
        return _row_to_user(row) if row else None

    async def claim_next_attorney(self, tx: Transaction, *, now: datetime) -> UUID | None:
        # Select-and-stamp in one statement rather than two round trips: the
        # CTE's row lock (FOR UPDATE SKIP LOCKED) is held until this single
        # statement completes, so there is no window between "picked" and
        # "stamped" for a concurrent claim to land on the same attorney.
        row = await tx.fetchrow(
            """
            WITH candidate AS (
                SELECT id FROM users
                 WHERE role = 'ATTORNEY' AND is_active
                 ORDER BY last_assigned_at ASC NULLS FIRST, id
                 LIMIT 1
                   FOR UPDATE SKIP LOCKED
            )
            UPDATE users SET last_assigned_at = $1
            FROM candidate
            WHERE users.id = candidate.id
            RETURNING users.id
            """,
            now,
        )
        return row["id"] if row else None

    async def list_all(self, tx: Transaction) -> list[User]:
        rows = await tx.fetch("SELECT * FROM users ORDER BY created_at DESC, id DESC")
        return [_row_to_user(r) for r in rows]

    async def update(self, tx: Transaction, user: User, *, now: datetime) -> None:
        await tx.execute(
            "UPDATE users SET full_name = $1, role = $2, is_active = $3, "
            "last_assigned_at = $4, updated_at = $5 WHERE id = $6",
            str(user.full_name),
            user.role.value,
            user.is_active,
            user.last_assigned_at,
            now,
            user.id,
        )
