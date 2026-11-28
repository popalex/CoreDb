"""Keep transaction inspection separate from live savepoint frames."""

from copy import deepcopy
import gc
from pathlib import Path
import threading
import warnings
import weakref

import pytest

from coredb import (
    ActiveTransactionError,
    Database,
    DatabaseLockError,
    DatabaseOwnershipError,
    IndeterminateCommitError,
    TransactionScopeError,
)
from coredb.exceptions import IntegrityError
from coredb.transactions import transaction_manager
from coredb.transactions.transaction_manager import TransactionManager


FRAME_FIELDS = {
    "modified_tables",
    "modified_indexes",
    "modified_index_names",
    "modified_primary_keys",
}
BASE_ROWS = [(1, "a", "yes"), (2, "b", "no")]


def _open(path):
    return Database(str(path), enable_backups=False, lock_timeout=0)


def _seed(db):
    with db.transaction():
        db.execute(
            "CREATE TABLE records (id int PRIMARY KEY, note str UNIQUE, required str NOT NULL)"
        )
        db.execute("CREATE INDEX idx_required ON records (required)")
        db.execute("INSERT INTO records VALUES (1, 'a', 'yes'), (2, 'b', 'no')")


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "stack.db"
    db = _open(path)
    _seed(db)
    reader = _open(path)
    yield path, db, reader
    db.transactions.abandon()
    db.close()
    reader.close()


def _assert_plain_tree(value):
    if isinstance(value, dict):
        assert type(value) is dict
        for child in value.values():
            _assert_plain_tree(child)
    elif isinstance(value, (list, tuple)):
        if isinstance(value, list):
            assert type(value) is list
        for child in value:
            _assert_plain_tree(child)


def _assert_excluded(db, reader, depth):
    assert db.transactions.transaction_depth() == depth
    with pytest.raises(ActiveTransactionError) as caught:
        db.close()
    assert caught.value.transaction_depth == depth
    with pytest.raises(DatabaseLockError):
        reader.execute("SELECT * FROM records")


def _stage(db):
    db.begin_transaction()
    db.execute("UPDATE records SET note='pending' WHERE id=1")
    db.execute("CREATE TABLE staged (id int, note str)")
    db.execute("INSERT INTO staged VALUES (3, 'staged')")
    db.create_primary_key("staged", "id")
    db.execute("CREATE INDEX idx_staged ON staged (note)")


def _edit(snapshot, kind):
    if kind == "clear_list":
        snapshot.clear()
    elif kind == "append_frame":
        snapshot.append({name: {} for name in FRAME_FIELDS})
    elif kind == "clear_frame":
        snapshot[0].clear()
    elif kind == "rows":
        snapshot[0]["modified_tables"]["records"]["rows"][0]["note"] = "b"
    elif kind == "schema":
        snapshot[0]["modified_tables"]["records"]["columns"][1]["unique"] = False
    elif kind == "indexes":
        snapshot[0]["modified_indexes"]["records"]["required"]["yes"].append(999)
    elif kind == "index_names":
        snapshot[0]["modified_index_names"]["idx_staged"] = ("records", "missing")
    else:
        snapshot[0]["modified_primary_keys"]["staged"] = "note"


@pytest.mark.parametrize(
    "kind",
    (
        "clear_list",
        "append_frame",
        "clear_frame",
        "rows",
        "schema",
        "indexes",
        "index_names",
        "primary_keys",
    ),
)
def test_stack_edits_cannot_change_pending_work_or_release_its_lease(database, kind):
    path, db, reader = database
    before = path.read_bytes()
    _stage(db)
    snapshot = db.transactions.transaction_stack
    _assert_plain_tree(snapshot)
    original = deepcopy(snapshot)
    assert len(snapshot) == 1
    assert set(snapshot[0]) == FRAME_FIELDS

    _edit(snapshot, kind)

    assert db.transactions.transaction_stack == original
    assert db.execute("SELECT * FROM records ORDER BY id").fetchall() == [
        (1, "pending", "yes"),
        (2, "b", "no"),
    ]
    assert db.execute("SELECT id FROM records WHERE required='yes'").fetchall() == [
        (1,)
    ]
    assert db.primary_key("staged") == "id"
    assert "idx_staged" in db.index_names()
    with pytest.raises(IntegrityError):
        db.execute("INSERT INTO records VALUES (4, 'b', 'yes')")
    assert path.read_bytes() == before
    _assert_excluded(db, reader, 1)
    db.commit_transaction()
    assert reader.execute("SELECT note FROM records WHERE id=1").fetchall() == [
        ("pending",)
    ]
    db.close()
    reopened = _open(path)
    try:
        assert reopened.execute("SELECT * FROM staged").fetchall() == [(3, "staged")]
        assert reopened.primary_key("staged") == "id"
        assert reopened.execute(
            "SELECT id FROM records WHERE required='yes'"
        ).fetchall() == [(1,)]
    finally:
        reopened.close()


