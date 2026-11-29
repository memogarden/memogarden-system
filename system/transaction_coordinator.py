"""Cross-database transaction coordinator (RFC-008 v1.2).

This module provides coordination for operations that span both Soil and Core
databases, ensuring best-effort atomicity and proper failure handling.

ARCHITECTURE:
- Uses EXCLUSIVE locks on both databases for cross-DB operations
- Commits Soil first (source of truth), then Core
- Detects inconsistency when Soil commits but Core fails
- Startup checks identify orphaned EntityDeltas and hash integrity violations

TRANSACTION SEMANTICS (RFC-008):
- Single-DB operations: Standard SQLite ACID
- Cross-DB operations: Best-effort atomicity with app-level coordination
- Split operations: Item commits independently, relation retries on failure

SYSTEM STATUS MODES:
- NORMAL: No issues detected
- INCONSISTENT: Orphaned deltas detected (Soil committed, Core did not)
- READ_ONLY: Database opened read-only for maintenance
- SAFE_MODE: Database corruption detected

USAGE:
    # Cross-database operation with automatic coordination
    coordinator = TransactionCoordinator()
    with coordinator.cross_database_transaction() as (soil, core):
        # Perform operations on both databases
        soil.create_item(item)
        core.entity.create("transactions", ...)
        # Commits Soil first, then Core on successful exit

    # Check system status on startup
    coordinator = TransactionCoordinator()
    status = coordinator.check_consistency()
    if status != SystemStatus.NORMAL:
        # Handle inconsistency
        pass
"""

from __future__ import annotations

import json
import sqlite3
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from .exceptions import ConsistencyError

if TYPE_CHECKING:
    from .core import Core
    from .soil.database import Soil


class SystemStatus(Enum):
    """System status modes (RFC-008)."""

    NORMAL = "normal"
    INCONSISTENT = "inconsistent"
    READ_ONLY = "read_only"
    SAFE_MODE = "safe_mode"


