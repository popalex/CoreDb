"""Regression coverage for canonical database and lock path identities."""

from pathlib import Path

import pytest

from coredb import DatabaseLockError
from coredb.database import Database
from coredb.storage.file_lock import FileLock, canonical_database_path
from coredb.storage.storage_engine import StorageEngine


def _symlink(alias: Path, target: Path) -> None:
    try:
        alias.symlink_to(target)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symbolic links are unavailable: {exc}")


def test_relative_and_absolute_paths_share_one_canonical_identity(
    tmp_path,
    monkeypatch,
) -> None:
    database_path = tmp_path / "data.db"
    database_path.touch()
    working_directory = tmp_path / "nested"
    working_directory.mkdir()
    monkeypatch.chdir(working_directory)
    relative_path = Path("..") / "data.db"

    relative_lock = FileLock(relative_path)
    absolute_lock = FileLock(database_path)

    assert canonical_database_path(relative_path) == str(database_path)
    assert relative_lock.filename == absolute_lock.filename == str(database_path)
    assert relative_lock.lock_filename == absolute_lock.lock_filename


def test_symlink_and_target_contend_on_the_same_lock_file(tmp_path) -> None:
    database_path = tmp_path / "data.db"
    database_path.touch()
    alias_path = tmp_path / "database-alias.db"
    _symlink(alias_path, database_path)
    target_lock = FileLock(database_path, timeout=1)
    alias_lock = FileLock(alias_path, timeout=0)

    assert target_lock.filename == alias_lock.filename == str(database_path)
    assert target_lock.lock_filename == alias_lock.lock_filename

    with target_lock:
        with pytest.raises(DatabaseLockError) as exc_info:
            alias_lock.acquire()

    assert exc_info.value.filename == str(database_path)


def test_storage_uses_the_same_identity_and_preserves_a_database_symlink(
    tmp_path,
) -> None:
    database_path = tmp_path / "data.db"
    database = Database(str(database_path), enable_backups=False)
    database.execute("CREATE TABLE items (id int)")
    alias_path = tmp_path / "database-alias.db"
    _symlink(alias_path, database_path)

    aliased_database = Database(alias_path, enable_backups=False)

    assert aliased_database.storage.filename == str(database_path)
    aliased_database.execute("INSERT INTO items VALUES (1)")
    assert alias_path.is_symlink()
    reopened = Database(str(database_path), enable_backups=False)
    assert reopened.execute("SELECT id FROM items").fetchall() == [(1,)]


def test_storage_load_through_alias_obeys_a_target_lock(tmp_path) -> None:
    database_path = tmp_path / "data.db"
    Database(str(database_path), enable_backups=False).execute(
        "CREATE TABLE items (id int)"
    )
    alias_path = tmp_path / "database-alias.db"
    _symlink(alias_path, database_path)
    storage = StorageEngine(alias_path, lock_timeout=0)

    with FileLock(database_path):
        with pytest.raises(DatabaseLockError):
            storage.load()
