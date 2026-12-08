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


def test_migration_converges_from_previous_version(tmp_path):
    """An existing previous-version database (no refs.billy index) gains
    it via the chain walk and seeds at EXPECTED."""
    from system.schemas import get_sql_schema

    previous = SCHEMA_VERSION_CHAIN[-2]
    assert SCHEMA_VERSION_CHAIN[-1] == EXPECTED_SCHEMA_VERSION

    db = sqlite3.connect(str(tmp_path / "old.db"))
    db.executescript(get_sql_schema("core"))
    # simulate the pre-20261208 state: stamp back, strip what the
    # migration adds (a partial unique INDEX, not a column)
    db.execute(
        "UPDATE _schema_metadata SET value = ? WHERE key = 'version'",
        (previous,),
    )
    db.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
    db.commit()
    assert _index_sql(db) is None

    _run_migrations(db)

    assert _schema_version(db) == EXPECTED_SCHEMA_VERSION
    assert _index_sql(db) is not None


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
    db.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
    db.commit()

    _run_migrations(db)

    row = db.execute(
        "SELECT hash, version, updated_at, data FROM entity WHERE uuid = 'core_keep'"
    ).fetchone()
    assert row[0] == "hash_core_keep"
    assert row[1] == 1
    assert json.loads(row[3]) == {"amount": -45.50}
