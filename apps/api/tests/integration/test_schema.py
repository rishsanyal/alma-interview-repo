"""The live schema matches docs/SCHEMA.md.

There is no autogeneration to catch drift for us (decision 0011) — a column
added in SQL but not reflected here would only fail when something touches it.
This file is the substitute: it pins both the things that must be present
(constraints, FKs, triggers) and, just as importantly, the things that must be
*absent*, so an absence that looks like an oversight cannot be "fixed" by
someone who has not read the decision behind it.
"""

from __future__ import annotations

import asyncpg
import pytest

pytestmark = pytest.mark.integration


async def _constraint_exists(pool: asyncpg.Pool, table: str, name: str) -> bool:
    return await pool.fetchval(
        "SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = $1::regclass "
        "AND conname = $2)",
        table,
        name,
    )


async def _fk_delete_rule(pool: asyncpg.Pool, table: str, name: str) -> str:
    """'a' = NO ACTION, 'r' = RESTRICT, 'c' = CASCADE, 'n' = SET NULL.

    Postgres's internal "char" type; asyncpg surfaces it as a single byte
    rather than str, so it is decoded here rather than at every call site.
    """
    value: bytes = await pool.fetchval(
        "SELECT confdeltype FROM pg_constraint WHERE conrelid = $1::regclass AND conname = $2",
        table,
        name,
    )
    return value.decode()


# ---------------------------------------------------------------------------
# Deliberately absent (decisions 0006, 0012) — the drift a "helpful fix" would
# introduce, guarded against directly.
# ---------------------------------------------------------------------------


async def test_leads_email_has_no_unique_constraint(migrated_pool: asyncpg.Pool) -> None:
    """Repeat submissions are legitimate leads, not duplicates (decision 0012).

    A UNIQUE constraint here would 409 a prospect resubmitting a better CV.
    """
    indexes = await migrated_pool.fetch(
        "SELECT indexdef FROM pg_indexes WHERE tablename = 'leads' AND indexdef ILIKE '%email%'"
    )
    assert all("UNIQUE" not in row["indexdef"] for row in indexes)


async def test_leads_email_is_commented_so_the_absence_reads_as_intent(
    migrated_pool: asyncpg.Pool,
) -> None:
    comment = await migrated_pool.fetchval(
        "SELECT col_description('leads'::regclass, "
        "(SELECT attnum FROM pg_attribute WHERE attrelid = 'leads'::regclass "
        " AND attname = 'email'))"
    )
    assert comment is not None
    assert "not unique" in comment.lower()


async def test_leads_id_has_no_default(migrated_pool: asyncpg.Pool) -> None:
    """The application generates lead ids before writing the résumé file,
    because the storage path embeds the id (decision 0006). A database default
    would let a caller silently omit it and desynchronise the row from its file.
    """
    default = await migrated_pool.fetchval(
        "SELECT column_default FROM information_schema.columns "
        "WHERE table_name = 'leads' AND column_name = 'id'"
    )
    assert default is None


async def test_no_foreign_key_from_leads_to_users_for_the_prospect(
    migrated_pool: asyncpg.Pool,
) -> None:
    """Prospects are not users (decision 0012). The only users() references on
    leads are staff: assigned_to_id and reached_out_by_id.
    """
    fk_columns = await migrated_pool.fetch(
        """
        SELECT a.attname
        FROM pg_constraint c
        JOIN unnest(c.conkey) WITH ORDINALITY AS k(attnum, ord) ON true
        JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum
        WHERE c.conrelid = 'leads'::regclass AND c.contype = 'f'
        """
    )
    columns = {r["attname"] for r in fk_columns}
    assert columns == {"assigned_to_id", "reached_out_by_id"}


# ---------------------------------------------------------------------------
# Deliberately present.
# ---------------------------------------------------------------------------


async def test_email_columns_are_case_insensitive(migrated_pool: asyncpg.Pool) -> None:
    types = await migrated_pool.fetch(
        "SELECT table_name, udt_name FROM information_schema.columns "
        "WHERE column_name = 'email' AND table_name IN ('users', 'leads')"
    )
    assert {r["table_name"]: r["udt_name"] for r in types} == {
        "users": "citext",
        "leads": "citext",
    }


@pytest.mark.parametrize(
    ("table", "constraint"),
    [
        ("leads", "leads_assignment_consistent"),
        ("leads", "leads_state_consistent"),
        ("leads", "leads_resume_size_positive"),
        ("lead_events", "lead_events_shape"),
    ],
)
async def test_check_constraints_are_present(
    migrated_pool: asyncpg.Pool, table: str, constraint: str
) -> None:
    assert await _constraint_exists(migrated_pool, table, constraint)


@pytest.mark.parametrize(
    ("table", "fk_name", "expected_rule"),
    [
        # 'r' = ON DELETE RESTRICT. Never SET NULL: in lead_events, a NULL
        # actor already means "the system acted" — nulling a departed user's
        # actions would rewrite history to claim nobody did them.
        ("leads", "leads_assigned_to_id_fkey", "r"),
        ("leads", "leads_reached_out_by_id_fkey", "r"),
        ("lead_events", "lead_events_actor_id_fkey", "r"),
        ("lead_events", "lead_events_from_assignee_id_fkey", "r"),
        ("lead_events", "lead_events_to_assignee_id_fkey", "r"),
        # 'c' = ON DELETE CASCADE. Leads are soft-deleted, so this never fires
        # in practice — it exists for a genuine hard-delete erasure path.
        ("lead_events", "lead_events_lead_id_fkey", "c"),
    ],
)
async def test_foreign_key_delete_rules(
    migrated_pool: asyncpg.Pool, table: str, fk_name: str, expected_rule: str
) -> None:
    assert await _fk_delete_rule(migrated_pool, table, fk_name) == expected_rule