@pytest.mark.parametrize("active", (False, True))
def test_stack_assignment_and_deletion_cannot_replace_control_state(database, active):
    path, db, reader = database
    if active:
        db.begin_transaction()
    before = path.read_bytes()
    snapshot = db.transactions.transaction_stack
    with pytest.raises(AttributeError):
        db.transactions.transaction_stack = []
    with pytest.raises(AttributeError):
        del db.transactions.transaction_stack
    assert db.transactions.transaction_stack == snapshot
    assert path.read_bytes() == before
    if active:
        _assert_excluded(db, reader, 1)


@pytest.mark.parametrize("commit", (False, True))
def test_retained_stack_survives_nested_scope_exit_and_later_writes(database, commit):
    path, db, _reader = database
    db.begin_transaction()
    db.execute("UPDATE records SET note='outer' WHERE id=1")
    db.begin_transaction()
    db.execute("UPDATE records SET note='inner' WHERE id=2")
    snapshot = db.transactions.transaction_stack
    expected = deepcopy(snapshot)
    db.commit_transaction()
    if commit:
        db.commit_transaction()
    else:
        db.rollback_transaction()
    db.execute("UPDATE records SET note='later' WHERE id=1")
    db.close()

    _assert_plain_tree(snapshot)
    assert snapshot == expected
    assert len(snapshot) == 2
    assert snapshot[0]["modified_tables"]["records"]["rows"][0]["note"] == "outer"
    assert snapshot[1]["modified_tables"]["records"]["rows"][1]["note"] == "inner"
    snapshot[0]["modified_tables"].clear()
    reopened = _open(path)
    try:
        assert reopened.execute(
            "SELECT id, note FROM records ORDER BY id"
        ).fetchall() == [
            (1, "later"),
            (2, "inner" if commit else "b"),
        ]
    finally:
        reopened.close()


def test_stack_edits_preserve_managed_scope_identity_and_inner_rollback(database):
    path, db, reader = database
    before = path.read_bytes()
    with db.transaction():
        db.execute("UPDATE records SET note='outer' WHERE id=1")
        snapshot = db.transactions.transaction_stack
        snapshot[0].clear()
        snapshot.clear()
        with pytest.raises(TransactionScopeError):
            db.commit_transaction()
        with pytest.raises(ValueError, match="discard child"):
            with db.transaction():
                db.execute("UPDATE records SET note='child' WHERE id=2")
                db.transactions.transaction_stack.reverse()
                raise ValueError("discard child")
        assert db.execute("SELECT id, note FROM records ORDER BY id").fetchall() == [
            (1, "outer"),
            (2, "b"),
        ]
        assert path.read_bytes() == before
        _assert_excluded(db, reader, 1)
    assert reader.execute("SELECT id, note FROM records ORDER BY id").fetchall() == [
        (1, "outer"),
        (2, "b"),
    ]


@pytest.mark.parametrize("commit", (False, True))
def test_stack_edits_cannot_complete_manual_parent_of_managed_child(database, commit):
    path, db, reader = database
    before = path.read_bytes()
    db.begin_transaction()
    db.execute("UPDATE records SET note='parent' WHERE id=1")
    with db.transaction():
        db.execute("INSERT INTO records VALUES (3, 'child', 'yes')")
        snapshot = db.transactions.transaction_stack
        snapshot[0]["modified_tables"].clear()
        snapshot.pop()
        with pytest.raises(TransactionScopeError):
            db.rollback_transaction()
    assert db.transactions.transaction_depth() == 1
    assert path.read_bytes() == before
    _assert_excluded(db, reader, 1)
    if commit:
        db.commit_transaction()
    else:
        db.rollback_transaction()
    expected = [(1, "parent", "yes"), (2, "b", "no"), (3, "child", "yes")]
    assert reader.execute("SELECT * FROM records ORDER BY id").fetchall() == (
        expected if commit else BASE_ROWS
    )
    if not commit:
        assert path.read_bytes() == before


