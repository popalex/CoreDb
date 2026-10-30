from pathlib import Path

import msgpack
import pytest

from coredb import (Database, UnsupportedDatabaseSchemaVersionError,
                    UnsupportedDatabaseVersionError)
from coredb.exceptions import CorruptionError
from coredb.storage.backup_manager import BackupManager
from coredb.storage.checksum_manager import ChecksumManager
from coredb.storage.payload_format import (CURRENT_PAYLOAD_VERSION,
                                           CURRENT_SCHEMA_VERSION)
from coredb.storage.recovery_manager import RecoveryManager


def _decode(path: Path) -> dict:
    content = path.read_bytes()
    checksum = ChecksumManager()
    if checksum.has_checksum_header(content):
        content, valid = checksum.extract_and_verify(content)
        assert valid
    return msgpack.unpackb(content, raw=False, strict_map_key=False)


def _write(path: Path, state: dict, *, checksummed: bool = True) -> bytes:
    payload = msgpack.packb(state, use_bin_type=True)
    content = (
        ChecksumManager().add_checksum_header(payload)
        if checksummed
        else payload
    )
    path.write_bytes(content)
    return content


def _empty_state(**extra) -> dict:
    return {
        "tables": {},
        "indexes": {},
        "index_names": {},
        "primary_keys": {},
        "revision": 0,
        **extra,
    }


def test_new_writes_persist_current_payload_version(tmp_path) -> None:
    path = tmp_path / "current.db"
    db = Database(str(path), enable_backups=False)

    db.execute("CREATE TABLE records (id int PRIMARY KEY)")

    persisted = _decode(path)
    assert persisted["payload_version"] == CURRENT_PAYLOAD_VERSION
    assert persisted["schema_version"] == CURRENT_SCHEMA_VERSION


@pytest.mark.parametrize("checksummed", [False, True])
def test_legacy_unversioned_payload_upgrades_on_next_write(
    tmp_path,
    checksummed: bool,
) -> None:
    path = tmp_path / "legacy.db"
    _write(path, _empty_state(), checksummed=checksummed)

    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int)")

    persisted = _decode(path)
    assert persisted["payload_version"] == CURRENT_PAYLOAD_VERSION
    assert persisted["schema_version"] == CURRENT_SCHEMA_VERSION


def test_future_payload_is_not_auto_recovered_or_modified(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "future.db"
    original = _write(path, _empty_state(payload_version=999))
    recovery_called = False

    def unexpected_recovery(*_args, **_kwargs):
        nonlocal recovery_called
        recovery_called = True
        return True

    monkeypatch.setattr(RecoveryManager, "auto_recover", unexpected_recovery)

    with pytest.raises(UnsupportedDatabaseVersionError) as exc_info:
        Database(str(path), enable_backups=False, auto_recover=True)

    assert exc_info.value.found_version == 999
    assert exc_info.value.max_supported_version == CURRENT_PAYLOAD_VERSION
    assert recovery_called is False
    assert path.read_bytes() == original


def test_future_payload_cannot_be_overwritten_by_loaded_instance(tmp_path) -> None:
    path = tmp_path / "future_write.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int PRIMARY KEY)")
    future_state = _decode(path)
    future_state["payload_version"] = CURRENT_PAYLOAD_VERSION + 1
    future_bytes = _write(path, future_state)

    with pytest.raises(UnsupportedDatabaseVersionError):
        db.execute("INSERT INTO records VALUES (?)", (1,))

    with pytest.raises(UnsupportedDatabaseVersionError):
        db.execute("SELECT * FROM records")
    assert path.read_bytes() == future_bytes


def test_recovery_validation_rejects_future_backup_candidate(tmp_path) -> None:
    path = tmp_path / "recovery.db"
    _write(path, _empty_state(payload_version=CURRENT_PAYLOAD_VERSION + 1))
    manager = RecoveryManager(ChecksumManager(), BackupManager())

    with pytest.raises(UnsupportedDatabaseVersionError):
        manager.validate_database_file(str(path))


