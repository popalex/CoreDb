"""Keep inspection snapshots independent of live and transactional state."""

from copy import deepcopy
from pathlib import Path

import msgpack
import pytest

from coredb import Database
from coredb.exceptions import IntegrityError


GETTERS = ("storage", "transactions", "query_executor", "dml_executor", "ddl_executor")
VISIBLE_GETTERS = GETTERS[1:]
BASE_ROWS = [(1, "a", "yes"), (2, "b", "no")]
VISIBLE_FIELDS = {"tables", "indexes", "index_names", "primary_keys"}
STORAGE_FIELDS = VISIBLE_FIELDS | {"migration_history", "schema_version", "revision"}


def _inspect(db, getter):
    component = getattr(db, getter)
    return (
        component.get_state() if getter == "storage" else component.get_current_state()
    )


def _assert_plain_tree(value):
    if isinstance(value, dict):
        assert type(value) is dict
        for child in value.values():
            _assert_plain_tree(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _assert_plain_tree(child)


def _assert_records(db, expected=BASE_ROWS):
    assert db.execute("SELECT * FROM records ORDER BY id").fetchall() == expected
    assert db.execute("SELECT id FROM records WHERE required='yes'").fetchall() == [
        (1,)
    ]
    assert db.primary_key("records") == "id"
    assert sorted(db.index_names()) == ["idx_required", "records_note_unique_idx"]


@pytest.fixture
def db(tmp_path):
    database = Database(str(tmp_path / "inspection.db"), enable_backups=False)
    with database.transaction():
        database.execute(
            "CREATE TABLE records (id int PRIMARY KEY, note str UNIQUE, required str NOT NULL)"
        )
        database.execute("CREATE INDEX idx_required ON records (required)")
        database.execute("INSERT INTO records VALUES (1, 'a', 'yes'), (2, 'b', 'no')")
    yield database
    while database.transactions.is_in_transaction():
        database.rollback_transaction()
    database.close()


@pytest.mark.parametrize("getter", GETTERS)
@pytest.mark.parametrize("active", (False, True))
def test_nested_snapshot_edits_cannot_change_database(db, getter, active):
    if active:
        db.begin_transaction()
    path = Path(db.storage.filename)
    before = path.read_bytes()
    snapshot = _inspect(db, getter)
    _assert_plain_tree(snapshot)
    original = deepcopy(snapshot)
    expected_fields = (
        STORAGE_FIELDS if getter == "storage" or not active else VISIBLE_FIELDS
    )
    assert set(snapshot) == expected_fields

    table = snapshot["tables"]["records"]
    table["rows"][0]["note"] = "edited outside the transaction"
    table["rows"].append({"id": 3, "note": "a", "required": None})
    table["columns"][0]["name"] = "renamed"
    table["columns"][1]["unique"] = False
    snapshot["indexes"]["records"]["required"]["yes"].append(999)
    snapshot["indexes"]["records"]["note"].clear()
    snapshot["index_names"]["idx_required"] = ("missing", "column")
    snapshot["primary_keys"]["records"] = "required"
    if "migration_history" in snapshot:
        snapshot["migration_history"].append({"migration_id": "inspection-only"})
        snapshot["schema_version"] = 999
        snapshot["revision"] = -1
    snapshot["tables"]["invented"] = {"columns": [], "rows": []}

    assert _inspect(db, getter) == original
    _assert_records(db)
    with pytest.raises(IntegrityError):
        db.execute("INSERT INTO records VALUES (3, 'a', 'yes')")
    assert path.read_bytes() == before
    if active:
        db.rollback_transaction()
    db.close()
    reopened = Database(str(path), enable_backups=False)
    try:
        _assert_records(reopened)
    finally:
        reopened.close()


@pytest.mark.parametrize("getter", VISIBLE_GETTERS)
@pytest.mark.parametrize("commit", (False, True))
def test_retained_snapshot_survives_scope_exit_and_later_writes(db, getter, commit):
    db.begin_transaction()
    db.execute("UPDATE records SET note='pending' WHERE id=1")
    snapshot = _inspect(db, getter)
    frozen = deepcopy(snapshot)
    if commit:
        db.commit_transaction()
    else:
        db.rollback_transaction()
    db.execute("UPDATE records SET note='later' WHERE id=1")
    db.close()

    _assert_plain_tree(snapshot)
    assert snapshot == frozen
    assert snapshot["tables"]["records"]["rows"][0]["note"] == "pending"
    snapshot["tables"]["records"]["rows"][0]["note"] = "retained edit"
    reopened = Database(db.storage.filename, enable_backups=False)
    try:
        assert reopened.execute("SELECT note FROM records WHERE id=1").fetchall() == [
            ("later",)
        ]
    finally:
        reopened.close()


@pytest.mark.parametrize("getter", VISIBLE_GETTERS)
def test_snapshots_materialize_nested_ddl_without_live_proxy_lifetimes(db, getter):
    db.execute("CREATE TABLE other (id int, note str)")
    db.execute("INSERT INTO other VALUES (9, 'original')")
    db.execute("CREATE INDEX idx_other ON other (note)")
    db.begin_transaction()
    db.execute("DROP TABLE other")
    db.execute("CREATE TABLE other (id int, note str, flag bool)")
    db.execute("INSERT INTO other VALUES (5, 'recreated', TRUE)")
    db.create_primary_key("other", "id")
    db.execute("CREATE INDEX idx_other ON other (note)")
    outer = _inspect(db, getter)
    outer_copy = deepcopy(outer)
    assert outer["primary_keys"]["other"] == "id"
    assert outer["tables"]["other"]["rows"] == [
        {"id": 5, "note": "recreated", "flag": True}
    ]
    db.begin_transaction()
    db.execute("DELETE FROM records WHERE id=2")
    db.execute("DROP TABLE other")
    db.execute("DROP INDEX idx_required ON records")
    db.execute("CREATE TABLE child_only (id int)")
    inner = _inspect(db, getter)
    inner_copy = deepcopy(inner)
    assert "other" not in inner["tables"]
    assert "other" not in inner["primary_keys"]
    assert "idx_other" not in inner["index_names"]
    assert "idx_required" not in inner["index_names"]
    assert "child_only" in inner["tables"]
    assert len(inner["tables"]["records"]["rows"]) == 1
    db.rollback_transaction()
    assert _inspect(db, getter) == outer_copy
    db.rollback_transaction()
    db.close()
    assert outer == outer_copy
    assert inner == inner_copy
    reopened = Database(db.storage.filename, enable_backups=False)
    try:
        assert reopened.execute("SELECT * FROM other").fetchall() == [(9, "original")]
    finally:
        reopened.close()


def test_storage_snapshot_is_committed_while_visible_snapshot_includes_pending_work(db):
    before = db.storage.get_state()
    db.begin_transaction()
    db.execute("UPDATE records SET note='pending' WHERE id=1")
    db.execute("CREATE TABLE pending_table (id int)")
    assert db.storage.get_state() == before
    visible = db.transactions.get_current_state()
    assert visible["tables"]["records"]["rows"][0]["note"] == "pending"
    assert "pending_table" in visible["tables"]
    db.rollback_transaction()
    assert visible["tables"]["records"]["rows"][0]["note"] == "pending"
    assert "pending_table" not in db.tables()


def test_inspection_does_not_materialize_copy_on_write_entries(db):
    db.begin_transaction()
    db.begin_transaction()
    path = Path(db.storage.filename)
    before = path.read_bytes()
    for getter in GETTERS:
        _assert_plain_tree(_inspect(db, getter))
    for layer in db.transactions._transaction_stack:
        assert layer["modified_tables"] == {}
        assert layer["modified_indexes"] == {}
    assert path.read_bytes() == before


def test_migration_audit_snapshots_detach_nested_history_entries(tmp_path):
    path = tmp_path / "legacy.db"
    path.write_bytes(msgpack.packb({"tables": {}, "revision": 3}, use_bin_type=True))
    database = Database(str(path), enable_backups=False)
    try:
        snapshot = database.storage.get_state()
        expected = deepcopy(snapshot["migration_history"])
        assert expected
        before = path.read_bytes()
        snapshot["migration_history"][0]["migration_id"] = "edited"
        snapshot["migration_history"].append({"migration_id": "snapshot only"})
        assert database.storage.get_state()["migration_history"] == expected
        assert (
            database.transactions.get_current_state()["migration_history"] == expected
        )
        assert path.read_bytes() == before
    finally:
        database.close()
    reopened = Database(str(path), enable_backups=False)
    try:
        assert reopened.storage.get_state()["migration_history"] == expected
    finally:
        reopened.close()


def test_normal_operations_never_call_public_snapshot_getters(db, monkeypatch):
    def reject_inspection():
        raise AssertionError(
            "Normal database operations requested an inspection snapshot"
        )

    monkeypatch.setattr(db.storage, "get_state", reject_inspection)
    for name in VISIBLE_GETTERS:
        monkeypatch.setattr(getattr(db, name), "get_current_state", reject_inspection)
    assert db.tables() == ["records"]
    assert db.primary_key("records") == "id"
    with db.transaction():
        assert db.execute("SELECT * FROM records").fetchall() == BASE_ROWS
        db.execute("UPDATE records SET required='changed' WHERE id=2")
        db.execute("INSERT INTO records VALUES (3, 'c', 'yes')")
        db.execute("CREATE TABLE scratch (id int)")
        db.execute("CREATE INDEX idx_scratch ON scratch (id)")
        db.execute("DROP INDEX idx_scratch ON scratch")
        db.execute("DROP TABLE scratch")
        with db.transaction():
            db.execute("DELETE FROM records WHERE id=3")
    assert db.execute("SELECT * FROM records ORDER BY id").fetchall() == [
        (1, "a", "yes"),
        (2, "b", "changed"),
    ]
    assert (
        db.explain("SELECT * FROM records WHERE required=?")["access_method"]
        == "index_lookup"
    )
