"""Keep loaded storage metadata immutable and reject invalid state atomically."""

from copy import deepcopy
from pathlib import Path
import threading

import msgpack
import pytest

from coredb import Database, DatabaseOwnershipError, IndeterminateCommitError
from coredb.exceptions import (
    CorruptionError,
    IntegrityError,
    UnsupportedDatabaseSchemaVersionError,
)
from coredb.storage import storage_engine
from coredb.storage.payload_format import CURRENT_SCHEMA_VERSION
from coredb.storage.storage_engine import StorageEngine


METADATA = ("revision", "schema_version")
ROWS = [(1, "a", None), (2, "b", 7)]


@pytest.fixture
def db(tmp_path):
    database = Database(str(tmp_path / "metadata.db"), enable_backups=False)
    with database.transaction():
        database.execute(
            "CREATE TABLE records (id int PRIMARY KEY, note str UNIQUE, group_id int)"
        )
        database.execute("CREATE INDEX idx_group ON records (group_id)")
        database.execute("INSERT INTO records VALUES (1, 'a', NULL), (2, 'b', 7)")
    yield database
    if database.transactions.is_in_transaction():
        database.rollback_transaction()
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
        database.execute("INSERT INTO records VALUES (1, 'other', 7)")
    with pytest.raises(IntegrityError):
        database.execute("INSERT INTO records VALUES (3, 'a', 7)")


def _read_from_worker(storage, names):
    outcomes = []

    def read_metadata():
        for name in names:
            try:
                outcomes.append(getattr(storage, name))
            except BaseException as error:
                outcomes.append(error)

    worker = threading.Thread(target=read_metadata)
    worker.start()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert len(outcomes) == len(names)
    return outcomes


@pytest.mark.parametrize("name", METADATA)
def test_metadata_is_an_owner_checked_read_only_integer(db, name):
    before = db.storage.get_state()
    path = Path(db.storage.filename)
    original = path.read_bytes()
    value = getattr(db.storage, name)
    assert type(value) is int
    assert value == before[name]

    with pytest.raises(AttributeError):
        setattr(db.storage, name, value + 1)
    with pytest.raises(AttributeError):
        delattr(db.storage, name)
    error, = _read_from_worker(db.storage, (name,))
    assert isinstance(error, DatabaseOwnershipError)
    assert error.owner_pid == error.current_pid
    assert error.owner_thread_id != error.current_thread_id
    assert db.storage.get_state() == before
    assert path.read_bytes() == original
    _assert_records(db)


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    [
        ("revision", True, CorruptionError),
        ("revision", -1, CorruptionError),
        ("revision", 1.0, CorruptionError),
        ("revision", "1", CorruptionError),
        ("revision", None, CorruptionError),
        ("schema_version", True, CorruptionError),
        ("schema_version", 0, CorruptionError),
        ("schema_version", -1, CorruptionError),
        ("schema_version", 1.0, CorruptionError),
        ("schema_version", "1", CorruptionError),
        ("schema_version", None, CorruptionError),
        (
            "schema_version", CURRENT_SCHEMA_VERSION + 1,
            UnsupportedDatabaseSchemaVersionError,
        ),
    ],
)
def test_set_state_rejects_metadata_before_adopting_any_field(
    db, field, value, error_type
):
    path = Path(db.storage.filename)
    original = path.read_bytes()
    before = db.storage.get_state()
    candidate = deepcopy(before)
    candidate["tables"]["records"]["rows"][0]["note"] = "candidate"
    candidate["indexes"] = {}
    candidate["index_names"] = {}
    candidate["primary_keys"] = {}
    candidate["migration_history"] = [{"migration_id": "candidate-only"}]
    candidate["revision"] += 10
    candidate[field] = value
    supplied = deepcopy(candidate)

    with pytest.raises(error_type) as caught:
        db.storage.set_state(candidate)

    assert type(caught.value) is error_type
    assert caught.value.file_path == str(path)
    if error_type is UnsupportedDatabaseSchemaVersionError:
        assert caught.value.found_version == value
        assert caught.value.max_supported_version == CURRENT_SCHEMA_VERSION
    assert candidate == supplied
    assert db.storage.get_state() == before
    assert path.read_bytes() == original
    _assert_records(db)
    assert path.read_bytes() == original
    db.close()
    reopened = Database(str(path), enable_backups=False)
    try:
        reloaded = reopened.storage.get_state()
        reloaded["index_names"] = {
            name: tuple(target) for name, target in reloaded["index_names"].items()
        }
        assert reloaded == before
        _assert_records(reopened)
        assert path.read_bytes() == original
    finally:
        reopened.close()


