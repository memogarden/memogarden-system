"""Migration 20261208 -> 20261210 — providers.transport.

Remote push providers (MG Android / Terrarium Android provider nodes)
ingest by pushing events and file uploads to the API; they have no
server-side class to import and the scheduler must never run one.
`transport` ('local' | 'push') records which world a provider lives in.

Purely additive: existing rows default to 'local' (byte-identical
behavior for every pre-migration provider); fresh seeds carry the
column directly at 20261210 (root schemas this commit).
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


def test_fresh_seed_carries_transport(fresh_conn):
    cols = {r[1] for r in fresh_conn.execute("PRAGMA table_info(providers)")}
    version = fresh_conn.execute(
        "SELECT value FROM _schema_metadata WHERE key='version'"
    ).fetchone()[0]
    assert "transport" in cols
    assert version == EXPECTED_SCHEMA_VERSION == "20261211"


def test_registration_default_is_local(fresh_conn):
    """A push-era insert that omits transport is a local provider — the
    default preserves pre-20261210 registration behavior byte-identically."""
    fresh_conn.execute(
        "INSERT INTO providers (name, module, class, registered_at) "
        "VALUES ('legacy_prov', 'legacy_mod', 'Legacy', '2026-12-01T00:00:00Z')"
    )
    row = fresh_conn.execute(
        "SELECT transport FROM providers WHERE name = 'legacy_prov'"
    ).fetchone()
    assert row[0] == "local"


def test_migration_converges_from_previous_version(monkeypatch):
    """An existing EXPECTED-relative-previous database gains the column at
    the next open (the deploy path: the chain walk at init), with every
    pre-existing row reading 'local'."""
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
        # (EXPECTED-relative: once `previous` IS 20261210 the transport column
        # is pre-existing state, and the walk no longer re-adds it)
        if previous < "20261210":  # providers.transport born 20261210
            conn.execute("ALTER TABLE providers DROP COLUMN transport")
        # and seed a pre-migration provider row to prove the default applies
        conn.execute(
            "INSERT INTO providers (name, module, class, registered_at) "
            "VALUES ('old_prov', 'old_mod', 'Old', '2026-12-01T00:00:00Z')"
        )
        conn.commit()
        conn.close()

        init_db()  # the boot path: walks the chain, applies the migration
        conn = sqlite3.connect(f"{tmpdir}/core.db")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(providers)")}
        version = conn.execute(
            "SELECT value FROM _schema_metadata WHERE key='version'"
        ).fetchone()[0]
        transport = conn.execute(
            "SELECT transport FROM providers WHERE name = 'old_prov'"
        ).fetchone()[0]
        conn.close()
        assert "transport" in cols
        assert version == EXPECTED_SCHEMA_VERSION
        assert transport == "local"
