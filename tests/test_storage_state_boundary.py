"""Keep public storage collections and adopted state independent of callers."""

from copy import deepcopy
from pathlib import Path
import threading

import msgpack
import pytest

from coredb import Database, DatabaseOwnershipError, IndeterminateCommitError
from coredb.exceptions import IntegrityError


COLLECTIONS = ("tables", "indexes", "index_names", "primary_keys", "migration_history")
ROWS = [(1, "a", None), (2, "b", 7)]


@pytest.fixture
def db(tmp_path):
    database = Database(str(tmp_path / "collections.db"), enable_backups=False)
    with database.transaction():
        database.execute(
            "CREATE TABLE records (id int PRIMARY KEY, note str UNIQUE, group_id int)"
        )
        database.execute("CREATE INDEX idx_group ON records (group_id)")
        database.execute("INSERT INTO records VALUES (1, 'a', NULL), (2, 'b', 7)")
    yield database
    database.close()


def _assert_records(database):
    assert database.execute("SELECT * FROM records ORDER BY id").fetchall() == ROWS
    assert database.execute(
        "SELECT id FROM records WHERE group_id IS NULL"
    ).fetchall() == [(1,)]
    assert database.execute("SELECT id FROM records WHERE group_id=7").fetchall() == [
        (2,)
    ]
    assert database.primary_key("records") == "id"
    assert sorted(database.index_names()) == ["idx_group", "records_note_unique_idx"]
    with pytest.raises(IntegrityError):
        database.execute("INSERT INTO records VALUES (3, 'a', 7)")


def _edit(collection, name):
    if name == "tables":
        collection["records"]["rows"][0]["note"] = "edited"
        collection["records"]["rows"].append({"id": 1, "note": None, "group_id": 9})
        collection["records"]["columns"][0]["name"] = "renamed"
        collection["records"]["columns"][1]["unique"] = False
        collection["invented"] = {"columns": [], "rows": []}
    elif name == "indexes":
        collection["records"]["group_id"][None].append(999)
        collection["records"]["group_id"][7].clear()
        collection["records"]["note"].clear()
    elif name == "index_names":
        collection["idx_group"] = ("missing", "missing")
        collection.pop("records_note_unique_idx")
    elif name == "primary_keys":
        collection["records"] = "group_id"
    else:
        collection.append({"migration_id": "caller-only"})


@pytest.mark.parametrize("name", COLLECTIONS)
def test_collection_edits_are_detached_from_other_reads_and_persistence(db, name):
    path = Path(db.storage.filename)
    before = path.read_bytes()
    first = getattr(db.storage, name)
    second = getattr(db.storage, name)
    original = deepcopy(second)
    assert type(first) is (list if name == "migration_history" else dict)

    _edit(first, name)

    assert second == original
    assert getattr(db.storage, name) == original
    _assert_records(db)
    assert path.read_bytes() == before
    db.close()
    reopened = Database(str(path), enable_backups=False)
    try:
        _assert_records(reopened)
        actual = getattr(reopened.storage, name)
        if name == "index_names":
            assert {key: tuple(target) for key, target in actual.items()} == original
        else:
            assert actual == original
    finally:
        reopened.close()


@pytest.mark.parametrize("name", COLLECTIONS)
def test_public_collection_assignment_is_rejected_without_changing_state(db, name):
    before = db.storage.get_state()
    before_bytes = Path(db.storage.filename).read_bytes()
    with pytest.raises(AttributeError):
        setattr(db.storage, name, [] if name == "migration_history" else {})
    with pytest.raises(AttributeError):
        delattr(db.storage, name)
    assert db.storage.get_state() == before
    assert Path(db.storage.filename).read_bytes() == before_bytes
    _assert_records(db)


def test_retained_collections_show_loaded_generation_without_following_transactions(db):
    retained = {name: getattr(db.storage, name) for name in COLLECTIONS}
    frozen = deepcopy(retained)
    db.begin_transaction()
    try:
        db.execute("UPDATE records SET note='pending' WHERE id=1")
        db.execute("CREATE TABLE pending_table (id int PRIMARY KEY)")
        db.execute("CREATE INDEX idx_pending ON pending_table (id)")
        assert {name: getattr(db.storage, name) for name in COLLECTIONS} == frozen
        visible = db.transactions.get_current_state()
        assert visible["tables"]["records"]["rows"][0]["note"] == "pending"
        assert "pending_table" in visible["tables"]
        db.commit_transaction()
    finally:
        if db.transactions.is_in_transaction():
            db.rollback_transaction()
    assert retained == frozen
    assert db.storage.tables["records"]["rows"][0]["note"] == "pending"
    assert "pending_table" in db.storage.tables
    db.close()
    assert retained == frozen


