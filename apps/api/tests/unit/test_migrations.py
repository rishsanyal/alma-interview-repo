"""Unit tests for the migration planner.

`plan()` is pure — no filesystem, no database — which is what makes the
checksum guard (the part that actually protects us) testable in microseconds
rather than needing a real Postgres for every case.
"""

from __future__ import annotations

import pytest

from alma_api.infra.migrations import ChecksumMismatchError, Migration, plan

pytestmark = pytest.mark.unit


def _migration(version: str, sql: str = "SELECT 1;") -> Migration:
    import hashlib

    return Migration(version=version, sql=sql, checksum=hashlib.sha256(sql.encode()).hexdigest())


def test_a_never_applied_migration_is_pending() -> None:
    m = _migration("0001_first")

    assert plan([m], applied={}) == [m]


def test_an_applied_unchanged_migration_is_not_rerun() -> None:
    m = _migration("0001_first")

    assert plan([m], applied={"0001_first": m.checksum}) == []


def test_pending_migrations_stay_in_file_order() -> None:
    first = _migration("0001_first")
    second = _migration("0002_second")

    assert plan([first, second], applied={}) == [first, second]


def test_only_the_unapplied_tail_is_returned() -> None:
    first = _migration("0001_first")
    second = _migration("0002_second")

    assert plan([first, second], applied={"0001_first": first.checksum}) == [second]


def test_editing_an_applied_migration_is_rejected() -> None:
    """The whole point of the checksum guard.

    Without it, an edited file works on the machine that edited it and
    silently diverges everywhere else — the characteristic failure of
    hand-rolled migration tooling.
    """
    original = _migration("0001_first", sql="SELECT 1;")

    with pytest.raises(ChecksumMismatchError, match="0001_first"):
        plan([original], applied={"0001_first": "a-different-checksum-entirely"})


def test_a_database_ahead_of_the_filesystem_is_not_an_error() -> None:
    """A migration recorded as applied but no longer on disk (e.g. after a
    rebase) is not this function's problem to catch — it only plans forward.
    """
    assert plan([], applied={"0001_first": "whatever"}) == []
