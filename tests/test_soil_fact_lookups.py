"""Soil fact lookups for the drain fact lane (slice 5.1b, spec §7.3).

Covers the two type-agnostic lookups the API's ``POST /mg/drain`` fact
lane resolves through (ruling R1 + design decisions 4-5, 10):

- ``Soil.find_fact_by_ref`` — own-lane replay: the drained record's
  app-local uuid persists as ``metadata.refs.<app_id>`` (facts keep the
  idempotency key in metadata; entities use ``data.refs``).
- ``Soil.find_fact_by_source`` — cross-lane ADOPT: finds the importer
  lane's fact for the same snapshot entry (``metadata.source`` +
  ``data.source_id`` for Events / ``metadata.task_source_id`` for Notes,
  ``metadata.day`` narrowing).

Conventions mirror ``EntityOperations.find_by_ref``: superseded-excluded
by default, parsed-dict return, loud ValueError on ambiguity (never
mint-on-ambiguity) and on invalid input.
"""

from contextlib import contextmanager

import pytest

from system.soil import Fact, Soil, generate_soil_uuid

_NOW = "2026-12-14T12:00:00+00:00"


@contextmanager
def _soil(tmp_path):
    """A schema-initialized Soil for one test (context-manager enforced
    at runtime — init_schema rides the same context)."""
    with Soil(tmp_path / "soil.db") as soil:
        soil.init_schema()
        yield soil


def _make_fact(soil, _type, data, metadata=None, canonical_at=_NOW):
    fact = Fact(
        uuid=generate_soil_uuid(),
        _type=_type,
        realized_at=_NOW,
        canonical_at=canonical_at,
        data=data,
        metadata=metadata or {},
    )
    return soil.create_fact(fact)


# ============================================================================
# find_fact_by_ref — own-lane replay lookup
# ============================================================================


class TestFindFactByRef:
    def test_hit_by_ref_key(self, tmp_path):
        with _soil(tmp_path) as soil:
            uuid = _make_fact(
                soil,
                "Event",
                {"source_id": "abc-1", "title": "t"},
                {"source": "tada", "refs": {"tada": "abc-1"}},
            )
            found = soil.find_fact_by_ref("tada", "abc-1")
            assert found is not None
            assert found["uuid"] == uuid  # stored soil_-prefixed
            assert found["_type"] == "Event"
            assert found["data"]["source_id"] == "abc-1"
            assert found["metadata"]["refs"]["tada"] == "abc-1"

    def test_miss_returns_none(self, tmp_path):
        with _soil(tmp_path) as soil:
            _make_fact(
                soil, "Event", {"source_id": "x"},
                {"source": "tada", "refs": {"tada": "x"}},
            )
            assert soil.find_fact_by_ref("tada", "other") is None
            assert soil.find_fact_by_ref("otherapp", "x") is None

    def test_ref_is_type_agnostic(self, tmp_path):
        """The referencing record never knows the target's type — both
        Event and Note facts resolve through the same lookup."""
        with _soil(tmp_path) as soil:
            event = _make_fact(
                soil, "Event", {"source_id": "e1"},
                {"source": "tada", "refs": {"tada": "e1"}},
            )
            note = _make_fact(
                soil, "Note", {"description": "d"},
                {"source": "tada", "refs": {"tada": "e1::2026-12-14::note"}},
            )
            assert soil.find_fact_by_ref("tada", "e1")["uuid"] == event
            assert (
                soil.find_fact_by_ref("tada", "e1::2026-12-14::note")["uuid"]
                == note
            )

    def test_superseded_excluded_by_default(self, tmp_path):
        with _soil(tmp_path) as soil:
            old = _make_fact(
                soil, "Event", {"source_id": "x"},
                {"source": "tada", "refs": {"tada": "x"}},
            )
            new = _make_fact(
                soil, "Event", {"source_id": "x"},
                {"source": "tada", "refs": {"tada": "x"}},
            )
            soil.mark_superseded(old, new, _NOW)
            # default: only the live row participates
            assert soil.find_fact_by_ref("tada", "x")["uuid"] == new
            # include_superseded participates both rows — the lookup is
            # single-match by contract, so the pair is loud ambiguity
            # (same posture as EntityOperations.find_by_ref)
            with pytest.raises(ValueError, match="ambiguous"):
                soil.find_fact_by_ref("tada", "x", include_superseded=True)

    def test_ambiguous_raises(self, tmp_path):
        with _soil(tmp_path) as soil:
            _make_fact(
                soil, "Event", {"source_id": "x"},
                {"source": "tada", "refs": {"tada": "x"}},
            )
            _make_fact(
                soil, "Note", {"description": "d"},
                {"source": "tada", "refs": {"tada": "x"}},
            )
            with pytest.raises(ValueError, match="ambiguous"):
                soil.find_fact_by_ref("tada", "x")

    @pytest.mark.parametrize(
        "ref_key", ["", "UPPER", "9lead", "has.dot", "has space", "a" * 65]
    )
    def test_invalid_ref_key_raises(self, tmp_path, ref_key):
        with _soil(tmp_path) as soil:
            with pytest.raises(ValueError, match="invalid ref key"):
                soil.find_fact_by_ref(ref_key, "x")

    def test_empty_ref_value_raises(self, tmp_path):
        with _soil(tmp_path) as soil:
            with pytest.raises(ValueError, match="ref_value"):
                soil.find_fact_by_ref("tada", "")


