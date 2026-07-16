import pytest

from coredb import Database
from coredb.exceptions import BackupError


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "mandatory_backups.db"),
        enable_backups=True,
    )
    database.execute("CREATE TABLE records (id int PRIMARY KEY, note str)")
    return database


def test_backup_failure_aborts_autocommit_in_memory_and_on_disk(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    revision = db.storage.revision

    def fail_backup(_filename: str) -> str:
        raise BackupError("backup volume unavailable")

    monkeypatch.setattr(db.storage.backup_manager, "create_backup", fail_backup)

    with pytest.raises(BackupError, match="backup volume unavailable"):
        db.execute("INSERT INTO records VALUES (?, ?)", (1, "not committed"))

    assert db.storage.revision == revision
    assert db.execute("SELECT * FROM records") == []
    assert Database(db.storage.filename, enable_backups=False).execute(
        "SELECT * FROM records"
    ) == []


def test_backup_failure_keeps_explicit_commit_retryable(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_backup = db.storage.backup_manager.create_backup
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO records VALUES (?, ?)", (1, "pending"))

    def fail_backup(_filename: str) -> str:
        raise BackupError("backup permission denied")

    monkeypatch.setattr(db.storage.backup_manager, "create_backup", fail_backup)
    with pytest.raises(BackupError, match="backup permission denied"):
        db.execute("COMMIT")

    assert db.transactions.is_in_transaction()
    assert db.storage.tables["records"]["rows"] == []
    assert db.execute("SELECT * FROM records") == [(1, "pending")]

    monkeypatch.setattr(db.storage.backup_manager, "create_backup", create_backup)
    db.execute("COMMIT")
    assert not db.transactions.is_in_transaction()
    assert db.execute("SELECT * FROM records") == [(1, "pending")]


def test_retention_cleanup_failure_does_not_invalidate_created_backup(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_cleanup(_filename: str, _keep: int) -> int:
        raise OSError("cleanup denied")

    monkeypatch.setattr(
        db.storage.backup_manager,
        "cleanup_old_backups",
        fail_cleanup,
    )

    db.execute("INSERT INTO records VALUES (?, ?)", (1, "committed"))

    assert db.execute("SELECT * FROM records") == [(1, "committed")]
    assert db.storage.backup_manager.list_backups(db.storage.filename)
