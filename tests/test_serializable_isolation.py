"""Public transaction isolation across independent spawned processes."""

from contextlib import contextmanager
import multiprocessing

import pytest

from coredb import Database, DatabaseLockError, QueryResult
from coredb.exceptions import IntegrityError
from coredb.storage import storage_engine
from coredb.storage.backup_manager import BackupManager


_TIMEOUT = 20


def _serve(path, commands, results):
    db = None
    try:
        db = Database(path, enable_backups=False, lock_timeout=0)
        results.put(("ok", None))
        while True:
            method, args = commands.get(timeout=_TIMEOUT)
            if method == "stop":
                break
            try:
                if method == "restore":
                    value = BackupManager().restore_from_backup(
                        args[0], path, lock_timeout=0
                    )
                else:
                    value = getattr(db, method)(*args)
                if isinstance(value, QueryResult):
                    value = value.fetchall()
                results.put(("ok", value))
            except DatabaseLockError:
                results.put(("timeout", None))
            except Exception as exc:
                results.put(("error", (type(exc).__name__, str(exc))))
    except Exception as exc:
        results.put(("error", (type(exc).__name__, str(exc))))
    finally:
        if db is not None:
            while db.transactions.is_in_transaction():
                db.rollback_transaction()
            db.close()


def _request(peer, method, *args):
    commands, results, _ = peer
    commands.put((method, args))
    return results.get(timeout=_TIMEOUT)


def _call(peer, method, *args):
    status, value = _request(peer, method, *args)
    assert status == "ok", (status, value)
    return value


def _join(process):
    process.join(timeout=_TIMEOUT)
    assert not process.is_alive(), "database worker did not finish"
    assert process.exitcode == 0


@contextmanager
def _peer(path):
    context = multiprocessing.get_context("spawn")
    commands = context.Queue()
    results = context.Queue()
    process = context.Process(target=_serve, args=(str(path), commands, results))
    process.start()
    try:
        assert results.get(timeout=_TIMEOUT) == ("ok", None)
        yield commands, results, process
        if process.is_alive():
            commands.put(("stop", ()))
            _join(process)
    finally:
        if process.is_alive():
            process.terminate()
        process.join(timeout=_TIMEOUT)
        if process.is_alive():
            process.kill()
            process.join(timeout=_TIMEOUT)
        process.close()
        for channel in (commands, results):
            channel.cancel_join_thread()
            channel.close()


@pytest.fixture
def seeded(tmp_path):
    path = tmp_path / "isolation.db"
    db = Database(str(path), enable_backups=False, lock_timeout=0)
    with db.transaction():
        db.execute("CREATE TABLE records (id int PRIMARY KEY, value int)")
        db.execute("INSERT INTO records VALUES (1, 0), (2, 10)")
    yield path, db
    while db.transactions.is_in_transaction():
        db.rollback_transaction()
    db.close()


def _contend(path, mode, identity, ready, start, results):
    db = None
    try:
        db = Database(path, enable_backups=False)
        ready.put(identity)
        assert start.wait(timeout=_TIMEOUT), "start event was not set"
        if mode == "counter":
            for _ in range(6):
                with db.transaction():
                    value = db.execute(
                        "SELECT value FROM records WHERE id = 1"
                    ).fetchall()[0][0]
                    db.execute(
                        "UPDATE records SET value = ? WHERE id = 1", (value + 1,)
                    )
            outcome = "incremented"
        elif mode == "write_skew":
            with db.transaction():
                available = db.execute("SELECT id FROM records WHERE value = 1")
                if len(available) > 1:
                    db.execute("UPDATE records SET value = 0 WHERE id = ?", (identity,))
                    outcome = "off_call"
                else:
                    outcome = "on_call"
        else:
            try:
                with db.transaction():
                    db.execute(
                        "INSERT INTO reservations VALUES (?, 'shared')", (identity,)
                    )
            except IntegrityError:
                outcome = "duplicate"
            else:
                outcome = "inserted"
        results.put(("ok", outcome))
    except Exception as exc:
        results.put(("error", (type(exc).__name__, str(exc))))
    finally:
        if db is not None:
            while db.transactions.is_in_transaction():
                db.rollback_transaction()
            db.close()