# ============================================================================
# find_fact_by_source — cross-lane adopt lookup
# ============================================================================


def _importer_event(soil, source_id, day, status="completed"):
    """An importer-lane Event fact shaped exactly like translate.py:59-125."""
    return _make_fact(
        soil,
        "Event",
        {"source_id": source_id, "title": "t", "kind": "task"},
        {
            "source": "tada",
            "day": day,
            "status": status,
            "resolved_at": _NOW,
        },
    )


def _importer_note(soil, task_source_id, day):
    """An importer-lane Note fact shaped exactly like translate.py:127-139."""
    return _make_fact(
        soil,
        "Note",
        {"description": "note body"},
        {
            "source": "tada",
            "day": day,
            "task_source_id": task_source_id,
        },
    )


class TestFindFactBySource:
    def test_event_adopt_via_data_source_id(self, tmp_path):
        with _soil(tmp_path) as soil:
            uuid = _importer_event(soil, "abc-1", "2026-12-13")
            found = soil.find_fact_by_source(
                "tada", "abc-1", day="2026-12-13", item_type="Event"
            )
            assert found is not None
            assert found["uuid"] == uuid
            assert found["_type"] == "Event"

    def test_note_adopt_via_metadata_task_source_id(self, tmp_path):
        with _soil(tmp_path) as soil:
            uuid = _importer_note(soil, "abc-1", "2026-12-13")
            found = soil.find_fact_by_source(
                "tada", "abc-1", day="2026-12-13", item_type="Note"
            )
            assert found is not None
            assert found["uuid"] == uuid
            assert found["metadata"]["task_source_id"] == "abc-1"

    def test_type_narrows_to_its_own_column(self, tmp_path):
        """With a type, only that type's column matches: an Event whose
        data.source_id equals X does not satisfy a Note lookup for X."""
        with _soil(tmp_path) as soil:
            _importer_event(soil, "abc-1", "2026-12-13")
            assert (
                soil.find_fact_by_source(
                    "tada", "abc-1", day="2026-12-13", item_type="Note"
                )
                is None
            )
            assert (
                soil.find_fact_by_source(
                    "tada", "abc-1", day="2026-12-13", item_type="Event"
                )
                is not None
            )

    def test_no_type_matches_either_column(self, tmp_path):
        with _soil(tmp_path) as soil:
            event = _importer_event(soil, "abc-1", "2026-12-13")
            note = _importer_note(soil, "xyz-9", "2026-12-13")
            assert (
                soil.find_fact_by_source("tada", "abc-1")["uuid"] == event
            )
            assert soil.find_fact_by_source("tada", "xyz-9")["uuid"] == note

    def test_day_narrows_recurring_events(self, tmp_path):
        """Design decision 5: recurring tasks yield one Event per
        (source_id, day); the day narrow disambiguates."""
        with _soil(tmp_path) as soil:
            d13 = _importer_event(soil, "rec-1", "2026-12-13")
            d14 = _importer_event(soil, "rec-1", "2026-12-14")
            assert (
                soil.find_fact_by_source(
                    "tada", "rec-1", day="2026-12-14", item_type="Event"
                )["uuid"]
                == d14
            )
            assert (
                soil.find_fact_by_source(
                    "tada", "rec-1", day="2026-12-13", item_type="Event"
                )["uuid"]
                == d13
            )

    def test_no_day_on_recurring_is_ambiguous(self, tmp_path):
        with _soil(tmp_path) as soil:
            _importer_event(soil, "rec-1", "2026-12-13")
            _importer_event(soil, "rec-1", "2026-12-14")
            with pytest.raises(ValueError, match="ambiguous"):
                soil.find_fact_by_source("tada", "rec-1", item_type="Event")

    def test_miss_returns_none(self, tmp_path):
        with _soil(tmp_path) as soil:
            _importer_event(soil, "abc-1", "2026-12-13")
            assert (
                soil.find_fact_by_source(
                    "tada", "abc-1", day="2026-12-14", item_type="Event"
                )
                is None  # different day
            )
            assert (
                soil.find_fact_by_source("gmail", "abc-1") is None
            )  # different source
            assert (
                soil.find_fact_by_source("tada", "other") is None
            )

    def test_superseded_excluded_by_default(self, tmp_path):
        with _soil(tmp_path) as soil:
            old = _importer_event(soil, "abc-1", "2026-12-13")
            new = _importer_event(soil, "abc-1", "2026-12-13")
            soil.mark_superseded(old, new, _NOW)
            assert (
                soil.find_fact_by_source(
                    "tada", "abc-1", day="2026-12-13", item_type="Event"
                )["uuid"]
                == new
            )

    def test_invalid_source_raises(self, tmp_path):
        with _soil(tmp_path) as soil:
            with pytest.raises(ValueError, match="invalid source"):
                soil.find_fact_by_source("Tada", "x")

    def test_empty_source_id_raises(self, tmp_path):
        with _soil(tmp_path) as soil:
            with pytest.raises(ValueError, match="source_id"):
                soil.find_fact_by_source("tada", "")

    def test_empty_day_raises(self, tmp_path):
        with _soil(tmp_path) as soil:
            with pytest.raises(ValueError, match="day"):
                soil.find_fact_by_source("tada", "x", day="")

    def test_unknown_item_type_raises(self, tmp_path):
        with _soil(tmp_path) as soil:
            with pytest.raises(ValueError, match="invalid item_type"):
                soil.find_fact_by_source("tada", "x", item_type="Message")