def test_read_only_stack_inspection_leaves_empty_frames_and_file_unchanged(database):
    path, db, _reader = database
    before = path.read_bytes()
    db.begin_transaction()
    db.begin_transaction()
    assert db.execute("SELECT * FROM records ORDER BY id").fetchall() == BASE_ROWS
    snapshot = db.transactions.transaction_stack
    _assert_plain_tree(snapshot)
    assert snapshot == [{name: {} for name in FRAME_FIELDS}] * 2
    assert db.transactions._transaction_stack == snapshot
    assert path.read_bytes() == before


def test_stack_copy_failure_preserves_pending_data_and_exclusion(database, monkeypatch):
    path, db, reader = database
    before = path.read_bytes()
    _stage(db)
    expected = db.transactions.transaction_stack

    def fail_copy(*args, **kwargs):
        raise RuntimeError("inspection copy failed")

    with monkeypatch.context() as failure:
        failure.setattr(transaction_manager.copy, "deepcopy", fail_copy)
        with pytest.raises(RuntimeError, match="inspection copy failed"):
            _ = db.transactions.transaction_stack
    assert db.transactions.transaction_stack == expected
    assert db.execute("SELECT note FROM records WHERE id=1").fetchall() == [
        ("pending",)
    ]
    assert path.read_bytes() == before
    _assert_excluded(db, reader, 1)
    db.rollback_transaction()
    assert reader.execute("SELECT * FROM records ORDER BY id").fetchall() == BASE_ROWS


@pytest.mark.parametrize("mode", ("thread", "uncertain"))
def test_stack_getter_checks_handle_before_copying(database, monkeypatch, mode):
    path, db, _reader = database
    if mode == "uncertain":
        calls = []
        sync_error = OSError("directory sync failed")

        def fail_sync(directory):
            calls.append(directory)
            raise sync_error

        monkeypatch.setattr(db.storage, "_fsync_directory", fail_sync)
        with pytest.raises(IndeterminateCommitError) as caught:
            db.execute("INSERT INTO records VALUES (3, 'c', 'yes')")
        assert caught.value.__cause__ is sync_error
        assert str(sync_error) == "directory sync failed"
        assert len(calls) == 1
        assert Path(calls[0]).resolve() == path.parent.resolve()
    copied = []

    def detect_copy(*args, **kwargs):
        copied.append(True)
        raise AssertionError("copied stack before checking handle")

    with monkeypatch.context() as failure:
        failure.setattr(transaction_manager.copy, "deepcopy", detect_copy)
        if mode == "uncertain":
            with pytest.raises(IndeterminateCommitError):
                _ = db.transactions.transaction_stack
        else:
            outcomes = []

            def inspect():
                try:
                    outcomes.append(db.transactions.transaction_stack)
                except BaseException as error:
                    outcomes.append(error)

            worker = threading.Thread(target=inspect)
            worker.start()
            worker.join(timeout=5)
            assert not worker.is_alive()
            assert len(outcomes) == 1
            assert isinstance(outcomes[0], DatabaseOwnershipError)
    assert copied == []
    assert db.transactions.transaction_depth() == 0
    assert not db.transactions.is_in_transaction()
    db.close()
    assert path.exists()


def test_execution_and_finalization_never_read_the_public_stack(tmp_path, monkeypatch):
    def reject_stack(self):
        raise AssertionError("Engine requested a transaction inspection copy")

    monkeypatch.setattr(
        TransactionManager, "transaction_stack", property(reject_stack), raising=False
    )
    path = tmp_path / "private-stack.db"
    db = _open(path)
    _seed(db)
    reader = _open(path)
    try:
        with db.transaction():
            db.execute("UPDATE records SET note='committed' WHERE id=1")
            with db.transaction():
                db.execute("CREATE TABLE staged (id int)")
                db.create_primary_key("staged", "id")
                db.execute("CREATE INDEX idx_staged ON staged (id)")
                db.execute("DROP INDEX idx_staged ON staged")
                db.execute("DROP TABLE staged")
        db.begin_transaction()
        db.execute("UPDATE records SET note='discarded' WHERE id=1")
        manager = db.transactions
        reference = weakref.ref(db)
        with warnings.catch_warnings(record=True) as captured:
            warnings.simplefilter("always", ResourceWarning)
            del db
            gc.collect()
        assert reference() is None
        assert any("1 active transaction" in str(item.message) for item in captured)
        assert manager.transaction_depth() == 0
        assert reader.execute("SELECT note FROM records WHERE id=1").fetchall() == [
            ("committed",)
        ]
    finally:
        reader.close()