def _current_state(**extra) -> dict:
    state = _empty_state(
        payload_version=CURRENT_PAYLOAD_VERSION,
        schema_version=CURRENT_SCHEMA_VERSION,
        migration_history=[],
    )
    state.update(extra)
    return state


@pytest.mark.parametrize("field,unsupported", [
    ("payload_version", UnsupportedDatabaseVersionError),
    ("schema_version", UnsupportedDatabaseSchemaVersionError),
])
@pytest.mark.parametrize("operation", [
    "auto_recover", "detect_corruption", "corruption_report", "manual_recovery_info",
])
@pytest.mark.parametrize("checksummed", [False, True])
def test_recovery_does_not_classify_future_live_versions_as_corruption(
    tmp_path, field, unsupported, operation, checksummed
) -> None:
    path = tmp_path / "future-recovery.db"
    _write(path, _current_state(), checksummed=checksummed)
    backup = BackupManager().create_backup(str(path))
    backup_bytes = Path(backup).read_bytes()
    original = _write(path, _current_state(**{field: 999}), checksummed=checksummed)

    with pytest.raises(unsupported) as caught:
        getattr(RecoveryManager(), operation)(str(path))

    assert caught.value.found_version == 999
    assert path.read_bytes() == original
    assert Path(backup).read_bytes() == backup_bytes
    assert BackupManager().list_backups(str(path)) == [backup]
    assert list(tmp_path.glob("*.corrupted.*")) == []
    assert list(tmp_path.glob("*.tmp")) == []


def test_future_schema_is_not_auto_recovered_or_modified(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "future_schema.db"
    original = _write(
        path,
        _current_state(schema_version=CURRENT_SCHEMA_VERSION + 1),
    )

    def unexpected_recovery(*_args, **_kwargs):
        pytest.fail("future schema must not trigger automatic recovery")

    monkeypatch.setattr(RecoveryManager, "auto_recover", unexpected_recovery)

    with pytest.raises(UnsupportedDatabaseSchemaVersionError) as exc_info:
        Database(str(path), enable_backups=False, auto_recover=True)

    assert exc_info.value.found_version == CURRENT_SCHEMA_VERSION + 1
    assert exc_info.value.max_supported_version == CURRENT_SCHEMA_VERSION
    assert path.read_bytes() == original


def test_future_schema_cannot_be_overwritten_by_loaded_instance(tmp_path) -> None:
    path = tmp_path / "future_schema_write.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int)")
    future_state = _decode(path)
    future_state["schema_version"] = CURRENT_SCHEMA_VERSION + 1
    future_bytes = _write(path, future_state)

    with pytest.raises(UnsupportedDatabaseSchemaVersionError):
        db.execute("INSERT INTO records VALUES (1)")

    with pytest.raises(UnsupportedDatabaseSchemaVersionError):
        db.execute("SELECT * FROM records")
    assert path.read_bytes() == future_bytes


@pytest.mark.parametrize("schema_version", [None, 0, -1, True, "1"])
def test_malformed_current_schema_version_is_corruption(
    tmp_path,
    schema_version,
) -> None:
    path = tmp_path / "malformed_schema.db"
    _write(path, _current_state(schema_version=schema_version))

    with pytest.raises(CorruptionError, match="Invalid database schema version"):
        Database(str(path), enable_backups=False, auto_recover=False)


def test_current_payload_requires_schema_version(tmp_path) -> None:
    path = tmp_path / "missing_schema.db"
    state = _current_state()
    state.pop("schema_version")
    _write(path, state)

    with pytest.raises(CorruptionError, match="Invalid database schema version"):
        Database(str(path), enable_backups=False, auto_recover=False)


def test_recovery_validation_rejects_future_schema_candidate(tmp_path) -> None:
    path = tmp_path / "future_schema_recovery.db"
    _write(
        path,
        _current_state(schema_version=CURRENT_SCHEMA_VERSION + 1),
    )

    with pytest.raises(UnsupportedDatabaseSchemaVersionError):
        RecoveryManager().validate_database_file(str(path))
