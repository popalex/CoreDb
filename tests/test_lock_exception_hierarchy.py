import pytest

from coredb import DatabaseLockError, DatabaseLockTimeoutError
from coredb.exceptions import (
    DatabaseLockError as DefinedDatabaseLockError,
    DatabaseLockTimeoutError as DefinedDatabaseLockTimeoutError,
)
from coredb.storage import FileLockError, FileLockTimeoutError
from coredb.storage.file_lock import FileLock


def test_public_and_legacy_lock_exceptions_share_one_identity() -> None:
    assert DatabaseLockError is DefinedDatabaseLockError
    assert DatabaseLockTimeoutError is DefinedDatabaseLockTimeoutError
    assert FileLockError is DatabaseLockError
    assert FileLockTimeoutError is DatabaseLockTimeoutError
    assert issubclass(DatabaseLockTimeoutError, DatabaseLockError)


def test_nonblocking_file_lock_is_caught_by_public_base(
    tmp_path,
) -> None:
    database_path = str(tmp_path / "nonblocking.db")
    held_lock = FileLock(database_path, timeout=1)
    held_lock.acquire()

    try:
        with pytest.raises(DatabaseLockError) as exc_info:
            FileLock(database_path, timeout=0).acquire()
    finally:
        held_lock.release()

    assert type(exc_info.value) is DatabaseLockError
    assert exc_info.value.filename == database_path
    assert "non-blocking" in str(exc_info.value)


def test_file_lock_timeout_is_caught_by_public_timeout(
    tmp_path,
) -> None:
    database_path = str(tmp_path / "timeout.db")
    held_lock = FileLock(database_path, timeout=1)
    held_lock.acquire()

    try:
        with pytest.raises(DatabaseLockTimeoutError) as exc_info:
            FileLock(
                database_path,
                timeout=0.01,
                retry_interval=0.001,
            ).acquire()
    finally:
        held_lock.release()

    assert exc_info.value.filename == database_path
    assert exc_info.value.timeout == 0.01
    assert "database lock" in str(exc_info.value)