def test_migration_history_property_copies_the_list_and_nested_audit_record(tmp_path):
    path = tmp_path / "legacy.db"
    path.write_bytes(msgpack.packb({"tables": {}, "revision": 3}, use_bin_type=True))
    database = Database(str(path), enable_backups=False)
    try:
        history = database.storage.migration_history
        expected = deepcopy(history)
        assert expected
        before = path.read_bytes()
        history[0]["migration_id"] = "changed"
        history.append({"migration_id": "caller-only"})
        assert database.storage.migration_history == expected
        assert database.storage.get_state()["migration_history"] == expected
        assert path.read_bytes() == before
    finally:
        database.close()
    reopened = Database(str(path), enable_backups=False)
    try:
        assert reopened.storage.migration_history == expected
    finally:
        reopened.close()


@pytest.mark.parametrize("name", COLLECTIONS)
def test_collection_reads_reject_cross_thread_access_before_returning_data(db, name):
    outcomes = []

    def inspect():
        try:
            outcomes.append(getattr(db.storage, name))
        except BaseException as error:
            outcomes.append(error)

    worker = threading.Thread(target=inspect)
    worker.start()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert len(outcomes) == 1
    assert isinstance(outcomes[0], DatabaseOwnershipError)
    _assert_records(db)


def _make_uncertain(db, monkeypatch):
    def fail_sync(directory):
        raise OSError("directory sync failed")

    monkeypatch.setattr(db.storage, "_fsync_directory", fail_sync)
    with pytest.raises(IndeterminateCommitError) as caught:
        db.execute("INSERT INTO records VALUES (3, 'c', 7)")
    assert isinstance(caught.value.__cause__, OSError)
    assert str(caught.value.__cause__) == "directory sync failed"


@pytest.mark.parametrize("name", COLLECTIONS)
def test_collection_reads_reject_an_uncertain_storage_generation(db, monkeypatch, name):
    _make_uncertain(db, monkeypatch)
    before = Path(db.storage.filename).read_bytes()
    with pytest.raises(IndeterminateCommitError):
        getattr(db.storage, name)
    assert Path(db.storage.filename).read_bytes() == before


def test_set_state_adopts_independent_nested_collections_before_saving(db):
    candidate = db.storage.get_state()
    expected = deepcopy(candidate)
    assert candidate["indexes"]["records"]["group_id"] == {None: [0], 7: [1]}
    assert candidate["index_names"]["idx_group"] == ("records", "group_id")
    db.storage.set_state(candidate)
    for name in COLLECTIONS:
        _edit(candidate[name], name)
    assert db.storage.get_state() == expected
    db.storage.save()
    _assert_records(db)
    path = db.storage.filename
    db.close()
    reopened = Database(path, enable_backups=False)
    try:
        _assert_records(reopened)
        assert reopened.storage.migration_history == []
    finally:
        reopened.close()


def test_set_state_copy_failure_preserves_all_previous_fields(db):
    class CannotCopy(dict):
        def __deepcopy__(self, memo):
            raise RuntimeError("cannot copy supplied rows")

    before = db.storage.get_state()
    candidate = deepcopy(before)
    candidate["tables"]["records"]["rows"].append(
        CannotCopy(id=3, note="c", group_id=7)
    )
    with pytest.raises(RuntimeError, match="cannot copy supplied rows"):
        db.storage.set_state(candidate)
    assert db.storage.get_state() == before
    _assert_records(db)


@pytest.mark.parametrize("mode", ("thread", "uncertain"))
def test_set_state_checks_handle_before_copying_input(db, monkeypatch, mode):
    copied = []

    class DetectCopy(dict):
        def __deepcopy__(self, memo):
            copied.append(True)
            raise AssertionError("input copied before handle check")

    supplied = DetectCopy()
    if mode == "uncertain":
        _make_uncertain(db, monkeypatch)
        with pytest.raises(IndeterminateCommitError):
            db.storage.set_state(supplied)
    else:
        outcomes = []

        def replace_state():
            try:
                db.storage.set_state(supplied)
            except BaseException as error:
                outcomes.append(error)

        worker = threading.Thread(target=replace_state)
        worker.start()
        worker.join(timeout=5)
        assert not worker.is_alive()
        assert len(outcomes) == 1
        assert isinstance(outcomes[0], DatabaseOwnershipError)
    assert copied == []
