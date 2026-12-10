"""Migration 20261124 -> 20261128 — provider_runs tagging columns.

provider_runs gains triggered_by_key (the authenticating key's name) and
external_app_id (a verbatim app-supplied id from the X-External-App-Id
header). Additive columns; existing rows stay NULL — history is not
rewritten. Fresh seeds carry them directly at 20261128 (root schemas
e64d2ae).
"""

import sqlite3
import tempfile

from system.core import EXPECTED_SCHEMA_VERSION, init_db


def test_fresh_core_seed_carries_the_columns(monkeypatch):
    with tempfile.TemporaryDirectory() as tmpdir:
        # monkeypatch (not raw os.environ): restores the conftest-pinned
        # data dir after the test — popping the pin here used to redirect
        # every LATER test at the repo root, where a stale ./soil.db
        # (born 2026-10, pre-item_fts) silently broke the FTS suites.
        monkeypatch.setenv("MEMOGARDEN_DATA_DIR", tmpdir)
        # init_db resolves MEMOGARDEN_DATA_DIR via get_db_path
        init_db()
        conn = sqlite3.connect(f"{tmpdir}/core.db")
        cols = {row[1] for row in conn.execute("PRAGMA table_info(provider_runs)")}
        version = conn.execute(
            "SELECT value FROM _schema_metadata WHERE key='version'"
        ).fetchone()[0]
        conn.close()
    assert {"triggered_by_key", "external_app_id"} <= cols
    assert version == EXPECTED_SCHEMA_VERSION


def test_migration_converges_existing_db(monkeypatch):
    """An existing 20261124 database gains the columns at the next open
    (the deploy path: _run_migrations walks the chain at init)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("MEMOGARDEN_DATA_DIR", tmpdir)
        init_db()
        conn = sqlite3.connect(f"{tmpdir}/core.db")
        conn.execute("UPDATE _schema_metadata SET value='20261124'")
        # strip everything the chain walk re-adds: the 20261128 tagging
        # columns, the 20261129 description, the 20261208 refs.billy
        # index, the 20261210 providers.transport column, and the
        # 20261211 enrollments table — a real 20261124 DB never carried
        # any of them
        conn.execute("DROP INDEX IF EXISTS idx_entity_refs_billy")
        conn.execute("ALTER TABLE provider_runs DROP COLUMN triggered_by_key")
        conn.execute("ALTER TABLE provider_runs DROP COLUMN external_app_id")
        conn.execute("ALTER TABLE api_keys DROP COLUMN description")
        conn.execute("ALTER TABLE providers DROP COLUMN transport")
        conn.execute("DROP TABLE IF EXISTS enrollments")
        conn.commit()
        conn.close()

        init_db()  # the boot path: walks the chain, applies the migration
        conn = sqlite3.connect(f"{tmpdir}/core.db")
        cols = {row[1] for row in conn.execute("PRAGMA table_info(provider_runs)")}
        version = conn.execute(
            "SELECT value FROM _schema_metadata WHERE key='version'"
        ).fetchone()[0]
        conn.close()
    assert {"triggered_by_key", "external_app_id"} <= cols
    assert version == EXPECTED_SCHEMA_VERSION
