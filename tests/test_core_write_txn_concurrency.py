"""Core.write_txn: BEGIN IMMEDIATE write transactions and concurrency tests.

Mirrors tests/test_write_txn_concurrency.py (Soil.write_txn) for Core.
"""

import threading

import pytest

from system.core import get_core, init_db as init_core_db


class TestCoreWriteTxnBasics:
    def test_write_txn_commits(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MEMOGARDEN_CORE_DB", str(tmp_path / "core.db"))
        init_core_db()

        with get_core() as core:
            with core.write_txn():
                uid = core.entity.create("Scope", data={"label": "Test"})
            row = core._get_conn().execute(
                "SELECT uuid FROM entity WHERE uuid = ?", (uid,)
            ).fetchone()
        assert row is not None

        with get_core() as core:
            count = core._get_conn().execute(
                "SELECT COUNT(*) FROM entity WHERE uuid = ?", (uid,)
            ).fetchone()[0]
        assert count == 1

    def test_write_txn_rolls_back_on_error(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MEMOGARDEN_CORE_DB", str(tmp_path / "core.db"))
        init_core_db()

        created_uid = None
        with get_core() as core:
            with pytest.raises(RuntimeError):
                with core.write_txn():
                    created_uid = core.entity.create("Scope", data={"label": "Temp"})
                    raise RuntimeError("boom")
            count = core._get_conn().execute(
                "SELECT COUNT(*) FROM entity WHERE uuid = ?", (created_uid,)
            ).fetchone()[0]
        assert count == 0

    def test_write_txn_requires_context_manager(self, tmp_path, monkeypatch):
        monkeypatch.setenv("MEMOGARDEN_CORE_DB", str(tmp_path / "core.db"))
        init_core_db()

        core = get_core()
        try:
            with pytest.raises(RuntimeError, match="context manager"):
                with core.write_txn():
                    pass
        finally:
            core._conn.close()

    def test_write_txn_reentrant_savepoint(self, tmp_path, monkeypatch):
        """Nested write_txn() uses SAVEPOINTs: inner rollback preserves outer
        writes, inner commit releases cleanly, outer commits all."""
        monkeypatch.setenv("MEMOGARDEN_CORE_DB", str(tmp_path / "core.db"))
        init_core_db()

        with get_core() as core:
            with core.write_txn():
                outer_uid = core.entity.create("Scope", data={"label": "Outer"})
                # Inner rollback must not abort outer transaction
                with pytest.raises(ValueError):
                    with core.write_txn():
                        rolled_uid = core.entity.create("Scope", data={"label": "InnerFail"})
                        raise ValueError("inner fail")
                # Inner commit succeeds cleanly
                with core.write_txn():
                    inner_ok_uid = core.entity.create("Scope", data={"label": "InnerOK"})

        with get_core() as core:
            conn = core._get_conn()
            assert conn.execute(
                "SELECT COUNT(*) FROM entity WHERE uuid = ?", (outer_uid,)
            ).fetchone()[0] == 1
            assert conn.execute(
                "SELECT COUNT(*) FROM entity WHERE uuid = ?", (rolled_uid,)
            ).fetchone()[0] == 0
            assert conn.execute(
                "SELECT COUNT(*) FROM entity WHERE uuid = ?", (inner_ok_uid,)
            ).fetchone()[0] == 1


class TestCoreWriteTxnBurst:
    def test_eight_writers_zero_busy(self, tmp_path, monkeypatch):
        """8 concurrent writer threads performing read-then-write against one
        core.db via write_txn() must honor busy_timeout with zero SQLITE_BUSY."""
        monkeypatch.setenv("MEMOGARDEN_CORE_DB", str(tmp_path / "core.db"))
        init_core_db()

        workers, per_worker = 8, 25
        errors: list[str] = []

        def worker(n: int) -> None:
            try:
                for i in range(per_worker):
                    with get_core() as core:
                        with core.write_txn():
                            # Read-then-write inside BEGIN IMMEDIATE
                            core._get_conn().execute(
                                "SELECT COUNT(*) FROM entity"
                            ).fetchone()
                            core.entity.create(
                                "Note",
                                data={"title": f"w{n}-{i}"},
                            )
            except Exception as e:  # noqa: BLE001 — assertion IS zero errors
                errors.append(repr(e))

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        with get_core() as core:
            count = core._get_conn().execute(
                "SELECT COUNT(*) FROM entity WHERE type = 'Note'"
            ).fetchone()[0]

        assert errors == []
        assert count == workers * per_worker
