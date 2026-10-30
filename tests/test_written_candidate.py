"""Reject damaged temporary files before replacing a committed generation."""

import os
import stat
from unittest.mock import Mock

import pytest

from coredb import Database, DatabaseLockError
from coredb.exceptions import CorruptionError, DatabaseResourceLimitError
from coredb.storage import storage_engine


@pytest.mark.parametrize("checksums", [False, True])
@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("damage", ["truncate", "alter", "append", "old_generation"])
def test_damaged_candidate_preserves_live_file_and_retry(
    tmp_path, monkeypatch, checksums, explicit, damage
):
    path = tmp_path / "candidate.db"
    db = Database(str(path), enable_backups=False, enable_checksums=checksums)
    with db.transaction():
        db.execute("CREATE TABLE records (id int PRIMARY KEY)")
        db.execute("INSERT INTO records VALUES (1)")
    original = path.read_bytes()
    revision = db.storage.revision
    if explicit:
        db.begin_transaction()
        db.execute("INSERT INTO records VALUES (2)")
    fsync = os.fsync

    def damage_after_sync(fd):
        fsync(fd)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return
        if damage == "truncate":
            os.ftruncate(fd, 1)
        elif damage == "alter":
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, b"!")
        elif damage == "append":
            os.write(fd, b"extra")
        else:
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, original)
            os.ftruncate(fd, len(original))

    replace = Mock(wraps=os.replace)
    with monkeypatch.context() as failure:
        failure.setattr(storage_engine.os, "fsync", damage_after_sync)
        failure.setattr(storage_engine.os, "replace", replace)
        with pytest.raises(CorruptionError, match="candidate"):
            if explicit:
                db.commit_transaction()
            else:
                db.execute("INSERT INTO records VALUES (2)")

    replace.assert_not_called()
    assert path.read_bytes() == original
    assert db.storage.revision == revision
    assert db.transactions.is_in_transaction() is explicit
    assert db.execute("SELECT * FROM records") == (
        [(1,), (2,)] if explicit else [(1,)]
    )
    if explicit:
        with pytest.raises(DatabaseLockError):
            Database(str(path), lock_timeout=0)
    else:
        assert Database(str(path)).execute("SELECT * FROM records") == [(1,)]
    assert list(tmp_path.glob("*.tmp")) == []

    if explicit:
        db.commit_transaction()
    else:
        db.execute("INSERT INTO records VALUES (2)")
    assert Database(str(path)).execute("SELECT * FROM records") == [(1,), (2,)]


@pytest.mark.parametrize("initial", [False, True])
@pytest.mark.parametrize("failure_kind", ["read", "oversized", "short_write"])
def test_candidate_io_failure_does_not_publish(tmp_path, monkeypatch, initial, failure_kind):
    path = tmp_path / "io-failure.db"
    db = Database(str(path), enable_backups=False, max_database_size_bytes=4096)
    if not initial:
        db.execute("CREATE TABLE original (id int)")
    original = path.read_bytes() if path.exists() else None
    revision = db.storage.revision
    read = storage_engine.read_bounded_file
    fdopen = os.fdopen
    replace = Mock(wraps=os.replace)

    def fail_candidate_read(filename, max_bytes):
        if filename.endswith(".tmp"):
            if failure_kind == "oversized":
                with open(filename, "ab") as file:
                    file.truncate(max_bytes + 1)
            else:
                raise OSError("candidate read failed")
        return read(filename, max_bytes)

    def short_writer(fd, mode):
        file = fdopen(fd, mode)
        wrapper = Mock(wraps=file)
        wrapper.__enter__ = Mock(return_value=wrapper)
        wrapper.__exit__ = Mock(side_effect=file.__exit__)
        wrapper.write.side_effect = lambda content: file.write(content[:-1])
        return wrapper

    with monkeypatch.context() as failure:
        failure.setattr(storage_engine.os, "replace", replace)
        if failure_kind == "short_write":
            failure.setattr(storage_engine.os, "fdopen", short_writer)
        else:
            failure.setattr(storage_engine, "read_bounded_file", fail_candidate_read)
        error = DatabaseResourceLimitError if failure_kind == "oversized" else OSError
        with pytest.raises(error):
            db.execute("CREATE TABLE candidate (id int)")

    replace.assert_not_called()
    assert (path.read_bytes() if path.exists() else None) == original
    assert db.storage.revision == revision
    assert "candidate" not in db.tables()
    assert not db.transactions.is_in_transaction()
    assert list(tmp_path.glob("*.tmp")) == []
    db.execute("CREATE TABLE candidate (id int)")
    assert "candidate" in Database(str(path)).tables()