@pytest.mark.parametrize("table", ["users", "leads"])
async def test_updated_at_trigger_is_present(migrated_pool: asyncpg.Pool, table: str) -> None:
    trigger_exists = await migrated_pool.fetchval(
        "SELECT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = $1::regclass AND tgname = $2)",
        table,
        f"{table}_set_updated_at",
    )
    assert trigger_exists


async def test_updated_at_trigger_actually_updates_the_column(
    migrated_pool: asyncpg.Pool,
) -> None:
    """The trigger existing and the trigger working are different claims."""
    await migrated_pool.execute(
        "INSERT INTO users (id, email, full_name, hashed_password, role) "
        "VALUES (gen_random_uuid(), 'trigger-probe@example.com', 'Probe', 'x', 'ATTORNEY')"
    )
    before = await migrated_pool.fetchrow(
        "SELECT id, updated_at FROM users WHERE email = 'trigger-probe@example.com'"
    )

    await migrated_pool.execute(
        "UPDATE users SET full_name = 'Probe Updated' WHERE id = $1", before["id"]
    )
    after = await migrated_pool.fetchrow("SELECT updated_at FROM users WHERE id = $1", before["id"])

    assert after["updated_at"] > before["updated_at"]

    await migrated_pool.execute("DELETE FROM users WHERE id = $1", before["id"])


async def test_users_rotation_index_matches_the_assignment_selector(
    migrated_pool: asyncpg.Pool,
) -> None:
    """The partial index that decision 0010's selector depends on for an
    index-scan rather than a sequential scan as the users table grows.
    """
    indexdef = await migrated_pool.fetchval(
        "SELECT indexdef FROM pg_indexes WHERE indexname = 'users_rotation_idx'"
    )
    assert indexdef is not None
    assert "NULLS FIRST" in indexdef
    assert "WHERE" in indexdef
    assert "ATTORNEY" in indexdef


# ---------------------------------------------------------------------------
# Behavioural: existence tests above prove a constraint is *named*; these
# prove it actually rejects a bad row, not just that it appears in pg_catalog.
# ---------------------------------------------------------------------------

_LEAD_COLUMNS = (
    "id, first_name, last_name, email, resume_key, resume_filename, "
    "resume_content_type, resume_size_bytes, resume_sha256"
)


async def _insert_bad_lead(pool: asyncpg.Pool, extra_columns: str, extra_values: str) -> None:
    await pool.execute(
        f"INSERT INTO leads ({_LEAD_COLUMNS}, {extra_columns}) "
        f"VALUES (gen_random_uuid(), 'A', 'B', 'bad@example.com', 'k', 'f.pdf', "
        f"'application/pdf', 1, repeat('a', 64), {extra_values})"
    )


@pytest.mark.parametrize(
    ("extra_columns", "extra_values"),
    [
        # assigned_at set without assigned_to_id: leads_assignment_consistent.
        ("assigned_at", "now()"),
        # REACHED_OUT with no reached_out_at/by: leads_state_consistent.
        ("state, reached_out_by_id", "'REACHED_OUT', NULL"),
    ],
)
async def test_leads_check_constraints_reject_bad_rows(
    migrated_pool: asyncpg.Pool, extra_columns: str, extra_values: str
) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await _insert_bad_lead(migrated_pool, extra_columns, extra_values)


async def test_leads_resume_size_must_be_positive(migrated_pool: asyncpg.Pool) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await migrated_pool.execute(
            f"INSERT INTO leads ({_LEAD_COLUMNS}) VALUES "
            "(gen_random_uuid(), 'A', 'B', 'bad@example.com', 'k', 'f.pdf', "
            "'application/pdf', 0, repeat('a', 64))"
        )


async def test_repeat_submissions_with_the_same_email_both_persist(
    migrated_pool: asyncpg.Pool,
) -> None:
    """Repeat submissions are legitimate, not duplicates (decision 0012)."""
    email = "repeat-submitter@example.com"
    for _ in range(2):
        await migrated_pool.execute(
            f"INSERT INTO leads ({_LEAD_COLUMNS}) VALUES "
            f"(gen_random_uuid(), 'A', 'B', '{email}', 'k', 'f.pdf', "
            "'application/pdf', 1, repeat('a', 64))"
        )

    count = await migrated_pool.fetchval("SELECT count(*) FROM leads WHERE email = $1", email)
    assert count == 2

    await migrated_pool.execute("DELETE FROM leads WHERE email = $1", email)


async def test_lead_events_shape_rejects_a_submitted_event_carrying_a_state(
    migrated_pool: asyncpg.Pool,
) -> None:
    """SUBMITTED must carry no from_state/to_state/assignee (docs/SCHEMA.md);
    from_state/to_state are enum columns, not FKs, so this needs no fixture
    row beyond the lead itself.
    """
    lead_id = await migrated_pool.fetchval(
        f"INSERT INTO leads ({_LEAD_COLUMNS}) VALUES "
        "(gen_random_uuid(), 'A', 'B', 'shape@example.com', 'k', 'f.pdf', "
        "'application/pdf', 1, repeat('a', 64)) RETURNING id"
    )

    with pytest.raises(asyncpg.CheckViolationError):
        await migrated_pool.execute(
            "INSERT INTO lead_events (lead_id, event_type, from_state) "
            "VALUES ($1, 'SUBMITTED', 'PENDING')",
            lead_id,
        )

    await migrated_pool.execute("DELETE FROM leads WHERE id = $1", lead_id)
