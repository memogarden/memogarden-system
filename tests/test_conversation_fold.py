"""Tests for Conversation fold operation (Session 18).

Tests fold operation for Project Studio:
- Fold operation with summary
- ConversationLog collapse behavior
- Summary object creation
- Fragment ID handling
"""

import pytest

from system.core import get_core
from system.core.entity import EntityOperations
from utils import uid


# ============================================================================
# Test Fixtures
# ============================================================================

@pytest.fixture
def entity_ops(db_core):
    """Provide EntityOperations for creating test entities."""
    return db_core.entity


# ============================================================================
# Fold Operation Tests
# ============================================================================

class TestFoldOperation:
    """Test conversation fold operation."""

    def test_fold_creates_summary(self, db_core, entity_ops):
        """Fold operation creates summary object on ConversationLog."""
        # Create a ConversationLog entity
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={
                "parent_uuid": None,
                "items": ["soil_msg1", "soil_msg2"],
            }
        )

        # Fold the conversation (entity.create returns plain UUID, fold returns prefixed)
        result = db_core.conversation.fold(
            log_uuid=log_uuid,
            summary_content="Decision made to use approach A",
            author="operator",
        )

        # Verify result (fold returns prefixed UUID)
        assert result.log_uuid == uid.add_core_prefix(log_uuid)
        assert result.collapsed is True
        assert result.summary["content"] == "Decision made to use approach A"
        assert result.summary["author"] == "operator"
        assert "timestamp" in result.summary

    def test_fold_with_fragment_ids(self, db_core, entity_ops):
        """Fold operation includes fragment IDs when provided."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={
                "parent_uuid": None,
                "items": [],
            }
        )

        result = db_core.conversation.fold(
            log_uuid=log_uuid,
            summary_content="Summary with fragments ^abc and ^def",
            author="agent",
            fragment_ids=["^abc", "^def"],
        )

        assert result.summary["fragment_ids"] == ["^abc", "^def"]

    def test_fold_empty_summary_raises_error(self, db_core, entity_ops):
        """Fold operation with empty summary raises ValueError."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )

        with pytest.raises(ValueError, match="Summary content cannot be empty"):
            db_core.conversation.fold(
                log_uuid=log_uuid,
                summary_content="",
                author="operator",
            )

    def test_fold_whitespace_only_summary_raises_error(self, db_core, entity_ops):
        """Fold operation with whitespace-only summary raises ValueError."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )

        with pytest.raises(ValueError, match="Summary content cannot be empty"):
            db_core.conversation.fold(
                log_uuid=log_uuid,
                summary_content="   \n  ",
                author="operator",
            )

    def test_fold_nonexistent_log_raises_error(self, db_core):
        """Fold operation on non-existent log raises ResourceNotFound."""
        from system.exceptions import ResourceNotFound

        with pytest.raises(ResourceNotFound, match="ConversationLog not found"):
            db_core.conversation.fold(
                log_uuid="core_nonexistent",
                summary_content="Summary",
                author="operator",
            )


class TestConversationLogGet:
    """Test getting ConversationLog entities."""

    def test_get_conversation_log(self, db_core, entity_ops):
        """Get operation returns ConversationLog with proper data."""
        # Create with initial data
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={
                "parent_uuid": None,
                "items": ["soil_msg1"],
            }
        )

        # Get the log
        result = db_core.conversation.get(log_uuid=log_uuid)

        assert result["uuid"] == uid.add_core_prefix(log_uuid)
        assert result["_type"] == "ConversationLog"
        assert result["data"]["parent_uuid"] is None
        assert result["data"]["items"] == ["soil_msg1"]
        assert "created_at" in result
        assert "updated_at" in result

    def test_get_folded_conversation_log(self, db_core, entity_ops):
        """Get operation returns summary for folded logs."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )

        # Fold the conversation
        db_core.conversation.fold(
            log_uuid=log_uuid,
            summary_content="Folded summary",
            author="system",
        )

        # Get and verify summary is present
        result = db_core.conversation.get(log_uuid=log_uuid)

        assert result["data"]["collapsed"] is True
        assert result["data"]["summary"]["content"] == "Folded summary"
        assert result["data"]["summary"]["author"] == "system"

    def test_get_nonexistent_conversation_log_raises_error(self, db_core):
        """Get operation on non-existent log raises ResourceNotFound."""
        from system.exceptions import ResourceNotFound

        with pytest.raises(ResourceNotFound, match="ConversationLog not found"):
            db_core.conversation.get(log_uuid="core_nonexistent")


class TestFoldWithCorePrefix:
    """Test fold operation with core_ prefix handling."""

    def test_fold_with_core_prefix(self, db_core, entity_ops):
        """Fold operation works with core_ prefixed UUID."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )

        # Use core_ prefix (as API would provide)
        result = db_core.conversation.fold(
            log_uuid=uid.add_core_prefix(log_uuid),  # Add core_ prefix
            summary_content="Summary",
            author="operator",
        )

        assert result.collapsed is True

    def test_get_with_core_prefix(self, db_core, entity_ops):
        """Get operation works with core_ prefixed UUID."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )

        # Use core_ prefix
        result = db_core.conversation.get(log_uuid=uid.add_core_prefix(log_uuid))

        assert result["uuid"] == uid.add_core_prefix(log_uuid)