class TransactionCoordinator:
    """
    Coordinates transactions across Soil and Core databases (RFC-008).

    Provides best-effort atomicity for cross-database operations:
    - EXCLUSIVE locking on both databases
    - Commit ordering: Soil first, then Core
    - Inconsistency detection and recovery tools

    Attributes:
        soil_db_path: Path to Soil database file
        core_db_path: Path to Core database file
    """

    def __init__(self, soil_db_path: Path | str | None = None, core_db_path: Path | str | None = None):
        """Initialize transaction coordinator.

        Args:
            soil_db_path: Path to Soil database. If None, uses get_db_path('soil')
            core_db_path: Path to Core database. If None, uses get_db_path('core')
        """
        from system.host.environment import get_db_path

        self.soil_db_path = Path(soil_db_path) if soil_db_path else get_db_path('soil')
        self.core_db_path = Path(core_db_path) if core_db_path else get_db_path('core')

    def check_consistency(self) -> SystemStatus:
        """
        Check database consistency on startup (RFC-008 INV-TX-018 to INV-TX-020).

        Checks for:
        - Orphaned EntityDeltas (Soil committed, Core did not)
        - Hash integrity violations (stored hash != recomputation from row)

        Returns:
            SystemStatus indicating the health of the system

        Note:
            System starts regardless of state (always-available startup)
        """
        issues = []

        # Check for orphaned EntityDeltas
        orphans = self._find_orphaned_deltas()
        if orphans:
            issues.append(f"Found {len(orphans)} orphaned EntityDeltas")

        # Check entity hash integrity (per-row recomputation, RFC-008 v1.3)
        violations = self._find_hash_integrity_violations()
        if violations:
            issues.append(f"Found {len(violations)} hash integrity violations")

        if issues:
            # Log issues but still return the status
            # (RFC-008 INV-TX-020: System starts regardless of state)
            for issue in issues:
                print(f"[TransactionCoordinator] WARNING: {issue}")

            if violations:
                # Database corruption detected
                return SystemStatus.SAFE_MODE
            return SystemStatus.INCONSISTENT

        return SystemStatus.NORMAL

    def _find_orphaned_deltas(self) -> list[dict]:
        """
        Find EntityDelta items with no matching entity in Core.

        Orphaned EntityDeltas occur when:
        - Soil commits (Item created)
        - Core fails to commit (Entity not updated)
        - Process killed between commits

        The check is SET-BASED because it runs on the worker boot path:
        one Core query loads the live entity-uuid set, then each Soil
        delta is checked against it in memory. The historical per-delta
        sqlite3.connect() loop made boot time grow linearly with delta
        volume (2026-11-30: ~22.8k deltas ≈ 12-25s, past the gunicorn
        worker timeout under memory pressure — boot-loop outage rCA).

        Returns:
            List of orphaned delta dictionaries with uuid, realized_at, entity_id
        """
        from .soil.database import get_soil
        from utils import uid

        orphans = []

        with get_soil(self.soil_db_path) as soil:
            # Find all EntityDelta items
            # NOTE: Direct _get_connection() access needed for consistency checking
            # This is infrastructure code that operates at the connection level
            # TODO: Consider adding public Soil.get_items_by_type() method to avoid private access
            conn = soil._get_connection()

            # One pass over Core: the live entity uuid set (uuids stored
            # unprefixed; delta entity_id may carry a core_ prefix).
            with sqlite3.connect(str(self.core_db_path)) as core_conn:
                core_conn.row_factory = sqlite3.Row
                live_ids = {
                    row["uuid"] for row in core_conn.execute("SELECT uuid FROM entity")
                }

            cursor = conn.execute(
                """SELECT uuid, realized_at, data
                   FROM item
                   WHERE _type = 'EntityDelta'
                   AND superseded_by IS NULL"""
            )

            for row in cursor.fetchall():
                data = json.loads(row["data"])
                entity_id = data.get("entity_id")

                if entity_id:
                    # Check membership in the live entity set
                    if uid.strip_prefix(entity_id) not in live_ids:
                        orphans.append({
                            "uuid": row["uuid"],
                            "realized_at": row["realized_at"],
                            "entity_id": entity_id,
                        })

        return orphans

    def _find_hash_integrity_violations(self) -> list[dict]:
        """
        Find entities whose stored hash does not match recomputation.

        RFC-008 (v1.3, memogarden-system#6): the entity hash is a PER-ROW
        integrity seal over the entity's lifecycle fields, not a resolvable
        cross-row chain. previous_hash stores the previous version's hash
        value — the link that was chained into the current hash — which
        in-place edits (Core.entity.update_hash / update_data, the sanctioned
        edit path behind the Semantic API, triage relabels, scope stamping)
        overwrite by design. It is therefore not resolvable against other
        entity rows and never was a writer-established invariant: no writer
        path produces a cross-entity previous_hash link.

        What IS verifiable per row: hash == SHA256(lifecycle fields +
        previous_hash), recomputed from the stored row. Tampering with any
        hashed field — or with the hash itself — breaks the seal. Content
        remains auditable through Soil facts and EntityDeltas (the hash
        never covered entity.data; RFC-008 §"Hash chain safety").

        Returns:
            List of violation dictionaries with uuid, type, issue
        """
        from utils.hash_chain import compute_entity_hash

        violations = []

        with sqlite3.connect(str(self.core_db_path)) as conn:
            conn.row_factory = sqlite3.Row

            cursor = conn.execute(
                """SELECT uuid, type, hash, previous_hash,
                          group_id, derived_from,
                          superseded_by, superseded_at,
                          created_at, updated_at
                   FROM entity"""
            )

            for row in cursor.fetchall():
                expected = compute_entity_hash(
                    entity_type=row["type"],
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                    group_id=row["group_id"],
                    derived_from=row["derived_from"],
                    superseded_by=row["superseded_by"],
                    superseded_at=row["superseded_at"],
                    previous_hash=row["previous_hash"],
                )
                if expected != row["hash"]:
                    violations.append({
                        "uuid": row["uuid"],
                        "type": row["type"],
                        "issue": "stored hash does not match recomputation from row fields",
                    })

        return violations

    # ==========================================================================
    # CROSS-DATABASE TRANSACTION CONTEXT
    # ==========================================================================

    class CrossDatabaseTransaction:
        """
        Context manager for coordinated cross-database transactions.

        Ensures best-effort atomicity across Soil and Core:
        - EXCLUSIVE locks on both databases
        - Commit Soil first, then Core
        - Rollback both on exception
        - Detect inconsistency if Soil commits but Core fails
        """

        def __init__(self, coordinator: "TransactionCoordinator"):
            """Initialize cross-database transaction.

            Args:
                coordinator: Parent TransactionCoordinator instance
            """
            self._coordinator = coordinator
            self._soil: Soil | None = None
            self._core: Core | None = None
            self._soil_conn: sqlite3.Connection | None = None
            self._core_conn: sqlite3.Connection | None = None
            self._soil_committed = False

        def __enter__(self) -> tuple["Soil", "Core"]:
            """Begin cross-database transaction with EXCLUSIVE locks.

            Returns:
                Tuple of (soil, core) instances

            Raises:
                RuntimeError: If database initialization fails
            """
            from .core import get_core
            from .soil.database import get_soil

            # Create Soil instance
            self._soil = get_soil(self._coordinator.soil_db_path)
            self._soil.__enter__()

            # Create Core instance
            self._core = get_core()
            self._core.__enter__()

            # Get raw connections for transaction coordination
            # NOTE: Direct _get_connection()/_get_conn() access is intentional here
            # This is coordination-layer infrastructure that needs EXCLUSIVE lock control
            # There is no public API for "begin EXCLUSIVE transaction and get connection"
            # This is analogous to Core's internal operations that access private connections
            self._soil_conn = self._soil._get_connection()
            self._core_conn = self._core._get_conn()

            # Begin EXCLUSIVE transactions on both databases
            # (RFC-008 INV-TX-004: SERIALIZABLE via BEGIN EXCLUSIVE)
            self._soil_conn.execute("BEGIN EXCLUSIVE")
            self._core_conn.execute("BEGIN EXCLUSIVE")

            return self._soil, self._core

        def __exit__(self, exc_type, exc_val, exc_tb):
            """Commit or rollback coordinated transaction.

            Commit ordering: Soil first (source of truth), then Core (RFC-008 INV-TX-007).

            Args:
                exc_type: Exception type if exception occurred, else None
                exc_val: Exception value if exception occurred, else None
                exc_tb: Exception traceback if exception occurred, else None

            Returns:
                False to propagate exceptions
            """
            try:
                if exc_type is None:
                    # No exception - attempt coordinated commit
                    self._commit_coordinated()
                else:
                    # Exception occurred - rollback both
                    self._rollback_both()
            finally:
                # Always close connections
                self._soil.__exit__(None, None, None)
                self._core.__exit__(None, None, None)

            return False  # Propagate exceptions

        def _commit_coordinated(self):
            """
            Commit transaction with Soil-first ordering.

            Commit sequence (RFC-008 INV-TX-007):
            1. Commit Soil (source of truth for Items and EntityDeltas)
            2. Commit Core (entity registry)

            If Core fails after Soil commits → INCONSISTENT state
            """
            # Commit Soil first
            if self._soil_conn:
                try:
                    self._soil_conn.commit()
                    self._soil_committed = True
                except Exception as e:
                    # Soil commit failed - rollback both
                    self._rollback_both()
                    raise RuntimeError(f"Soil commit failed: {e}") from e

            # Commit Core second
            if self._core_conn:
                try:
                    self._core_conn.commit()
                except Exception as e:
                    # Core commit failed after Soil committed → INCONSISTENT
                    # (RFC-008 INV-TX-008)
                    print(f"[TransactionCoordinator] CRITICAL: Soil committed but Core failed: {e}")
                    print("[TransactionCoordinator] System is now INCONSISTENT")
                    # Attempt to rollback Core (no-op if already failed)
                    try:
                        self._core_conn.rollback()
                    except Exception:
                        pass
                    raise ConsistencyError(
                        "Soil committed but Core failed - system INCONSISTENT",
                        details={"soil_committed": True, "core_error": str(e)}
                    ) from e

        def _rollback_both(self):
            """
            Rollback both databases (best-effort).

            If one database already committed, rollback is no-op on that DB.
            (RFC-008 INV-TX-010: Best-effort rollback)
            """
            if self._soil_conn:
                try:
                    self._soil_conn.rollback()
                except Exception as e:
                    print(f"[TransactionCoordinator] Warning: Soil rollback failed: {e}")

            if self._core_conn:
                try:
                    self._core_conn.rollback()
                except Exception as e:
                    print(f"[TransactionCoordinator] Warning: Core rollback failed: {e}")

    def cross_database_transaction(self) -> "CrossDatabaseTransaction":
        """
        Create a cross-database transaction context manager.

        Usage:
            coordinator = TransactionCoordinator()
            with coordinator.cross_database_transaction() as (soil, core):
                # Perform operations on both databases
                soil.create_item(item)
                core.entity.create("transactions", ...)
                # Commits Soil first, then Core on successful exit

        Returns:
            CrossDatabaseTransaction context manager

        Raises:
            ConsistencyError: If Soil commits but Core fails
        """
        return self.CrossDatabaseTransaction(self)


# ============================================================================
# CONVENIENCE FUNCTIONS
# ============================================================================

def get_transaction_coordinator() -> TransactionCoordinator:
    """
    Get a transaction coordinator instance.

    Database paths are resolved via RFC-004 environment variables.

    Returns:
        TransactionCoordinator instance
    """
    return TransactionCoordinator()
