"""Failure boundaries around publishing a database generation."""

import copy
import os
import stat
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import coredb
from coredb import Database
from coredb.storage import storage_engine
from coredb.storage.storage_engine import StorageEngine


def _seed(path):
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int PRIMARY KEY)")
    db.execute("INSERT INTO records VALUES (1)")
    return db


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory sync contract")
def test_directory_sync_failure_does_not_report_success(tmp_path, monkeypatch):
    path = tmp_path / "directory-sync.db"
    db = _seed(path)
    fsync = os.fsync

    def fail_directory_sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("directory sync failed")
        fsync(fd)

    monkeypatch.setattr(storage_engine.os, "fsync", fail_directory_sync)

    with pytest.raises(coredb.IndeterminateCommitError, match="Commit outcome") as caught:
        db.execute("INSERT INTO records VALUES (2)")

    assert isinstance(caught.value.__cause__, OSError)
    assert Database(str(path)).execute("SELECT * FROM records") == [(1,), (2,)]


@pytest.mark.parametrize("stage", ["fsync", "replace"])
@pytest.mark.parametrize("explicit", [False, True])
def test_prepublication_failure_preserves_retryable_state(
    tmp_path, monkeypatch, stage, explicit
):
    path = tmp_path / "retryable.db"
    db = _seed(path)
    original = path.read_bytes()
    revision = db.storage.revision
    if explicit:
        db.begin_transaction()
        db.execute("INSERT INTO records VALUES (2)")

    def fail(*args):
        raise OSError("before publication")

    with monkeypatch.context() as failure:
        failure.setattr(storage_engine.os, stage, fail)
        with pytest.raises(OSError, match="before publication"):
            if explicit:
                db.commit_transaction()
            else:
                db.execute("INSERT INTO records VALUES (2)")

    assert path.read_bytes() == original
    assert db.storage.revision == revision
    assert db.transactions.is_in_transaction() is explicit
    assert db.execute("SELECT * FROM records") == (
        [(1,), (2,)] if explicit else [(1,)]
    )
    assert list(tmp_path.glob("*.tmp")) == []
    if explicit:
        with pytest.raises(coredb.DatabaseLockError):
            Database(str(path), lock_timeout=0)
    else:
        assert Database(str(path)).execute("SELECT * FROM records") == [(1,)]

    if explicit:
        db.commit_transaction()
    else:
        db.execute("INSERT INTO records VALUES (2)")
    assert Database(str(path)).execute("SELECT * FROM records") == [(1,), (2,)]


@pytest.mark.parametrize("mode", ["autocommit", "explicit", "context", "nested", "ddl"])
@pytest.mark.parametrize("failure_type", [OSError, KeyboardInterrupt])
def test_postpublication_failure_requires_a_new_handle(
    tmp_path, monkeypatch, mode, failure_type
):
    path = tmp_path / "uncertain.db"
    db = _seed(path)
    revision = db.storage.revision
    error = failure_type("directory sync failed")
    sync = Mock(side_effect=error)
    monkeypatch.setattr(db.storage, "_fsync_directory", sync)

    with pytest.raises(coredb.IndeterminateCommitError) as caught:
        if mode == "ddl":
            db.create_table("extra", [("id", int, False, False, False)])
        elif mode == "explicit":
            db.begin_transaction()
            db.execute("INSERT INTO records VALUES (2)")
            db.commit_transaction()
        elif mode in {"context", "nested"}:
            with db.transaction():
                if mode == "nested":
                    with db.transaction():
                        db.execute("INSERT INTO records VALUES (2)")
                else:
                    db.execute("INSERT INTO records VALUES (2)")
        else:
            db.execute("INSERT INTO records VALUES (2)")

    sync.assert_called_once()
    assert caught.value.filename == str(path)
    assert caught.value.previous_revision == revision
    assert caught.value.attempted_revision == revision + 1
    assert caught.value.__cause__ is error
    assert not db.transactions.is_in_transaction()
    assert db.transactions.transaction_depth() == 0
    db.close()
    persisted = path.read_bytes()

    for operation in (
        lambda: db.execute("SELECT * FROM records"),
        lambda: db.execute("INSERT INTO records VALUES (3)"),
        db.begin_transaction,
        db.commit_transaction,
        db.tables,
        db.storage.load,
        db.storage.save,
        db.storage.get_state,
        lambda: db.storage.set_state({}),
        lambda: db.storage.save_state({}),
    ):
        with pytest.raises(coredb.IndeterminateCommitError):
            operation()
        assert path.read_bytes() == persisted

    reopened = Database(str(path), lock_timeout=0, enable_backups=False)
    assert reopened.storage.revision == revision + 1
    if mode == "ddl":
        assert "extra" in reopened.tables()
    else:
        assert reopened.execute("SELECT * FROM records") == [(1,), (2,)]
    assert list(tmp_path.glob("*.tmp")) == []


@pytest.mark.parametrize("method", ["save", "save_state"])
def test_direct_storage_also_rejects_reuse_after_publication_failure(
    tmp_path, monkeypatch, method
):
    path = tmp_path / "direct.db"
    db = _seed(path)
    candidate = copy.deepcopy(db.storage.get_state())
    candidate["tables"]["records"]["rows"].append({"id": 2})
    monkeypatch.setattr(
        db.storage, "_fsync_directory", Mock(side_effect=OSError("sync failed"))
    )

    with pytest.raises(coredb.IndeterminateCommitError):
        if method == "save":
            db.storage.set_state(candidate)
            db.storage.save()
        else:
            db.storage.save_state(candidate)

    with pytest.raises(coredb.IndeterminateCommitError):
        db.storage.load()
    assert Database(str(path)).execute("SELECT * FROM records") == [(1,), (2,)]


@pytest.mark.parametrize("stage", ["open", "fsync", "close", None])
def test_posix_directory_sync_propagates_failures_and_closes_descriptor(
    monkeypatch, stage
):
    operations = SimpleNamespace(
        name="posix", O_RDONLY=0, O_DIRECTORY=1,
        open=Mock(return_value=123), fsync=Mock(), close=Mock(),
    )
    monkeypatch.setattr(storage_engine, "os", operations)
    if stage:
        getattr(operations, stage).side_effect = OSError(stage)
        with pytest.raises(OSError, match=stage):
            StorageEngine._fsync_directory("directory")
    else:
        StorageEngine._fsync_directory("directory")

    operations.open.assert_called_once_with("directory", 1)
    if stage == "open":
        operations.close.assert_not_called()
    else:
        operations.fsync.assert_called_once_with(123)
        operations.close.assert_called_once_with(123)


def test_windows_does_not_attempt_posix_directory_sync(monkeypatch):
    monkeypatch.setattr(storage_engine, "os", SimpleNamespace(name="nt"))
    StorageEngine._fsync_directory("directory")
