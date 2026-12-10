"""Transaction refs.billy external-ref identity (schema 20261208).

`refs.billy` is the Billy transactions.uid a belief snapshot drains
from; the partial UNIQUE index idx_entity_refs_billy makes one Core
Transaction per Billy transaction hold across processes — a raced
double-mint fails with IntegrityError instead of silently duplicating
the snapshot (the idx_event_verdict_identity precedent). EXPECTED-
relative so future bumps don't break these tests.
"""

import json
import sqlite3

from system.core import (
    EXPECTED_SCHEMA_VERSION,
    SCHEMA_VERSION_CHAIN,
    _run_migrations,
)

INDEX_NAME = "idx_entity_refs_billy"


def _schema_version(db: sqlite3.Connection) -> str:
    row = db.execute(
        "SELECT value FROM _schema_metadata WHERE key = 'version'"
    ).fetchone()
    assert row is not None, "_schema_metadata.version missing"
    return row[0]


def _index_sql(db: sqlite3.Connection) -> str | None:
    row = db.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = ?",
        (INDEX_NAME,),
    ).fetchone()
    return row[0] if row else None


def _insert_entity(
    db: sqlite3.Connection,
    uuid: str,
    entity_type: str,
    data: dict,
) -> None:
    db.execute(
        "INSERT INTO entity (uuid, type, hash, version, created_at, updated_at, data)"
        " VALUES (?, ?, ?, 1, '2026-12-08T00:00:00Z', '2026-12-08T00:00:00Z', ?)",
        (uuid, entity_type, f"hash_{uuid}", json.dumps(data)),
    )


def test_fresh_schema_seeds_at_expected_version_with_index(tmp_path):
    """A database built from canonical core.sql seeds at EXPECTED with
    the partial unique index present (fresh seeds skip the migration)."""
    from system.schemas import get_sql_schema

    db = sqlite3.connect(str(tmp_path / "fresh.db"))
    db.executescript(get_sql_schema("core"))

    assert _schema_version(db) == EXPECTED_SCHEMA_VERSION
    sql = _index_sql(db)
    assert sql is not None, f"{INDEX_NAME} missing from fresh seed"
    assert "UNIQUE" in sql.upper()
    assert "'$.refs.billy'" in sql


def test_double_mint_fails_with_integrity_error(tmp_path):
    """Two Transaction entities claiming the same Billy tx are rejected:
    the second INSERT hits the unique index."""
    from system.schemas import get_sql_schema

    db = sqlite3.connect(str(tmp_path / "double.db"))
    db.executescript(get_sql_schema("core"))

    billy_uid = "123e4567-e89b-42d3-a456-426614174000"
    _insert_entity(
        db, "core_first", "Transaction", {"refs": {"billy": billy_uid}}
    )
    db.commit()

    try:
        _insert_entity(
            db, "core_second", "Transaction", {"refs": {"billy": billy_uid}}
        )
        db.commit()
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("duplicate refs.billy was accepted — double-mint possible")

    # The first snapshot is untouched; the loser never landed.
    rows = db.execute(
        "SELECT uuid FROM entity WHERE json_extract(data, '$.refs.billy') = ?",
        (billy_uid,),
    ).fetchall()
    assert rows == [("core_first",)]


def test_distinct_billy_refs_coexist(tmp_path):
    """Different Billy refs index to different keys — both inserts land."""
    from system.schemas import get_sql_schema

    db = sqlite3.connect(str(tmp_path / "distinct.db"))
    db.executescript(get_sql_schema("core"))

    _insert_entity(
        db, "core_a", "Transaction",
        {"refs": {"billy": "123e4567-e89b-42d3-a456-426614174000"}},
    )
    _insert_entity(
        db, "core_b", "Transaction",
        {"refs": {"billy": "223e4567-e89b-42d3-a456-426614174001"}},
    )
    db.commit()

    rows = db.execute(
        "SELECT uuid FROM entity WHERE type = 'Transaction' ORDER BY uuid"
    ).fetchall()
    assert rows == [("core_a",), ("core_b",)]


def test_null_and_absent_refs_stay_outside(tmp_path):
    """The IS NOT NULL guard keeps ref-less entities out of the index:
    plain Transactions (no refs) and pre-20261208-shaped rows coexist."""
    from system.schemas import get_sql_schema

    db = sqlite3.connect(str(tmp_path / "nulls.db"))
    db.executescript(get_sql_schema("core"))

    _insert_entity(db, "core_plain_a", "Transaction", {"amount": -12.99})
    _insert_entity(db, "core_plain_b", "Transaction", {"amount": 5.00})
    _insert_entity(db, "core_empty_refs", "Transaction", {"refs": {}})
    _insert_entity(db, "core_label", "Label", {"name": "groceries"})
    db.commit()

    rows = db.execute("SELECT uuid FROM entity ORDER BY uuid").fetchall()
    assert rows == [
        ("core_empty_refs",),
        ("core_label",),
        ("core_plain_a",),
        ("core_plain_b",),
    ]


