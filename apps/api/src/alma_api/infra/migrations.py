"""Hand-rolled migration runner (decision 0011).

Split deliberately into pure planning (`discover`, `plan`) and an I/O shell
(`apply_pending`), so the part that decides *what* to run is unit-testable with
no database, and the part that touches Postgres is as small as possible.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import asyncpg


class ChecksumMismatchError(Exception):
    """An already-applied migration file was edited after the fact.

    The characteristic failure of hand-rolled migration tooling: it works on
    the machine that edited the file and silently diverges everywhere else.
    Refusing to start is cheaper than debugging that divergence.
    """


@dataclass(frozen=True)
class Migration:
    version: str  # filename without extension, e.g. "0001_extensions_and_enums"
    sql: str
    checksum: str  # sha256 hex digest of `sql`, as applied


def _checksum(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


def discover(migrations_dir: Path) -> list[Migration]:
    """Every `.sql` file in the directory, ordered by filename.

    Numeric filename prefixes are what give migrations their order — this
    function trusts that convention rather than enforcing it, because
    enforcing it (e.g. requiring strictly sequential integers) would make
    renumbering a routine change into a breaking one.
    """
    migrations = []
    for path in sorted(migrations_dir.glob("*.sql")):
        sql = path.read_text()
        migrations.append(Migration(version=path.stem, sql=sql, checksum=_checksum(sql)))
    return migrations


def plan(migrations: list[Migration], applied: dict[str, str]) -> list[Migration]:
    """Which migrations to run, given what the database already recorded.

    `applied` maps version -> checksum, as read from `schema_migrations`.
    """
    pending = []
    for migration in migrations:
        recorded_checksum = applied.get(migration.version)
        if recorded_checksum is None:
            pending.append(migration)
        elif recorded_checksum != migration.checksum:
            raise ChecksumMismatchError(
                f"{migration.version} has changed since it was applied "
                f"(recorded {recorded_checksum[:12]}…, now {migration.checksum[:12]}…). "
                "Edited migrations diverge silently between machines — write a new "
                "migration instead of editing this one."
            )
    return pending


_BOOTSTRAP_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    text        PRIMARY KEY,
    checksum   char(64)    NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
);
"""


async def apply_pending(pool: asyncpg.Pool, migrations_dir: Path) -> list[str]:
    """Apply every unapplied migration, each in its own transaction.

    Postgres has transactional DDL, so a failing migration rolls back
    completely rather than leaving a half-created table behind.

    Returns the versions actually applied, in order.
    """
    await pool.execute(_BOOTSTRAP_SQL)

    rows = await pool.fetch("SELECT version, checksum FROM schema_migrations")
    applied = {row["version"]: row["checksum"] for row in rows}

    migrations = discover(migrations_dir)
    pending = plan(migrations, applied)

    applied_versions = []
    for migration in pending:
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute(migration.sql)
            await conn.execute(
                "INSERT INTO schema_migrations (version, checksum) VALUES ($1, $2)",
                migration.version,
                migration.checksum,
            )
        applied_versions.append(migration.version)

    return applied_versions
