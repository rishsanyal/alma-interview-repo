"""The migration mechanism itself, against a real Postgres.

Each test gets its own empty database (`scratch_pool`) rather than the shared
session schema — these tests are about the runner, not about the application's
tables, and must not leave state for anything else to trip over.
"""

from __future__ import annotations

from pathlib import Path

import asyncpg
import pytest

from alma_api.infra.migrations import ChecksumMismatchError, apply_pending

pytestmark = pytest.mark.integration


async def test_migrations_apply_from_empty_in_order(
    scratch_pool: asyncpg.Pool, migrations_dir: Path
) -> None:
    applied = await apply_pending(scratch_pool, migrations_dir)

    assert applied == [
        "0001_extensions_and_enums",
        "0002_users",
        "0003_leads",
        "0004_lead_events",
    ]
    tables = await scratch_pool.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    assert {r["tablename"] for r in tables} >= {"users", "leads", "lead_events"}


async def test_reapplying_is_a_noop(scratch_pool: asyncpg.Pool, migrations_dir: Path) -> None:
    await apply_pending(scratch_pool, migrations_dir)

    second_run = await apply_pending(scratch_pool, migrations_dir)

    assert second_run == []


async def test_editing_an_applied_migration_fails_the_checksum_guard(
    scratch_pool: asyncpg.Pool, tmp_path: Path
) -> None:
    migration_file = tmp_path / "0001_probe.sql"
    migration_file.write_text("CREATE TABLE probe (id int PRIMARY KEY);")
    await apply_pending(scratch_pool, tmp_path)

    # Someone edits the already-applied file after the fact.
    migration_file.write_text("CREATE TABLE probe (id int PRIMARY KEY, extra text);")

    with pytest.raises(ChecksumMismatchError, match="0001_probe"):
        await apply_pending(scratch_pool, tmp_path)


async def test_a_broken_migration_rolls_back_completely(
    scratch_pool: asyncpg.Pool, tmp_path: Path
) -> None:
    (tmp_path / "0001_good.sql").write_text("CREATE TABLE good (id int PRIMARY KEY);")
    (tmp_path / "0002_broken.sql").write_text(
        "CREATE TABLE partial (id int PRIMARY KEY); SELECT 1/0;"
    )

    with pytest.raises(asyncpg.PostgresError):
        await apply_pending(scratch_pool, tmp_path)

    # The failing migration left no trace: not the table it tried to create,
    # not a record in schema_migrations. Transactional DDL means "half applied"
    # is not a state this system can end up in.
    tables = await scratch_pool.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    names = {r["tablename"] for r in tables}
    assert "partial" not in names
    assert "good" in names  # the migration before it did commit

    versions = await scratch_pool.fetch("SELECT version FROM schema_migrations")
    assert {r["version"] for r in versions} == {"0001_good"}