@pytest.mark.parametrize("omitted", [("revision",), ("schema_version",), METADATA])
def test_set_state_omitted_metadata_retains_loaded_values_without_saving(db, omitted):
    before = db.storage.get_state()
    path = Path(db.storage.filename)
    original = path.read_bytes()
    candidate = deepcopy(before)
    for name in omitted:
        del candidate[name]
    candidate["tables"]["records"]["rows"][0]["note"] = "staged"
    candidate["indexes"]["records"]["note"] = {"staged": [0], "b": [1]}
    expected = deepcopy({**candidate, **{name: before[name] for name in omitted}})

    db.storage.set_state(candidate)

    assert db.storage.get_state() == expected
    assert {name: getattr(db.storage, name) for name in METADATA} == {
        name: before[name] for name in METADATA
    }
    candidate["tables"]["records"]["rows"][0]["note"] = "caller edit"
    assert db.storage.get_state() == expected
    assert path.read_bytes() == original
    db.close()
    reopened = Database(str(path), enable_backups=False)
    try:
        _assert_records(reopened)
    finally:
        reopened.close()


def test_set_state_accepts_zero_revision_without_persisting_it(db):
    candidate = db.storage.get_state()
    candidate["revision"] = 0
    candidate["schema_version"] = CURRENT_SCHEMA_VERSION
    path = Path(db.storage.filename)
    original = path.read_bytes()

    db.storage.set_state(candidate)

    assert db.storage.revision == 0
    assert type(db.storage.revision) is int
    assert db.storage.schema_version == CURRENT_SCHEMA_VERSION
    assert db.storage.get_state() == candidate
    assert path.read_bytes() == original


def test_set_state_copies_input_before_validating_metadata(db):
    class CannotCopy(dict):
        def __deepcopy__(self, memo):
            raise RuntimeError("cannot copy candidate")

    before = db.storage.get_state()
    path = Path(db.storage.filename)
    original = path.read_bytes()
    candidate = CannotCopy(before, revision=True)

    with pytest.raises(RuntimeError, match="cannot copy candidate"):
        db.storage.set_state(candidate)

    assert db.storage.get_state() == before
    assert path.read_bytes() == original


def test_diagnostics_follow_commits_nested_scopes_refresh_and_reopen(db):
    revision = db.storage.revision
    schema_version = db.storage.schema_version
    db.execute("INSERT INTO records VALUES (3, 'c', 7)")
    assert db.storage.revision == revision + 1
    with db.transaction():
        db.execute("UPDATE records SET note='outer' WHERE id=1")
        with db.transaction():
            db.execute("UPDATE records SET group_id=8 WHERE id=3")
        assert db.storage.revision == revision + 1
        assert db.storage.schema_version == schema_version
    assert db.storage.revision == revision + 2
    db.begin_transaction()
    db.execute("UPDATE records SET note='discarded' WHERE id=1")
    db.rollback_transaction()
    assert db.storage.revision == revision + 2

    other = Database(db.storage.filename, enable_backups=False)
    try:
        other.execute("UPDATE records SET note='external' WHERE id=1")
        assert other.storage.revision == revision + 3
    finally:
        other.close()
    assert db.storage.revision == revision + 2
    expected = [(1, "external", None), (2, "b", 7), (3, "c", 8)]
    assert db.execute("SELECT * FROM records ORDER BY id").fetchall() == expected
    assert db.storage.revision == revision + 3
    assert db.storage.schema_version == schema_version
    db.close()
    reopened = Database(db.storage.filename, enable_backups=False)
    try:
        assert reopened.storage.revision == revision + 3
        assert reopened.storage.schema_version == schema_version
        assert reopened.execute("SELECT * FROM records ORDER BY id").fetchall() == expected
    finally:
        reopened.close()


def test_prepublication_failure_keeps_diagnostics_until_successful_retry(db, monkeypatch):
    before = {name: getattr(db.storage, name) for name in METADATA}
    path = Path(db.storage.filename)
    original = path.read_bytes()
    failure = OSError("replace failed before publication")

    def fail_replace(source, target):
        assert Path(target) == path
        raise failure

    db.begin_transaction()
    db.execute("INSERT INTO records VALUES (3, 'c', 7)")
    with monkeypatch.context() as patch:
        patch.setattr(storage_engine.os, "replace", fail_replace)
        with pytest.raises(OSError) as caught:
            db.commit_transaction()
    assert caught.value is failure
    assert {name: getattr(db.storage, name) for name in METADATA} == before
    assert path.read_bytes() == original
    assert db.transactions.transaction_depth() == 1
    assert db.execute("SELECT id FROM records ORDER BY id").fetchall() == [(1,), (2,), (3,)]

    db.commit_transaction()

    assert db.storage.revision == before["revision"] + 1
    assert db.storage.schema_version == before["schema_version"]
    db.close()
    reopened = Database(str(path), enable_backups=False)
    try:
        assert reopened.storage.revision == before["revision"] + 1
        assert reopened.storage.schema_version == before["schema_version"]
        assert reopened.execute("SELECT id FROM records ORDER BY id").fetchall() == [
            (1,), (2,), (3,)
        ]
    finally:
        reopened.close()