class TestFoldAuthorTypes:
    """Test different author types for fold operation."""

    def test_fold_by_operator(self, db_core, entity_ops):
        """Fold operation with operator author."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )

        result = db_core.conversation.fold(
            log_uuid=log_uuid,
            summary_content="Operator summary",
            author="operator",
        )

        assert result.summary["author"] == "operator"

    def test_fold_by_agent(self, db_core, entity_ops):
        """Fold operation with agent author."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )

        result = db_core.conversation.fold(
            log_uuid=log_uuid,
            summary_content="Agent summary",
            author="agent",
        )

        assert result.summary["author"] == "agent"

    def test_fold_by_system(self, db_core, entity_ops):
        """Fold operation with system author."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )

        result = db_core.conversation.fold(
            log_uuid=log_uuid,
            summary_content="System summary",
            author="system",
        )

        assert result.summary["author"] == "system"


class TestFoldHashChain:
    """W2 delta-integrity (spec B §2): fold must not bypass the hash chain."""

    def _row(self, db_core, log_uuid):
        return db_core.entity.get_by_id(log_uuid)

    def test_fold_refreshes_hash_chain(self, db_core, entity_ops):
        """Fold refreshes hash/previous_hash linkage and bumps version."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )

        before = self._row(db_core, log_uuid)

        db_core.conversation.fold(
            log_uuid=log_uuid,
            summary_content="Chain summary",
            author="operator",
        )

        after = self._row(db_core, log_uuid)

        # hash refreshed (a bare UPDATE used to leave it stale)
        assert after["hash"] != before["hash"]
        # previous_hash links to the pre-fold hash (chain stays intact)
        assert after["previous_hash"] == before["hash"]
        # version bumped
        assert after["version"] == before["version"] + 1

    def test_fold_sets_summary_and_collapsed(self, db_core, entity_ops):
        """Fold still writes summary + collapsed into entity.data."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": ["m1"]}
        )

        db_core.conversation.fold(
            log_uuid=log_uuid,
            summary_content="S",
            author="agent",
        )

        row = self._row(db_core, log_uuid)
        assert row["data"]["collapsed"] is True
        assert row["data"]["summary"]["content"] == "S"
        assert row["data"]["summary"]["author"] == "agent"

    def test_fold_result_shape_unchanged(self, db_core, entity_ops):
        """FoldResult contract (log_uuid/summary/collapsed) is unchanged."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )

        result = db_core.conversation.fold(
            log_uuid=log_uuid,
            summary_content="Result",
            author="operator",
        )

        assert result.log_uuid == uid.add_core_prefix(log_uuid)
        assert result.collapsed is True
        assert result.summary["content"] == "Result"
        assert set(result.summary.keys()) == {"timestamp", "author", "content"}

    def test_resource_not_found_leaves_row_untouched(self, db_core, entity_ops):
        """ResourceNotFound path writes nothing (no hash/version churn)."""
        from system.exceptions import ResourceNotFound

        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )
        before = self._row(db_core, log_uuid)

        with pytest.raises(ResourceNotFound):
            db_core.conversation.fold(
                log_uuid="core_nonexistent",
                summary_content="S",
                author="operator",
            )

        after = self._row(db_core, log_uuid)
        assert after["hash"] == before["hash"]
        assert after["version"] == before["version"]
        assert after["data"] == before["data"]

    def test_empty_summary_leaves_row_untouched(self, db_core, entity_ops):
        """Empty-summary ValueError path writes nothing."""
        log_uuid = entity_ops.create(
            entity_type="ConversationLog",
            data={"parent_uuid": None, "items": []}
        )
        before = self._row(db_core, log_uuid)

        with pytest.raises(ValueError, match="Summary content cannot be empty"):
            db_core.conversation.fold(
                log_uuid=log_uuid,
                summary_content="",
                author="operator",
            )

        after = self._row(db_core, log_uuid)
        assert after["hash"] == before["hash"]
        assert after["version"] == before["version"]
        assert after["data"] == before["data"]


class TestFoldPersistence:
    """Test that fold changes persist across Core instances."""

    def test_fold_persists_across_transactions(self):
        """Fold operation persists when Core context exits."""
        # Create and fold in first transaction
        with get_core() as core1:
            log_uuid = core1.entity.create(
                entity_type="ConversationLog",
                data={"parent_uuid": None, "items": []}
            )
            core1.conversation.fold(
                log_uuid=log_uuid,
                summary_content="Persistent summary",
                author="operator",
            )

        # Verify in second transaction
        with get_core() as core2:
            result = core2.conversation.get(log_uuid=log_uuid)
            assert result["data"]["collapsed"] is True
            assert result["data"]["summary"]["content"] == "Persistent summary"
