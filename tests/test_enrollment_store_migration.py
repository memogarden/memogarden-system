"""Migration 20261210 -> 20261211 — enrollments (RFC-018).

The durable pending-enrollment store: a linking app's unauthenticated
registration request lands as an inert pending row (TTL-bounded review
queue) that only an operator decision disposes of — approval mints the
provider row and API key separately, so the table never holds usable
authority. Same discipline as provider_runs: infrastructure table
outside the entity/delta machinery. Purely additive (CREATE TABLE IF
NOT EXISTS): fresh seeds carry the table directly at 20261211 (root
schemas this commit); existing DBs gain it on the next chain walk.
"""

import os
import sqlite3
import tempfile

import pytest

from system.core import EXPECTED_SCHEMA_VERSION, SCHEMA_VERSION_CHAIN, init_db


@pytest.fixture()
def fresh_conn(monkeypatch):
    tmpdir = tempfile.mkdtemp()
    monkeypatch.setenv("MEMOGARDEN_DATA_DIR", tmpdir)
    init_db()
    conn = sqlite3.connect(os.path.join(tmpdir, "core.db"))
    yield conn
    conn.close()


def test_fresh_seed_carries_enrollments(fresh_conn):
    tables = {
        r[0]
        for r in fresh_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    version = fresh_conn.execute(
        "SELECT value FROM _schema_metadata WHERE key='version'"
    ).fetchone()[0]
    assert "enrollments" in tables
    assert version == EXPECTED_SCHEMA_VERSION == "20261211"


def test_minimal_pending_row_satisfies_constraints(fresh_conn):
    """The intake path writes the bare minimum: id, provider_name, status
    ('pending' — the column has no default), the requested JSON, the
    pending TTL and the timestamps. Everything else is nullable and stays
    NULL until an operator decision."""
    fresh_conn.execute(
        "INSERT INTO enrollments (id, provider_name, status, requested,"
        " expires_at, created_at, updated_at)"
        " VALUES ('enr_1', 'mg_android', 'pending', '{}',"
        " '2026-12-11T00:00:00Z', '2026-12-10T00:00:00Z',"
        " '2026-12-10T00:00:00Z')"
    )
    row = fresh_conn.execute(
        "SELECT provider_name, status, requested, display_name,"
        " approved, decided_by, claim_token_hash, api_key_id"
        " FROM enrollments WHERE id = 'enr_1'"
    ).fetchone()
    assert row[:3] == ("mg_android", "pending", "{}")
    assert all(value is None for value in row[3:])


def test_migration_converges_from_previous_version(monkeypatch):
    """An existing EXPECTED-relative-previous database gains the table at
    the next open (the deploy path: the chain walk at init), with rows in
    unrelated tables passing through untouched."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("MEMOGARDEN_DATA_DIR", tmpdir)
        init_db()
        conn = sqlite3.connect(f"{tmpdir}/core.db")
        previous = SCHEMA_VERSION_CHAIN[-2]
        conn.execute(
            "UPDATE _schema_metadata SET value = ? WHERE key = 'version'",
            (previous,),
        )
        # strip what the walk re-adds — a real previous-version DB predates it
        conn.execute("DROP TABLE IF EXISTS enrollments")
        # a row in an unrelated table predates the migration too: the walk
        # must not disturb it (the migration only CREATEs the new table)
        conn.execute(
            "INSERT INTO providers (name, module, class, registered_at) "
            "VALUES ('old_prov', 'old_mod', 'Old', '2026-12-01T00:00:00Z')"
        )
        conn.commit()
        conn.close()

        init_db()  # the boot path: walks the chain, applies the migration
        conn = sqlite3.connect(f"{tmpdir}/core.db")
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        version = conn.execute(
            "SELECT value FROM _schema_metadata WHERE key='version'"
        ).fetchone()[0]
        prov = conn.execute(
            "SELECT name FROM providers WHERE name = 'old_prov'"
        ).fetchone()
        conn.close()
        assert "enrollments" in tables
        assert version == EXPECTED_SCHEMA_VERSION
        assert prov == ("old_prov",)
