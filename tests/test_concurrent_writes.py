"""Optimistic-concurrency tests for file-backed database instances."""

import multiprocessing

import pytest

from coredb import ConcurrentWriteError, Database


def _concurrent_insert(db_path: str, row_id: int, ready, start, results) -> None:
    """Open one process-local snapshot and race a single write."""
    db = Database(db_path, enable_backups=False)
    ready.put(row_id)
    start.wait(timeout=10)
    try:
        db.execute(f"INSERT INTO items VALUES ({row_id})")
    except ConcurrentWriteError:
        results.put("conflict")
    else:
        results.put("committed")


def _seed_database(tmp_path):
    db_path = tmp_path / "concurrent.db"
    Database(str(db_path), enable_backups=False).execute(
        "CREATE TABLE items (id int primary key)"
    )
    return db_path


def test_stale_instance_cannot_overwrite_committed_rows(tmp_path):
    db_path = _seed_database(tmp_path)
    first = Database(str(db_path), enable_backups=False)
    stale = Database(str(db_path), enable_backups=False)

    first.execute("INSERT INTO items VALUES (1)")

    with pytest.raises(ConcurrentWriteError) as exc_info:
        stale.execute("INSERT INTO items VALUES (2)")

    assert exc_info.value.expected_revision + 1 == exc_info.value.actual_revision
    assert not stale.transactions.is_in_transaction()
    assert stale.execute("SELECT * FROM items") == []
    assert Database(str(db_path), enable_backups=False).execute(
        "SELECT * FROM items"
    ) == [(1,)]

    stale.storage.load()
    stale.execute("INSERT INTO items VALUES (2)")
    assert Database(str(db_path), enable_backups=False).execute(
        "SELECT * FROM items ORDER BY id"
    ) == [(1,), (2,)]


def test_conflicted_explicit_transaction_remains_rollbackable(tmp_path):
    db_path = _seed_database(tmp_path)
    first = Database(str(db_path), enable_backups=False)
    stale = Database(str(db_path), enable_backups=False)

    stale.execute("BEGIN TRANSACTION")
    stale.execute("INSERT INTO items VALUES (2)")
    first.execute("INSERT INTO items VALUES (1)")

    with pytest.raises(ConcurrentWriteError):
        stale.execute("COMMIT")

    assert stale.transactions.is_in_transaction()
    assert stale.execute("SELECT * FROM items") == [(2,)]
    stale.execute("ROLLBACK")
    assert Database(str(db_path), enable_backups=False).execute(
        "SELECT * FROM items"
    ) == [(1,)]


def test_conflicted_schema_statement_is_not_published_locally(tmp_path):
    db_path = tmp_path / "schema_conflict.db"
    first = Database(str(db_path), enable_backups=False)
    stale = Database(str(db_path), enable_backups=False)

    first.execute("CREATE TABLE first_table (id int)")
    with pytest.raises(ConcurrentWriteError):
        stale.execute("CREATE TABLE stale_table (id int)")

    assert stale.tables() == []
    assert Database(str(db_path), enable_backups=False).tables() == ["first_table"]


def test_two_processes_cannot_silently_lose_a_write(tmp_path):
    db_path = _seed_database(tmp_path)
    context = multiprocessing.get_context("spawn")
    ready = context.Queue()
    results = context.Queue()
    start = context.Event()
    processes = [
        context.Process(
            target=_concurrent_insert,
            args=(str(db_path), row_id, ready, start, results),
        )
        for row_id in (1, 2)
    ]

    for process in processes:
        process.start()
    assert {ready.get(timeout=10), ready.get(timeout=10)} == {1, 2}
    start.set()
    outcomes = {results.get(timeout=10), results.get(timeout=10)}
    for process in processes:
        process.join(timeout=10)
        assert process.exitcode == 0

    assert outcomes == {"committed", "conflict"}
    assert Database(str(db_path), enable_backups=False).execute(
        "SELECT * FROM items"
    ).row_count == 1
