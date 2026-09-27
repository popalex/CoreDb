"""Read failures must not authorize restoring an older database generation."""

import errno
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from coredb import Database
from coredb.storage import recovery_manager, resource_limits
from coredb.storage.backup_manager import BackupManager
from coredb.storage.file_lock import FileLock
from coredb.storage.recovery_manager import RecoveryManager


_OPERATIONS = [
    "auto_recover", "detect_corruption", "corruption_report", "manual_recovery_info",
]


def _seed(tmp_path):
    path = tmp_path / "read-error.db"
    db = Database(str(path), enable_backups=False)
    with db.transaction():
        db.execute("CREATE TABLE records (id int PRIMARY KEY)")
        db.execute("INSERT INTO records VALUES (1)")
    BackupManager().create_backup(str(path))
    db.execute("INSERT INTO records VALUES (2)")
    db.close()
    return path


def _snapshot(path):
    return {str(file): file.read_bytes() for file in path.parent.iterdir()
            if file.is_file() and not file.name.endswith(".lock")}


def _error(kind):
    return PermissionError(errno.EACCES, "read denied") if kind == "permission" else (
        OSError(errno.EIO, "temporary read failure")
    )


def _fail_read(monkeypatch, target, error, *, stage="read", occurrence=1):
    open_file = open
    calls = 0

    def open_with_failure(filename, mode):
        nonlocal calls
        if str(filename) != str(target):
            return open_file(filename, mode)
        calls += 1
        if calls != occurrence:
            return open_file(filename, mode)
        if stage == "open":
            raise error
        file = open_file(filename, mode)
        wrapper = Mock(wraps=file)
        wrapper.__enter__ = Mock(return_value=wrapper)
        wrapper.__exit__ = Mock(side_effect=file.__exit__)
        wrapper.read.side_effect = error
        return wrapper

    monkeypatch.setattr(resource_limits, "open", open_with_failure, raising=False)


@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize("kind", ["permission", "io"])
@pytest.mark.parametrize("stage", ["open", "read"])
def test_live_read_error_preserves_latest_generation(tmp_path, monkeypatch, operation, kind, stage):
    path = _seed(tmp_path)
    original = _snapshot(path)
    error = _error(kind)
    manager = RecoveryManager()
    restore = Mock(wraps=manager.restore_from_backup)
    monkeypatch.setattr(manager, "restore_from_backup", restore)

    with monkeypatch.context() as failure:
        _fail_read(failure, path, error, stage=stage)
        with pytest.raises(OSError) as caught:
            getattr(manager, operation)(str(path))

    assert caught.value is error
    restore.assert_not_called()
    assert _snapshot(path) == original
    with FileLock(str(path), mode="exclusive", timeout=0):
        pass
    assert Database(str(path), enable_backups=False).execute(
        "SELECT * FROM records ORDER BY id"
    ) == [(1,), (2,)]


@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize("kind", ["permission", "io"])
def test_stat_error_is_not_a_missing_database(tmp_path, monkeypatch, operation, kind):
    path = _seed(tmp_path)
    original = _snapshot(path)
    error = _error(kind)
    failing_stat = Mock(side_effect=error)
    monkeypatch.setattr(
        recovery_manager, "os", SimpleNamespace(path=os.path, stat=failing_stat)
    )

    with pytest.raises(OSError) as caught:
        getattr(RecoveryManager(), operation)(str(path))

    assert caught.value is error
    failing_stat.assert_called_once_with(str(path))
    assert _snapshot(path) == original


@pytest.mark.parametrize("kind", ["permission", "io"])
@pytest.mark.parametrize("operation,occurrence", [
    ("auto_recover", 1), ("auto_recover", 2), ("find_latest_valid_backup", 1),
])
def test_unreadable_newest_backup_does_not_restore_an_older_one(
    tmp_path, monkeypatch, kind, operation, occurrence
):
    path = _seed(tmp_path)
    newest = BackupManager().create_backup(str(path))
    path.write_bytes(b"corrupt live file")
    original = _snapshot(path)
    error = _error(kind)

    with monkeypatch.context() as failure:
        _fail_read(failure, newest, error, occurrence=occurrence)
        with pytest.raises(OSError) as caught:
            getattr(RecoveryManager(), operation)(str(path))

    assert caught.value is error
    assert _snapshot(path) == original
    assert RecoveryManager().auto_recover(str(path), lock_timeout=0)
    assert Database(str(path), enable_backups=False).execute(
        "SELECT * FROM records ORDER BY id"
    ) == [(1,), (2,)]


@pytest.mark.parametrize("operation", ["corruption_report", "manual_recovery_info"])
def test_diagnostic_second_read_error_is_not_suppressed(tmp_path, monkeypatch, operation):
    path = _seed(tmp_path)
    original = _snapshot(path)
    error = _error("io")
    with monkeypatch.context() as failure:
        _fail_read(failure, path, error, occurrence=2)
        with pytest.raises(OSError) as caught:
            getattr(RecoveryManager(), operation)(str(path))
    assert caught.value is error
    assert _snapshot(path) == original


@pytest.mark.parametrize("kind", ["permission", "io"])
def test_database_open_read_error_does_not_attempt_recovery(tmp_path, monkeypatch, kind):
    path = _seed(tmp_path)
    original = _snapshot(path)
    error = _error(kind)
    recovery = Mock(side_effect=AssertionError("read failure must not start recovery"))
    monkeypatch.setattr(RecoveryManager, "auto_recover", recovery)
    with monkeypatch.context() as failure:
        _fail_read(failure, path, error)
        with pytest.raises(OSError) as caught:
            Database(str(path), auto_recover=True)
    assert caught.value is error
    recovery.assert_not_called()
    assert _snapshot(path) == original
