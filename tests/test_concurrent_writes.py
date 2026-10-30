"""Refresh and serialization tests for file-backed database instances."""

import multiprocessing

import pytest

from coredb import ConcurrentWriteError, Database, DatabaseLockError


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


def test_existing_instance_refreshes_before_reading_and_writing(tmp_path):
    db_path = _seed_database(tmp_path)
    first = Database(str(db_path), enable_backups=False)
    stale = Database(str(db_path), enable_backups=False)

    first.execute("INSERT INTO items VALUES (1)")

    assert stale.execute("SELECT * FROM items") == [(1,)]
    stale.execute("INSERT INTO items VALUES (2)")
    assert first.execute("SELECT * FROM items ORDER BY id") == [(1,), (2,)]
    assert Database(str(db_path), enable_backups=False).execute(
        "SELECT * FROM items ORDER BY id"
    ) == [(1,), (2,)]


def test_explicit_transaction_excludes_other_writers_until_rollback(tmp_path):
    db_path = _seed_database(tmp_path)
    first = Database(str(db_path), enable_backups=False, lock_timeout=0)
    stale = Database(str(db_path), enable_backups=False)

    stale.execute("BEGIN TRANSACTION")
    stale.execute("INSERT INTO items VALUES (2)")
    with pytest.raises(DatabaseLockError):
        first.execute("INSERT INTO items VALUES (1)")

    assert stale.transactions.is_in_transaction()
    assert stale.execute("SELECT * FROM items") == [(2,)]
    stale.execute("ROLLBACK")
    first.execute("INSERT INTO items VALUES (1)")
    assert Database(str(db_path), enable_backups=False).execute(
        "SELECT * FROM items"
    ) == [(1,)]


def test_schema_statement_refreshes_before_applying_its_change(tmp_path):
    db_path = tmp_path / "schema_conflict.db"
    first = Database(str(db_path), enable_backups=False)
    stale = Database(str(db_path), enable_backups=False)

    first.execute("CREATE TABLE first_table (id int)")
    stale.execute("CREATE TABLE stale_table (id int)")

    assert sorted(stale.tables()) == ["first_table", "stale_table"]
    assert sorted(Database(str(db_path), enable_backups=False).tables()) == [
        "first_table", "stale_table",
    ]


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
    outcomes = [results.get(timeout=10), results.get(timeout=10)]
    for process in processes:
        process.join(timeout=10)
        assert process.exitcode == 0

    assert outcomes == ["committed", "committed"]
    assert Database(str(db_path), enable_backups=False).execute(
        "SELECT * FROM items"
    ).fetchall() == [(1,), (2,)]
