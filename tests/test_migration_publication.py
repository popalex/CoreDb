import hashlib
import threading
from datetime import datetime, timezone
from pathlib import Path

import msgpack
import pytest

from coredb import Database, IndeterminateCommitError
from coredb.exceptions import BackupError, CorruptionError
from coredb.storage.backup_manager import BackupManager
from coredb.storage import storage_engine
from coredb.storage.checksum_manager import ChecksumManager
from coredb.storage.payload_format import (CURRENT_PAYLOAD_VERSION,
                                           CURRENT_SCHEMA_VERSION)
from coredb.storage.recovery_manager import RecoveryManager
from coredb.storage.storage_engine import StorageEngine


def _legacy_state(revision: int = 5) -> dict:
    return {
        "tables": {
            "records": {
                "columns": [
                    {"name": "id", "type": "int", "primary_key": True,
                     "not_null": False, "unique": False},
                ],
                "rows": [{"id": 1}],
            }
        },
        "indexes": {},
        "index_names": {},
        "primary_keys": {"records": "id"},
        "revision": revision,
    }


def _write_legacy(path: Path, *, checksummed: bool = False) -> bytes:
    payload = msgpack.packb(_legacy_state(), use_bin_type=True)
    content = (
        ChecksumManager().add_checksum_header(payload)
        if checksummed
        else payload
    )
    path.write_bytes(content)
    return content


def _write_v1(path: Path) -> bytes:
    state = {**_legacy_state(), "payload_version": 1}
    content = msgpack.packb(state, use_bin_type=True)
    path.write_bytes(content)
    return content


def _write_v2(path: Path) -> bytes:
    state = {
        **_legacy_state(),
        "payload_version": 2,
        "migration_history": [],
    }
    content = msgpack.packb(state, use_bin_type=True)
    path.write_bytes(content)
    return content


def _decode(path: Path) -> dict:
    content = path.read_bytes()
    checksum = ChecksumManager()
    if checksum.has_checksum_header(content):
        content, valid = checksum.extract_and_verify(content)
        assert valid
    return msgpack.unpackb(content, raw=False, strict_map_key=False)


@pytest.mark.parametrize("checksummed", [False, True])
def test_open_durably_publishes_legacy_migration_with_verified_backup(
    tmp_path,
    checksummed: bool,
) -> None:
    path = tmp_path / "legacy.db"
    original = _write_legacy(path, checksummed=checksummed)

    db = Database(str(path), enable_backups=False)

    assert db.execute("SELECT * FROM records") == [(1,)]
    migrated = _decode(path)
    assert migrated["payload_version"] == CURRENT_PAYLOAD_VERSION
    assert migrated["revision"] == 6
    backups = db.storage.backup_manager.list_backups(str(path))
    assert len(backups) == 1
    assert Path(backups[0]).read_bytes() == original
    assert RecoveryManager().validate_database_file(backups[0])["revision"] == 5
    audit = migrated["migration_history"]
    assert len(audit) == 1
    assert audit[0]["source_version"] == 0
    assert audit[0]["target_version"] == CURRENT_PAYLOAD_VERSION
    assert audit[0]["source_revision"] == 5
    assert audit[0]["target_revision"] == 6
    assert audit[0]["rollback_backup"] == Path(backups[0]).name
    assert audit[0]["rollback_sha256"] == hashlib.sha256(original).hexdigest()
    assert len(audit[0]["migration_id"]) == 32
    migrated_at = datetime.fromisoformat(audit[0]["migrated_at"])
    assert migrated_at.utcoffset() == timezone.utc.utcoffset(None)


def test_open_durably_publishes_v1_migration_with_audit_record(tmp_path) -> None:
    path = tmp_path / "v1.db"
    original = _write_v1(path)

    db = Database(str(path), enable_backups=False)

    migrated = _decode(path)
    audit = migrated["migration_history"]
    backups = db.storage.backup_manager.list_backups(str(path))
    assert migrated["payload_version"] == CURRENT_PAYLOAD_VERSION
    assert migrated["revision"] == 6
    assert len(audit) == 1
    assert audit[0]["source_version"] == 1
    assert audit[0]["target_version"] == CURRENT_PAYLOAD_VERSION
    assert audit[0]["rollback_backup"] == Path(backups[0]).name
    assert audit[0]["rollback_sha256"] == hashlib.sha256(original).hexdigest()


def test_damaged_migration_candidate_preserves_original_and_backup(
    tmp_path, monkeypatch
) -> None:
    path = tmp_path / "damaged-migration.db"
    original = _write_legacy(path)
    read = storage_engine.read_bounded_file

    def damage_candidate(filename, max_bytes):
        if filename.endswith(".tmp"):
            Path(filename).write_bytes(b"damaged")
        return read(filename, max_bytes)

    with monkeypatch.context() as failure:
        failure.setattr(storage_engine, "read_bounded_file", damage_candidate)
        with pytest.raises(CorruptionError, match="candidate"):
            Database(str(path), enable_backups=False)

    assert path.read_bytes() == original
    backups = BackupManager().list_backups(str(path))
    assert backups
    assert all(Path(backup).read_bytes() == original for backup in backups)
    assert list(tmp_path.glob("*.tmp")) == []
    reopened = Database(str(path), enable_backups=False)
    assert reopened.execute("SELECT * FROM records") == [(1,)]
    assert reopened.storage.revision == 6


