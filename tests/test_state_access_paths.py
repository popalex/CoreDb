"""Keep database execution off detached inspection copies."""

from coredb import Database
from coredb.executors.base_executor import BaseExecutor
from coredb.storage.storage_engine import StorageEngine
from coredb.transactions.transaction_manager import TransactionManager


COLLECTIONS = ("tables", "indexes", "index_names", "primary_keys", "migration_history")


def test_execution_does_not_capture_public_snapshot_callbacks(tmp_path, monkeypatch):
    def reject_snapshot(*args, **kwargs):
        raise AssertionError("Engine execution requested an inspection snapshot")

    monkeypatch.setattr(StorageEngine, "get_state", reject_snapshot)
    monkeypatch.setattr(TransactionManager, "get_current_state", reject_snapshot)
    monkeypatch.setattr(BaseExecutor, "get_current_state", reject_snapshot)
    db = Database(str(tmp_path / "private-paths.db"), enable_backups=False)
    try:
        with db.transaction():
            db.execute("CREATE TABLE records (id int PRIMARY KEY, note str)")
            db.execute("CREATE INDEX idx_note ON records (note)")
            db.execute("INSERT INTO records VALUES (1, 'a'), (2, 'b')")
            assert db.execute("SELECT * FROM records WHERE id=1").fetchall() == [
                (1, "a")
            ]
            db.execute("UPDATE records SET note='changed' WHERE id=2")
            with db.transaction():
                db.execute("DELETE FROM records WHERE id=1")
            assert db.execute("SELECT * FROM records").fetchall() == [(2, "changed")]
        assert (
            db.explain("SELECT * FROM records WHERE note=?")["access_method"]
            == "index_lookup"
        )
        assert db.tables() == ["records"]
        db.execute("DROP INDEX idx_note ON records")
        db.execute("DROP TABLE records")
    finally:
        db.close()


def test_internal_execution_does_not_read_public_collection_copies(
    tmp_path, monkeypatch
):
    def reject_collection(self):
        raise AssertionError("Engine execution requested a public collection copy")

    for name in COLLECTIONS:
        monkeypatch.setattr(StorageEngine, name, property(reject_collection))
    db = Database(str(tmp_path / "private-collections.db"), enable_backups=False)
    try:
        with db.transaction():
            db.execute("CREATE TABLE records (id int PRIMARY KEY, note str UNIQUE)")
            db.execute("INSERT INTO records VALUES (1, 'a'), (2, 'b')")
            db.execute("CREATE INDEX idx_id ON records (id)")
            assert db.execute("SELECT * FROM records WHERE id=1").fetchall() == [
                (1, "a")
            ]
            db.execute("UPDATE records SET note='changed' WHERE id=2")
            with db.transaction():
                db.execute("DELETE FROM records WHERE id=1")
            db.execute("DROP INDEX idx_id ON records")
        db.execute("CREATE TABLE extra (id int)")
        db.execute("INSERT INTO extra VALUES (3)")
        db.create_primary_key("extra", "id")
        db.execute("DROP TABLE extra")
        assert db.execute("SELECT * FROM records").fetchall() == [(2, "changed")]
        db.execute("DROP TABLE records")
    finally:
        db.close()