def test_uncertain_commit_keeps_loaded_diagnostics_available_only_to_owner(
    db, monkeypatch
):
    before = {name: getattr(db.storage, name) for name in METADATA}
    path = Path(db.storage.filename)
    failure = OSError("directory sync failed after replacement")
    directories = []

    def fail_directory_sync(directory):
        directories.append(directory)
        assert Path(directory) == path.parent
        raise failure

    monkeypatch.setattr(db.storage, "_fsync_directory", fail_directory_sync)
    with pytest.raises(IndeterminateCommitError) as caught:
        db.execute("INSERT INTO records VALUES (3, 'c', 7)")

    assert directories == [str(path.parent)]
    assert caught.value.__cause__ is failure
    assert caught.value.previous_revision == before["revision"]
    assert caught.value.attempted_revision == before["revision"] + 1
    assert {name: getattr(db.storage, name) for name in METADATA} == before
    assert all(type(getattr(db.storage, name)) is int for name in METADATA)
    assert all(
        isinstance(error, DatabaseOwnershipError)
        for error in _read_from_worker(db.storage, METADATA)
    )
    published = path.read_bytes()
    with pytest.raises(IndeterminateCommitError):
        db.storage.get_state()
    with pytest.raises(IndeterminateCommitError):
        db.execute("SELECT * FROM records")
    assert path.read_bytes() == published
    db.close()
    reopened = Database(str(path), enable_backups=False)
    try:
        assert reopened.storage.revision == caught.value.attempted_revision
        assert reopened.storage.schema_version == before["schema_version"]
        assert reopened.execute("SELECT id FROM records ORDER BY id").fetchall() == [
            (1,), (2,), (3,)
        ]
    finally:
        reopened.close()


@pytest.fixture
def forbid_public_metadata(monkeypatch):
    def forbidden(*args):
        raise AssertionError("internal code accessed public storage metadata")

    for name in METADATA:
        monkeypatch.setattr(
            StorageEngine, name,
            property(forbidden, forbidden, forbidden),
        )


def test_internal_execution_serialization_refresh_and_errors_use_private_metadata(
    tmp_path, monkeypatch, forbid_public_metadata
):
    path = tmp_path / "private-metadata.db"
    database = Database(str(path), enable_backups=False)
    try:
        with database.transaction():
            database.execute("CREATE TABLE records (id int PRIMARY KEY)")
            with database.transaction():
                database.execute("INSERT INTO records VALUES (1)")
        state = database.storage.get_state()
        assert state["revision"] == 1
        assert state["schema_version"] == CURRENT_SCHEMA_VERSION
        database.storage.set_state(state)
        database.storage.save()
        assert database.storage.get_state()["revision"] == 2
        other = Database(str(path), enable_backups=False)
        try:
            other.execute("INSERT INTO records VALUES (2)")
        finally:
            other.close()
        assert database.execute("SELECT * FROM records ORDER BY id").fetchall() == [
            (1,), (2,)
        ]
        assert database.storage.get_state()["revision"] == 3
        failure = RuntimeError("cannot adopt published transaction")

        def fail_adoption(state):
            raise failure

        monkeypatch.setattr(
            database.transactions, "_apply_modifications_to_storage", fail_adoption
        )
        with pytest.raises(IndeterminateCommitError) as caught:
            database.execute("INSERT INTO records VALUES (3)")
        assert caught.value.__cause__ is failure
        assert caught.value.previous_revision == 3
        assert caught.value.attempted_revision == 4
    finally:
        database.close()
    reopened = Database(str(path), enable_backups=False)
    try:
        assert reopened.storage.get_state()["revision"] == 4
        assert reopened.execute("SELECT * FROM records ORDER BY id").fetchall() == [
            (1,), (2,), (3,)
        ]
    finally:
        reopened.close()


def test_legacy_migration_and_reopen_use_private_metadata(
    tmp_path, forbid_public_metadata
):
    path = tmp_path / "legacy-metadata.db"
    path.write_bytes(msgpack.packb({"tables": {}, "revision": 5}, use_bin_type=True))
    database = Database(str(path), enable_backups=False)
    try:
        state = database.storage.get_state()
        assert state["revision"] == 6
        assert state["schema_version"] == CURRENT_SCHEMA_VERSION
        assert len(state["migration_history"]) == 1
        audit = state["migration_history"][0]
        assert audit["source_revision"] == 5
        assert audit["target_revision"] == 6
        published = path.read_bytes()
    finally:
        database.close()
    reopened = Database(str(path), enable_backups=False)
    try:
        assert reopened.storage.get_state() == state
        assert reopened.tables() == []
        assert path.read_bytes() == published
    finally:
        reopened.close()