def _race(path, mode):
    context = multiprocessing.get_context("spawn")
    ready, results = context.Queue(), context.Queue()
    start = context.Event()
    processes = [
        context.Process(
            target=_contend,
            args=(str(path), mode, identity, ready, start, results),
        )
        for identity in (1, 2)
    ]
    try:
        for process in processes:
            process.start()
        assert {ready.get(timeout=_TIMEOUT) for _ in processes} == {1, 2}
        start.set()
        outcomes = [results.get(timeout=_TIMEOUT) for _ in processes]
        for process in processes:
            _join(process)
        assert all(status == "ok" for status, _ in outcomes), outcomes
        return sorted(value for _, value in outcomes)
    finally:
        start.set()
        for process in processes:
            if process.pid is None:
                continue
            if process.is_alive():
                process.terminate()
            process.join(timeout=_TIMEOUT)
            if process.is_alive():
                process.kill()
                process.join(timeout=_TIMEOUT)
            process.close()
        for channel in (ready, results):
            channel.cancel_join_thread()
            channel.close()


def test_concurrent_read_modify_write_has_no_lost_updates(seeded):
    path, db = seeded
    assert _race(path, "counter") == ["incremented", "incremented"]
    assert db.execute("SELECT value FROM records WHERE id = 1") == [(12,)]
    assert Database(str(path), enable_backups=False).execute(
        "SELECT value FROM records WHERE id = 1"
    ) == [(12,)]


@pytest.mark.parametrize(
    "finish_nested", ["commit_transaction", "rollback_transaction"]
)
def test_nested_completion_keeps_outer_exclusion(seeded, finish_nested):
    path, db = seeded
    operations = [
        ("execute", "SELECT * FROM records"),
        ("select", "records", ["id"]),
        ("begin_transaction",),
        ("execute", "BEGIN"),
        ("tables",),
        ("indexes", "records"),
        ("index_names",),
        ("primary_key", "records"),
        ("execute", "CREATE TABLE competing (id int)"),
        ("execute", "INSERT INTO records VALUES (3, 30)"),
        ("execute", "UPDATE records SET value = 99 WHERE id = 1"),
        ("execute", "DELETE FROM records WHERE id = 2"),
    ]
    with _peer(path) as peer:
        db.begin_transaction()
        db.execute("UPDATE records SET value = 1 WHERE id = 1")
        db.begin_transaction()
        db.execute("UPDATE records SET value = 2 WHERE id = 1")
        getattr(db, finish_nested)()
        for method, *args in operations:
            assert _request(peer, method, *args) == ("timeout", None), method
        db.commit_transaction()
        expected = 2 if finish_nested == "commit_transaction" else 1
        assert _call(peer, "execute", "SELECT value FROM records WHERE id = 1") == [
            (expected,)
        ]
        assert _call(peer, "tables") == ["records"]
        _call(peer, "begin_transaction")
        _call(peer, "rollback_transaction")


def test_active_reader_prevents_nonrepeatable_reads_and_phantoms(seeded):
    path, db = seeded
    with _peer(path) as peer:
        db.begin_transaction()
        before = db.execute(
            "SELECT * FROM records WHERE value >= 0 ORDER BY id"
        ).fetchall()
        for sql in (
            "UPDATE records SET value = 7 WHERE id = 1",
            "INSERT INTO records VALUES (3, 20)",
            "DELETE FROM records WHERE id = 2",
        ):
            assert _request(peer, "execute", sql) == ("timeout", None)
            assert (
                db.execute("SELECT * FROM records WHERE value >= 0 ORDER BY id")
                == before
            )
        db.commit_transaction()
        _call(peer, "begin_transaction")
        _call(peer, "execute", "UPDATE records SET value = 7 WHERE id = 1")
        _call(peer, "execute", "INSERT INTO records VALUES (3, 20)")
        _call(peer, "commit_transaction")
        assert db.execute("SELECT * FROM records ORDER BY id") == [
            (1, 7),
            (2, 10),
            (3, 20),
        ]


def test_predicate_read_prevents_write_skew(seeded):
    path, db = seeded
    db.execute("UPDATE records SET value = 1")
    assert _race(path, "write_skew") == ["off_call", "on_call"]
    assert len(db.execute("SELECT id FROM records WHERE value = 1")) == 1


def test_unique_constraint_race_has_one_winner(seeded):
    path, db = seeded
    db.execute("CREATE TABLE reservations (id int PRIMARY KEY, name str UNIQUE)")
    assert _race(path, "unique") == ["duplicate", "inserted"]
    assert db.execute("SELECT name FROM reservations") == [("shared",)]


def test_outer_rollback_releases_exclusion_and_discards_schema(seeded):
    path, db = seeded
    with _peer(path) as peer:
        db.begin_transaction()
        db.execute("DELETE FROM records")
        db.execute("CREATE TABLE discarded (id int)")
        assert _request(peer, "tables") == ("timeout", None)
        db.rollback_transaction()
        assert _call(peer, "tables") == ["records"]
        assert _call(peer, "execute", "SELECT * FROM records ORDER BY id") == [
            (1, 0),
            (2, 10),
        ]
        _call(peer, "execute", "INSERT INTO records VALUES (3, 30)")
        assert db.execute("SELECT value FROM records WHERE id = 3") == [(30,)]