def test_open_durably_publishes_v2_schema_migration(tmp_path) -> None:
    path = tmp_path / "v2.db"
    original = _write_v2(path)

    db = Database(str(path), enable_backups=False)

    migrated = _decode(path)
    audit = migrated["migration_history"]
    backups = db.storage.backup_manager.list_backups(str(path))
    assert migrated["payload_version"] == CURRENT_PAYLOAD_VERSION
    assert migrated["schema_version"] == CURRENT_SCHEMA_VERSION
    assert migrated["revision"] == 6
    assert len(audit) == 1
    assert audit[0]["source_version"] == 2
    assert audit[0]["target_version"] == CURRENT_PAYLOAD_VERSION
    assert audit[0]["rollback_backup"] == Path(backups[0]).name
    assert audit[0]["rollback_sha256"] == hashlib.sha256(original).hexdigest()


def test_reopening_migrated_payload_does_not_duplicate_audit_record(tmp_path) -> None:
    path = tmp_path / "migrated.db"
    _write_legacy(path)
    migrated = Database(str(path), enable_backups=False)
    original_history = migrated.storage.migration_history
    original_bytes = path.read_bytes()
    original_backups = migrated.storage.backup_manager.list_backups(str(path))

    reopened = Database(str(path), enable_backups=False)

    assert reopened.storage.migration_history == original_history
    assert path.read_bytes() == original_bytes
    assert reopened.storage.backup_manager.list_backups(str(path)) == original_backups


def test_opening_current_payload_is_idempotent_and_creates_no_backup(tmp_path) -> None:
    path = tmp_path / "current.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int)")
    original = path.read_bytes()
    revision = db.storage.revision

    reopened = Database(str(path), enable_backups=False)

    assert path.read_bytes() == original
    assert reopened.storage.revision == revision
    assert reopened.storage.backup_manager.list_backups(str(path)) == []


def test_migration_backup_failure_leaves_original_generation(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "backup_failure.db"
    original = _write_legacy(path)

    def fail_backup(_self, _filename):
        raise BackupError("migration backup unavailable")

    monkeypatch.setattr(BackupManager, "create_backup", fail_backup)

    with pytest.raises(BackupError, match="migration backup unavailable"):
        Database(str(path), enable_backups=False)

    assert path.read_bytes() == original


def test_prepublication_failure_leaves_original_generation(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "write_failure.db"
    original = _write_legacy(path)

    def fail_save(_self, _state=None, **_kwargs):
        raise OSError("synthetic migration write failure")

    monkeypatch.setattr(StorageEngine, "_save_to_file", fail_save)

    with pytest.raises(OSError, match="synthetic migration write failure"):
        Database(str(path), enable_backups=False)

    assert path.read_bytes() == original


def test_post_reopen_failure_restores_verified_original_generation(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "reopen_failure.db"
    original = _write_legacy(path)
    validate = RecoveryManager.validate_database_file

    def fail_migrated_reopen(self, file_path):
        if Path(file_path) == path:
            raise CorruptionError("synthetic post-migration validation failure")
        return validate(self, file_path)

    monkeypatch.setattr(
        RecoveryManager,
        "validate_database_file",
        fail_migrated_reopen,
    )

    with pytest.raises(
        CorruptionError,
        match="synthetic post-migration validation failure",
    ):
        Database(str(path), enable_backups=False)

    assert path.read_bytes() == original


def test_uncertain_migration_preserves_published_generation_and_backup(
    tmp_path, monkeypatch
) -> None:
    path = tmp_path / "uncertain_migration.db"
    original = _write_legacy(path)

    def fail_sync(_directory):
        raise OSError("migration directory sync failed")

    with monkeypatch.context() as failure:
        failure.setattr(StorageEngine, "_fsync_directory", staticmethod(fail_sync))
        with pytest.raises(IndeterminateCommitError) as caught:
            Database(str(path), enable_backups=False)

    assert caught.value.previous_revision == 5
    assert caught.value.attempted_revision == 6
    assert isinstance(caught.value.__cause__, OSError)
    published = path.read_bytes()
    migrated = _decode(path)
    assert migrated["payload_version"] == CURRENT_PAYLOAD_VERSION
    assert migrated["revision"] == 6
    assert len(migrated["migration_history"]) == 1
    backups = BackupManager().list_backups(str(path))
    assert len(backups) == 1
    assert Path(backups[0]).read_bytes() == original

    reopened = Database(str(path), enable_backups=False, lock_timeout=0)
    assert reopened.execute("SELECT * FROM records") == [(1,)]
    assert reopened.storage.revision == 6
    assert path.read_bytes() == published
    assert len(reopened.storage.migration_history) == 1


def test_concurrent_openers_coalesce_one_legacy_migration(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "concurrent_legacy.db"
    _write_legacy(path)
    barrier = threading.Barrier(2)
    publish = StorageEngine._publish_pending_migration
    results = []
    errors = []

    def synchronized_publish(self):
        if self._loaded_payload_version < CURRENT_PAYLOAD_VERSION:
            barrier.wait(timeout=10)
        return publish(self)

    def open_database():
        try:
            database = Database(str(path), enable_backups=False)
            results.append((database.storage.revision, database.tables()))
        except Exception as exc:
            errors.append(exc)

    monkeypatch.setattr(
        StorageEngine,
        "_publish_pending_migration",
        synchronized_publish,
    )
    threads = [threading.Thread(target=open_database) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert errors == []
    assert results == [(6, ["records"]), (6, ["records"])]
    assert _decode(path)["revision"] == 6
    assert len(BackupManager().list_backups(str(path))) == 1
