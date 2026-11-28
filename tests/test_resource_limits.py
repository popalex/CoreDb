from pathlib import Path

import msgpack
import pytest

from coredb import Database, DatabaseResourceLimitError
from coredb.storage.recovery_manager import RecoveryManager
from coredb.storage.resource_limits import read_bounded_file
from coredb.storage.storage_engine import StorageEngine


def _payload(row_count: int) -> dict:
    return {
        "payload_version": 2,
        "tables": {
            "records": {
                "columns": [
                    {
                        "name": "id",
                        "type": "int",
                        "primary_key": False,
                        "not_null": False,
                        "unique": False,
                    }
                ],
                "rows": [{"id": position} for position in range(row_count)],
            }
        },
        "indexes": {},
        "index_names": {},
        "primary_keys": {},
        "migration_history": [],
        "revision": 1,
    }


def _write_payload(path: Path, row_count: int) -> bytes:
    content = msgpack.packb(_payload(row_count), use_bin_type=True)
    path.write_bytes(content)
    return content


def test_bounded_reader_accepts_exact_limit_and_rejects_next_byte(tmp_path) -> None:
    path = tmp_path / "bounded.bin"
    path.write_bytes(b"12345678")

    assert read_bounded_file(str(path), 8) == b"12345678"
    with pytest.raises(DatabaseResourceLimitError) as exc_info:
        read_bounded_file(str(path), 7)

    assert exc_info.value.resource == "file size"
    assert exc_info.value.limit == 7
    assert exc_info.value.actual == 8


def test_oversized_sparse_file_is_rejected_without_auto_recovery(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "oversized.db"
    with path.open("wb") as file:
        file.seek(1024 * 1024)
        file.write(b"x")
    original_size = path.stat().st_size

    def unexpected_recovery(*_args, **_kwargs):
        pytest.fail("resource policy rejection must not start auto-recovery")

    monkeypatch.setattr(RecoveryManager, "auto_recover", unexpected_recovery)

    with pytest.raises(DatabaseResourceLimitError, match="file size"):
        Database(str(path), max_database_size_bytes=1024)

    assert path.stat().st_size == original_size


def test_total_row_limit_rejects_load_without_partial_publication(tmp_path) -> None:
    path = tmp_path / "too_many_rows.db"
    _write_payload(path, 2)
    engine = StorageEngine(
        str(path),
        auto_recover=False,
        max_total_rows=1,
    )
    sentinel = {"sentinel": {"columns": [], "rows": []}}
    engine._tables = sentinel

    with pytest.raises(DatabaseResourceLimitError) as exc_info:
        engine.load()

    assert exc_info.value.resource == "total row count"
    assert exc_info.value.actual == 2
    assert engine._tables is sentinel


def test_recovery_candidate_uses_same_row_limit(tmp_path) -> None:
    path = tmp_path / "oversized_backup.db"
    _write_payload(path, 2)
    manager = RecoveryManager(max_total_rows=1)

    with pytest.raises(DatabaseResourceLimitError, match="total row count"):
        manager.validate_database_file(str(path))


def test_row_limit_failure_keeps_live_and_disk_state_unchanged(tmp_path) -> None:
    path = tmp_path / "row_save_limit.db"
    db = Database(str(path), enable_backups=False, max_total_rows=1)
    db.execute("CREATE TABLE records (id int)")
    db.execute("INSERT INTO records VALUES (1)")
    original = path.read_bytes()
    revision = db.storage.revision

    with pytest.raises(DatabaseResourceLimitError, match="total row count"):
        db.execute("INSERT INTO records VALUES (2)")

    assert db.execute("SELECT * FROM records") == [(1,)]
    assert path.read_bytes() == original
    assert db.storage.revision == revision


def test_encoded_size_limit_failure_keeps_generation_unchanged(tmp_path) -> None:
    path = tmp_path / "byte_save_limit.db"
    db = Database(
        str(path),
        enable_backups=False,
        max_database_size_bytes=2048,
    )
    db.execute("CREATE TABLE records (value str)")
    original = path.read_bytes()
    revision = db.storage.revision

    with pytest.raises(DatabaseResourceLimitError, match="file size"):
        db.execute("INSERT INTO records VALUES (?)", ("x" * 4096,))

    assert db.execute("SELECT * FROM records") == []
    assert path.read_bytes() == original
    assert db.storage.revision == revision


@pytest.mark.parametrize(
    "argument",
    [
        {"max_database_size_bytes": 0},
        {"max_database_size_bytes": True},
        {"max_total_rows": -1},
        {"max_total_rows": 1.5},
    ],
)
def test_resource_limits_require_positive_integers(tmp_path, argument) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        Database(str(tmp_path / "invalid_limit.db"), **argument)
