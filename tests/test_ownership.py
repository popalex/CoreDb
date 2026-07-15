"""Thread and process ownership tests for Database instances."""

import multiprocessing
import os
import queue
import threading

import pytest

from coredb import Database, DatabaseOwnershipError


def _use_inherited_database(db: Database, results) -> None:
    """Attempt to use a Database inherited through fork."""
    try:
        db.tables()
    except DatabaseOwnershipError as exc:
        results.put(
            (
                "ownership_error",
                exc.owner_pid,
                exc.current_pid,
                exc.owner_thread_id,
                exc.current_thread_id,
            )
        )
    except BaseException as exc:  # pragma: no cover - diagnostic path
        results.put(("unexpected", type(exc).__name__, str(exc)))
    else:  # pragma: no cover - regression signal
        results.put(("allowed",))


def test_cross_thread_execute_is_rejected_without_mutation(tmp_path):
    db = Database(str(tmp_path / "thread_owner.db"), enable_backups=False)
    db.execute("CREATE TABLE items (id int primary key)")
    db.execute("INSERT INTO items VALUES (1)")
    errors = queue.Queue()

    def write_from_non_owner() -> None:
        try:
            db.execute("INSERT INTO items VALUES (2)")
        except BaseException as exc:
            errors.put(exc)

    worker = threading.Thread(target=write_from_non_owner)
    worker.start()
    worker.join(timeout=10)

    assert not worker.is_alive()
    error = errors.get_nowait()
    assert isinstance(error, DatabaseOwnershipError)
    assert error.owner_pid == error.current_pid == os.getpid()
    assert error.owner_thread_id != error.current_thread_id
    assert db.execute("SELECT * FROM items") == [(1,)]


def test_direct_transaction_state_access_is_owner_guarded(tmp_path):
    db = Database(str(tmp_path / "transaction_owner.db"), enable_backups=False)
    errors = queue.Queue()

    def inspect_from_non_owner() -> None:
        try:
            db.transactions.get_current_state()
        except BaseException as exc:
            errors.put(exc)

    worker = threading.Thread(target=inspect_from_non_owner)
    worker.start()
    worker.join(timeout=10)

    assert isinstance(errors.get_nowait(), DatabaseOwnershipError)


def test_direct_storage_access_is_owner_guarded(tmp_path):
    db = Database(str(tmp_path / "storage_owner.db"), enable_backups=False)
    errors = queue.Queue()

    def inspect_storage_from_non_owner() -> None:
        try:
            db.storage.get_state()
        except BaseException as exc:
            errors.put(exc)

    worker = threading.Thread(target=inspect_storage_from_non_owner)
    worker.start()
    worker.join(timeout=10)

    assert isinstance(errors.get_nowait(), DatabaseOwnershipError)


def test_separate_instance_created_in_worker_thread_is_allowed(tmp_path):
    db_path = tmp_path / "per_thread.db"
    owner = Database(str(db_path), enable_backups=False)
    owner.execute("CREATE TABLE items (id int)")
    owner.execute("INSERT INTO items VALUES (1)")
    results = queue.Queue()

    def read_with_owned_instance() -> None:
        worker_db = Database(str(db_path), enable_backups=False)
        results.put(worker_db.execute("SELECT * FROM items").fetchall())

    worker = threading.Thread(target=read_with_owned_instance)
    worker.start()
    worker.join(timeout=10)

    assert results.get_nowait() == [(1,)]


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods(),
    reason="Fork inheritance is not available on this platform",
)
def test_database_inherited_across_fork_is_rejected(tmp_path):
    db = Database(str(tmp_path / "fork_owner.db"), enable_backups=False)
    db.execute("CREATE TABLE items (id int)")
    context = multiprocessing.get_context("fork")
    results = context.Queue()
    process = context.Process(target=_use_inherited_database, args=(db, results))

    process.start()
    outcome = results.get(timeout=10)
    process.join(timeout=10)

    assert process.exitcode == 0
    assert outcome[0] == "ownership_error"
    assert outcome[1] == os.getpid()
    assert outcome[2] != outcome[1]