def _open_migrated_db(tmp_path, filename: str) -> sqlite3.Connection:
    """Create a DB migrated via the previous -> EXPECTED chain walk so
    tests exercise the newest migration directly. The fixture is
    EXPECTED-relative (checklist rule 6): stamp SCHEMA_VERSION_CHAIN[-2],
    strip only what a real `previous` database never carried (each
    additive object postdating it — the walk re-adds everything), walk."""
    from system.schemas import get_sql_schema

    previous = SCHEMA_VERSION_CHAIN[-2]
    db = sqlite3.connect(str(tmp_path / filename))
    db.executescript(get_sql_schema("core"))
    db.execute(
        "UPDATE _schema_metadata SET value = ? WHERE key = 'version'",
        (previous,),
    )
    if previous < "20261208":  # idx_entity_refs_billy born 20261208
        db.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
    if previous < "20261210":  # providers.transport born 20261210
        db.execute("ALTER TABLE providers DROP COLUMN transport")
    if previous < "20261211":  # enrollments born 20261211 (RFC-018)
        db.execute("DROP TABLE IF EXISTS enrollments")
    db.commit()

    _run_migrations(db)
    return db


def test_migration_converges_from_previous_version(tmp_path):
    """An existing previous-version database seeds at EXPECTED after the
    chain walk, carrying the live-Transaction-scoped index (created on
    the walk when `previous` predates the index's 20261208 birth)."""
    assert SCHEMA_VERSION_CHAIN[-1] == EXPECTED_SCHEMA_VERSION

    db = _open_migrated_db(tmp_path, "old.db")

    assert _schema_version(db) == EXPECTED_SCHEMA_VERSION
    sql = _index_sql(db)
    assert sql is not None
    assert "type = 'Transaction'" in sql
    assert "superseded_by IS NULL" in sql
    assert "'$.refs.billy'" in sql


def test_superseded_transaction_does_not_block_live_transaction(tmp_path):
    """A superseded Transaction with a given refs.billy leaves the partial
    unique index, so a live Transaction can claim the same refs.billy while
    a second live Transaction is still rejected."""
    db = _open_migrated_db(tmp_path, "superseded.db")

    billy_uid = "323e4567-e89b-42d3-a456-426614174002"
    _insert_entity(db, "core_tombstone", "Transaction", {"amount": 0.0})
    _insert_entity(
        db, "core_old", "Transaction", {"refs": {"billy": billy_uid}}
    )
    db.execute(
        "UPDATE entity SET superseded_by = 'core_tombstone',"
        " superseded_at = '2026-12-08T01:00:00Z' WHERE uuid = 'core_old'"
    )
    db.commit()

    # Live Transaction with the same refs.billy succeeds.
    _insert_entity(
        db, "core_live", "Transaction", {"refs": {"billy": billy_uid}}
    )
    db.commit()

    rows = db.execute(
        "SELECT uuid, superseded_by FROM entity"
        " WHERE json_extract(data, '$.refs.billy') = ? ORDER BY uuid",
        (billy_uid,),
    ).fetchall()
    assert rows == [("core_live", None), ("core_old", "core_tombstone")]

    # A second live Transaction claiming the same refs.billy is still rejected.
    try:
        _insert_entity(
            db, "core_dup", "Transaction", {"refs": {"billy": billy_uid}}
        )
        db.commit()
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("second live Transaction with same refs.billy was accepted")


def test_non_transaction_malformed_json_update_short_circuits(tmp_path):
    """Updating a non-Transaction entity (Event) with malformed JSON
    succeeds without triggering idx_entity_refs_billy's json_extract —
    regression test for the type = 'Transaction' short-circuit predicate."""
    db = _open_migrated_db(tmp_path, "short_circuit.db")

    _insert_entity(db, "core_event", "Event", {"title": "Dentist"})
    db.commit()

    db.execute(
        "UPDATE entity SET data = '{not valid json' WHERE uuid = 'core_event'"
    )
    db.commit()

    row = db.execute(
        "SELECT data FROM entity WHERE uuid = 'core_event'"
    ).fetchone()
    assert row == ("{not valid json",)


def test_migration_preserves_existing_rows(tmp_path):
    """The migration is purely additive: entity rows (and their hashes)
    pass through the chain walk unchanged."""
    from system.schemas import get_sql_schema

    previous = SCHEMA_VERSION_CHAIN[-2]

    db = sqlite3.connect(str(tmp_path / "keep.db"))
    db.executescript(get_sql_schema("core"))
    _insert_entity(db, "core_keep", "Transaction", {"amount": -45.50})
    db.commit()

    db.execute(
        "UPDATE _schema_metadata SET value = ? WHERE key = 'version'",
        (previous,),
    )
    if previous < "20261208":  # idx_entity_refs_billy born 20261208
        db.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
    if previous < "20261210":  # providers.transport born 20261210
        db.execute("ALTER TABLE providers DROP COLUMN transport")
    if previous < "20261211":  # enrollments born 20261211 (RFC-018)
        db.execute("DROP TABLE IF EXISTS enrollments")
    db.commit()

    _run_migrations(db)

    row = db.execute(
        "SELECT hash, version, updated_at, data FROM entity WHERE uuid = 'core_keep'"
    ).fetchone()
    assert row[0] == "hash_core_keep"
    assert row[1] == 1
    assert json.loads(row[3]) == {"amount": -45.50}
