"""Entity query stable-order contract (agent-surface lane #2, slice 7).

query_with_filters orders by created_at DESC with uuid DESC as the
tiebreaker — a TOTAL order. created_at alone is not total: entities minted
in the same microsecond tie, and without a tiebreaker their relative order
is unspecified, so paged walks (LIMIT/OFFSET) could repeat or skip rows
across pages. These tests force a full created_at tie and pin the walk as
deterministic and gap-free.
"""

import pytest

from system.core import get_core


@pytest.fixture
def tied_entities(db_core):
    """N entities whose created_at is forced identical (direct UPDATE —
    the hash chain is write-side state and irrelevant to query ordering)."""
    N = 6
    created = [
        db_core.entity.create(entity_type="Entity", data={"seq": i})
        for i in range(N)
    ]
    db_core._conn.execute(
        "UPDATE entity SET created_at = '2026-12-29T00:00:00.000000Z' "
        "WHERE type = 'Entity'"
    )
    db_core._conn.commit()
    return created


def _walk(db_core, count):
    """Walk with the documented recipe: advance offset by the requested
    count until a page comes back empty."""
    seen, offset = [], 0
    while True:
        rows, total = db_core.entity.query_with_filters(
            entity_type="Entity", limit=count, offset=offset
        )
        seen.extend(r["uuid"] for r in rows)
        if not rows:
            break
        offset += count
        if offset > total:
            break
    return seen


class TestEntityQueryStableOrder:
    def test_tied_created_at_walk_is_total_order(self, db_core, tied_entities):
        """With created_at fully tied, uuid DESC alone orders the walk:
        gap-free, no duplicates, and every page size yields the identical
        sequence — identical across two walks (determinism, not luck)."""
        N = len(tied_entities)

        rows, total = db_core.entity.query_with_filters(entity_type="Entity")
        assert total == N
        # The page itself is ordered by the tiebreaker: uuid DESC
        page_uuids = [r["uuid"] for r in rows]
        assert page_uuids == sorted(page_uuids, reverse=True)

        reference = _walk(db_core, 1)
        assert len(reference) == N
        assert sorted(reference) == sorted(tied_entities)  # gap-free, no dupes

        # Every page size yields the identical sequence
        for count in range(1, N + 1):
            assert _walk(db_core, count) == reference

        # Identical across two walks
        assert _walk(db_core, 2) == reference

    def test_distinct_created_at_still_newest_first(self, db_core):
        """The primary sort key is unchanged: distinct created_at sorts
        newest first; the tiebreaker only decides exact ties."""
        a = db_core.entity.create(entity_type="Entity", data={"label": "a"})
        b = db_core.entity.create(entity_type="Entity", data={"label": "b"})
        rows, total = db_core.entity.query_with_filters(entity_type="Entity")
        assert total == 2
        assert [r["uuid"] for r in rows] == [b, a]
