"""Artifact span tables (schema 20261130) — Project Studio §15.4.

Canonical cross-app state: the Artifact ENTITY schema stays untouched; these
tables are written by the thin bridge in memogarden-api after the Artifact
Handler validates chunk output. EXPECTED-relative so future bumps don't break
these tests.
"""

import sqlite3

from system.core import EXPECTED_SCHEMA_VERSION, _run_migrations

SPAN_TABLES = ("artifact_fragment", "artifact_span_set", "artifact_span_status")


def _schema_version(db: sqlite3.Connection) -> str:
    row = db.execute("SELECT value FROM _schema_metadata WHERE key = 'version'").fetchone()
    assert row is not None, "_schema_metadata.version missing"
    return row[0]


def _tables(db: sqlite3.Connection) -> set[str]:
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_fresh_schema_carries_span_tables(tmp_path):
    """A database built from canonical core.sql seeds at EXPECTED with the
    span tables present (fresh seeds skip the migration)."""
    from system.schemas import get_sql_schema

    db = sqlite3.connect(str(tmp_path / "fresh.db"))
    db.executescript(get_sql_schema("core"))

    assert _schema_version(db) == EXPECTED_SCHEMA_VERSION
    for table in SPAN_TABLES:
        assert table in _tables(db)


def test_migration_converges_from_20261129(tmp_path):
    """An existing 20261129 database gains the span tables via the chain."""
    from system.schemas import get_sql_schema

    db = sqlite3.connect(str(tmp_path / "old.db"))
    db.executescript(get_sql_schema("core"))
    # simulate the pre-20261130 state: stamp back, strip the new tables
    # (and the post-20261130 refs.billy index — a real 20261129 database
    # never carried it; the chain walk re-creates it)
    db.execute("UPDATE _schema_metadata SET value = '20261129' WHERE key = 'version'")
    for table in SPAN_TABLES:
        db.execute(f"DROP TABLE IF EXISTS {table}")
    db.execute("DROP INDEX IF EXISTS idx_entity_refs_billy")
    # the 20261210 transport column is likewise post-20261129 — a real
    # 20261129 database never carried it; the chain walk re-adds it
    db.execute("ALTER TABLE providers DROP COLUMN transport")
    # the 20261211 enrollments table is likewise post-20261129 — a real
    # 20261129 database never carried it; the chain walk re-creates it
    db.execute("DROP TABLE IF EXISTS enrollments")
    db.commit()

    _run_migrations(db)

    assert _schema_version(db) == EXPECTED_SCHEMA_VERSION
    for table in SPAN_TABLES:
        assert table in _tables(db)


def test_span_rows_round_trip(tmp_path):
    """Insert/select on the new tables with the §15.4 shapes (bridge contract)."""
    from system.schemas import get_sql_schema

    db = sqlite3.connect(str(tmp_path / "spans.db"))
    db.executescript(get_sql_schema("core"))

    db.execute(
        "INSERT INTO artifact_fragment (artifact_uuid, fragment_id, content, block_hash,"
        " block_type, start_char, end_char) VALUES (?,?,?,?,?,?,?)",
        ("core_a", "^abc", "A sentence.", "bh123", "paragraph", 0, 11),
    )
    db.execute(
        "INSERT INTO artifact_span_set (artifact_uuid, content_version, fragment_id,"
        " ord, abs_start, abs_end) VALUES (?,?,?,?,?,?)",
        ("core_a", "deadbeef", "^abc", 0, 42, 53),
    )
    db.execute(
        "INSERT INTO artifact_span_status (artifact_uuid, content_version, status, updated_at)"
        " VALUES (?,?,?,?)",
        ("core_a", "deadbeef", "ok", "2026-11-28T00:00:00Z"),
    )
    db.commit()

    row = db.execute(
        "SELECT f.content, m.abs_start, m.abs_end FROM artifact_fragment f"
        " JOIN artifact_span_set m ON m.artifact_uuid = f.artifact_uuid"
        "  AND m.fragment_id = f.fragment_id"
        " WHERE m.artifact_uuid = ? AND m.content_version = ? ORDER BY m.ord",
        ("core_a", "deadbeef"),
    ).fetchone()
    assert row == ("A sentence.", 42, 53)


def test_same_fragment_spans_at_multiple_positions(tmp_path):
    """§15.4 (20261201 correction): identical text is ONE content-addressed
    fragment row occurring at many ords — the membership PK must not collapse
    repeat occurrences (the 20261130 key silently dropped all but the first;
    found by the CSS20.pdf backfill: 393 `<!-- image -->` memberships lost)."""
    from system.schemas import get_sql_schema

    db = sqlite3.connect(str(tmp_path / "repeat.db"))
    db.executescript(get_sql_schema("core"))

    db.execute(
        "INSERT INTO artifact_fragment (artifact_uuid, fragment_id, content, block_hash,"
        " block_type, start_char, end_char) VALUES (?,?,?,?,?,?,?)",
        ("core_a", "^9ek", "<!-- image -->", "bh0", "html", 0, 14),
    )
    for ord_, start in ((0, 44), (1, 2158), (2, 2174)):
        db.execute(
            "INSERT INTO artifact_span_set (artifact_uuid, content_version, fragment_id,"
            " ord, abs_start, abs_end) VALUES (?,?,?,?,?,?)",
            ("core_a", "09adf348", "^9ek", ord_, start, start + 14),
        )
    db.commit()

    rows = db.execute(
        "SELECT ord, abs_start FROM artifact_span_set"
        " WHERE artifact_uuid = ? AND content_version = ? AND fragment_id = ?"
        " ORDER BY ord",
        ("core_a", "09adf348", "^9ek"),
    ).fetchall()
    assert rows == [(0, 44), (1, 2158), (2, 2174)]