def test_process_death_releases_exclusion_without_publishing(seeded):
    path, db = seeded
    with _peer(path) as peer:
        _call(peer, "begin_transaction")
        _call(peer, "execute", "UPDATE records SET value = 99 WHERE id = 1")
        with pytest.raises(DatabaseLockError):
            db.execute("SELECT * FROM records")
        process = peer[2]
        process.terminate()
        process.join(timeout=_TIMEOUT)
        assert not process.is_alive()
        assert db.execute("SELECT value FROM records WHERE id = 1") == [(0,)]
        db.execute("INSERT INTO records VALUES (3, 30)")
    assert Database(str(path), enable_backups=False).execute(
        "SELECT value FROM records WHERE id = 3"
    ) == [(30,)]


@pytest.mark.parametrize(
    "first_operation",
    ["tables", "indexes", "index_names", "primary_key", "execute", "select"],
)
def test_stale_handle_refreshes_schema_before_public_operation(seeded, first_operation):
    path, db = seeded
    query = "SELECT * FROM records WHERE id = 1"
    assert db.execute(query) == [(1, 0)]
    assert db.execute(query) == [(1, 0)]
    with _peer(path) as peer:
        _call(peer, "begin_transaction")
        for sql in (
            "DROP TABLE records",
            "CREATE TABLE records (id int, label str)",
            "INSERT INTO records VALUES (1, 'changed')",
            "CREATE INDEX label_idx ON records (label)",
            "CREATE TABLE added (id int)",
        ):
            _call(peer, "execute", sql)
        _call(peer, "commit_transaction")
        arguments = {
            "tables": (),
            "indexes": ("records",),
            "index_names": (),
            "primary_key": ("records",),
            "execute": (query,),
            "select": ("records", ["*"]),
        }
        expected = {
            "tables": ["records", "added"],
            "indexes": ["label"],
            "index_names": ["label_idx"],
            "primary_key": None,
            "execute": [(1, "changed")],
            "select": [(1, "changed")],
        }
        assert (
            getattr(db, first_operation)(*arguments[first_operation])
            == expected[first_operation]
        )
        assert db.execute(query) == [(1, "changed")]
        assert db.execute("SELECT id FROM records WHERE label = 'changed'") == [(1,)]
        db.execute("INSERT INTO records VALUES (2, 'local')")
        assert _call(peer, "execute", "SELECT * FROM records ORDER BY id") == [
            (1, "changed"),
            (2, "local"),
        ]


def test_prepublication_failure_retains_outer_exclusion(seeded, monkeypatch):
    path, db = seeded
    with _peer(path) as peer:
        db.begin_transaction()
        db.execute("UPDATE records SET value = 9 WHERE id = 1")

        def fail_replace(*args):
            raise OSError("publication failed")

        with monkeypatch.context() as failure:
            failure.setattr(storage_engine.os, "replace", fail_replace)
            with pytest.raises(OSError, match="publication failed"):
                db.commit_transaction()
        assert _request(peer, "execute", "SELECT * FROM records") == ("timeout", None)
        assert db.execute("SELECT value FROM records WHERE id = 1") == [(9,)]
        db.commit_transaction()
        assert _call(peer, "execute", "SELECT value FROM records WHERE id = 1") == [
            (9,)
        ]


def test_backup_restore_and_revision_reuse_refreshes_stale_handle(seeded):
    path, db = seeded
    backup = BackupManager().create_backup(str(path))
    db.execute("UPDATE records SET value = 10 WHERE id = 1")
    revision = db.storage.revision
    query = "SELECT value FROM records WHERE id = 1"
    assert db.execute(query) == [(10,)]
    assert db.execute(query) == [(10,)]
    with _peer(path) as peer:
        assert _call(peer, "restore", backup)
        _call(peer, "execute", "UPDATE records SET value = 20 WHERE id = 1")
        reopened = Database(str(path), enable_backups=False)
        assert reopened.storage.revision == revision
        assert reopened.execute(query) == [(20,)]
        reopened.close()
        assert db.execute(query) == [(20,)]
        db.execute("INSERT INTO records VALUES (3, 30)")
        assert _call(peer, "execute", "SELECT * FROM records ORDER BY id") == [
            (1, 20),
            (2, 10),
            (3, 30),
        ]
