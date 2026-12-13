"""Tests for EntityOperations.find_by_data — provider natural-key lookups (RFC-014 §3.2)."""

import pytest

from system.core import get_core


@pytest.fixture
def core():
    with get_core() as core:
        yield core


def _mk(core, etype, data):
    return core.entity.create(entity_type=etype, data=data)


class TestFindByData:
    def test_finds_entity_by_top_level_data_field(self, core):
        _mk(core, "Event", {"source_id": "abc", "account": "me@gmail.com"})
        other = _mk(core, "Event", {"source_id": "abc", "account": "other@gmail.com"})
        found = core.entity.find_by_data(
            "Event", {"source_id": "abc", "account": "me@gmail.com"}
        )
        assert found is not None
        assert found["uuid"] != other
        assert found["data"]["account"] == "me@gmail.com"

    def test_no_match_returns_none(self, core):
        _mk(core, "Event", {"source_id": "abc"})
        found = core.entity.find_by_data("Event", {"source_id": "zzz"})
        assert found is None

    def test_filters_combined_with_and(self, core):
        _mk(core, "Event", {"calendar_id": "c1", "source_id": "x"})
        _mk(core, "Event", {"calendar_id": "c2", "source_id": "x"})
        found = core.entity.find_by_data(
            "Event", {"calendar_id": "c1", "source_id": "x"}
        )
        assert found["data"]["calendar_id"] == "c1"

    def test_ambiguous_natural_key_raises(self, core):
        _mk(core, "Event", {"calendar_id": "c1", "source_id": "dup"})
        _mk(core, "Event", {"calendar_id": "c2", "source_id": "dup"})
        with pytest.raises(ValueError, match="ambiguous natural key"):
            core.entity.find_by_data("Event", {"source_id": "dup"})

    def test_entity_type_scoped(self, core):
        _mk(core, "Event", {"source_id": "dup"})
        _mk(core, "Scope", {"source_id": "dup"})
        found = core.entity.find_by_data("Event", {"source_id": "dup"})
        assert found["type"] == "Event"

    def test_superseded_excluded_by_default(self, core):
        old = _mk(core, "Event", {"source_id": "s1"})
        new = _mk(core, "Scope", {"source_id": "s1"})
        core.entity.supersede(old, new)
        found = core.entity.find_by_data("Event", {"source_id": "s1"})
        assert found is None

    def test_invalid_field_path_rejected(self, core):
        with pytest.raises(ValueError):
            core.entity.find_by_data("Event", {"bad); drop": "x"})

    def test_nested_path_via_dotted_field(self, core):
        _mk(core, "Event", {"provider": {"etag": "e9"}})
        found = core.entity.find_by_data("Event", {"provider.etag": "e9"})
        assert found is not None
        assert found["data"]["provider"]["etag"] == "e9"
class TestFindByRef:
    """Drain-protocol mapping lookups (client-platform spec §7.3): the
    type-agnostic external-ref lookup over data.refs.<key>."""

    def test_finds_entity_by_ref(self, core):
        _mk(core, "Entry", {"title": "hello", "refs": {"readly": "u-1"}})
        found = core.entity.find_by_ref("readly", "u-1")
        assert found is not None
        assert found["type"] == "Entry"
        assert found["data"]["refs"]["readly"] == "u-1"

    def test_type_agnostic(self, core):
        _mk(core, "Entry", {"refs": {"readly": "u-1"}})
        _mk(core, "Task", {"refs": {"readly": "u-2"}})
        found = core.entity.find_by_ref("readly", "u-2")
        assert found is not None
        assert found["type"] == "Task"

    def test_no_match_returns_none(self, core):
        _mk(core, "Entry", {"refs": {"readly": "u-1"}})
        assert core.entity.find_by_ref("readly", "zzz") is None

    def test_other_ref_key_does_not_collide(self, core):
        _mk(core, "Entry", {"refs": {"readly": "u-1"}})
        assert core.entity.find_by_ref("tada", "u-1") is None

    def test_ambiguous_ref_raises(self, core):
        _mk(core, "Entry", {"refs": {"readly": "dup"}})
        _mk(core, "Task", {"refs": {"readly": "dup"}})
        with pytest.raises(ValueError, match="ambiguous external ref"):
            core.entity.find_by_ref("readly", "dup")

    def test_superseded_excluded_by_default(self, core):
        old = _mk(core, "Entry", {"refs": {"readly": "s1"}})
        new = _mk(core, "Task", {"refs": {"readly": "s2"}})
        core.entity.supersede(old, new)
        assert core.entity.find_by_ref("readly", "s1") is None
        found = core.entity.find_by_ref("readly", "s1", include_superseded=True)
        assert found is not None

    def test_hyphenated_ref_key(self, core):
        _mk(core, "Entry", {"refs": {"todo-app": "u-1"}})
        found = core.entity.find_by_ref("todo-app", "u-1")
        assert found is not None
        assert found["data"]["refs"]["todo-app"] == "u-1"

    def test_invalid_ref_key_rejected(self, core):
        for bad in ("Readly", "9app", "a b", "", "x" * 65):
            with pytest.raises(ValueError, match="invalid ref key"):
                core.entity.find_by_ref(bad, "u-1")

    def test_invalid_ref_value_rejected(self, core):
        for bad in ("", None, 123):
            with pytest.raises(ValueError, match="ref_value"):
                core.entity.find_by_ref("readly", bad)
