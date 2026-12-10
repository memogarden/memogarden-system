"""api#105 system half — api_keys.description (schema 20261129).

name stays the short identifier; description carries the human context.
Additive column (existing rows NULL); fresh seeds carry it at 20261129
(root schemas be191b7); existing DBs converge via the chain walk at the
next core open.
"""

import os
import sqlite3
import tempfile

from system.core import EXPECTED_SCHEMA_VERSION, init_db


def _fresh(monkeypatch):
    """Scratch data dir via monkeypatch — restoring the conftest pin matters:
    a raw os.environ.pop here used to leave every later test resolving DB
    paths at the repo root (stale ./soil.db broke the FTS suites)."""
    tmpdir = tempfile.mkdtemp()
    monkeypatch.setenv("MEMOGARDEN_DATA_DIR", tmpdir)
    init_db()
    return sqlite3.connect(os.path.join(tmpdir, "core.db")), tmpdir


def test_fresh_seed_carries_description(monkeypatch):
    conn, tmpdir = _fresh(monkeypatch)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(api_keys)")}
    version = conn.execute(
        "SELECT value FROM _schema_metadata WHERE key='version'"
    ).fetchone()[0]
    conn.close()
    assert "description" in cols
    assert version == EXPECTED_SCHEMA_VERSION == "20261211"


def test_migration_converges_existing_db(monkeypatch):
    conn, tmpdir = _fresh(monkeypatch)
    conn.execute("UPDATE _schema_metadata SET value='20261128'")
    # a real 20261128 database also predates the 20261208 refs.billy index
    # and the 20261210 providers.transport column
    conn.execute("DROP INDEX IF EXISTS idx_entity_refs_billy")
    conn.execute("ALTER TABLE api_keys DROP COLUMN description")
    conn.execute("ALTER TABLE providers DROP COLUMN transport")
    # and the 20261211 enrollments table (RFC-018) — postdates 20261128
    conn.execute("DROP TABLE IF EXISTS enrollments")
    conn.commit()
    conn.close()

    init_db()  # boot path: chain walk applies the migration
    conn = sqlite3.connect(os.path.join(tmpdir, "core.db"))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(api_keys)")}
    version = conn.execute(
        "SELECT value FROM _schema_metadata WHERE key='version'"
    ).fetchone()[0]
    conn.close()
    assert "description" in cols
    assert version == EXPECTED_SCHEMA_VERSION
