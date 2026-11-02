"""Keep public transaction controls inside their managed scope."""

import os
from contextlib import ExitStack, contextmanager

import pytest

from coredb import (
    ActiveTransactionError,
    Database,
    DatabaseLockError,
    TransactionScopeError,
)


def _open(path):
    return Database(str(path), enable_backups=False, lock_timeout=0)


def _snapshot(db):
    tables = {}
    for name in sorted(db.tables()):
        result = db.execute(f"SELECT * FROM {name} ORDER BY id")
        tables[name] = (
            result.columns, result.fetchall(), db.primary_key(name),
            sorted(db.indexes(name)),
        )
    return tables, sorted(db.index_names())


def _control(db, action, style):
    if style == "sql":
        return db.execute("BEGIN TRANSACTION" if action == "begin" else action.upper())
    return getattr(db, f"{action}_transaction")()


def _assert_active(db, reader, depth):
    with pytest.raises(ActiveTransactionError) as caught:
        db.close()
    assert caught.value.transaction_depth == depth
    with pytest.raises(DatabaseLockError):
        reader.execute("SELECT * FROM records")


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "managed-scopes.db"
    db = _open(path)
    with db.transaction():
        db.execute("CREATE TABLE records (id int PRIMARY KEY, note str)")
        db.execute("INSERT INTO records VALUES (1, 'original')")
    reader = _open(path)
    yield path, db, reader
    while db.transactions.transaction_depth():
        db.rollback_transaction()
    db.close()
    reader.close()


@pytest.mark.parametrize("action", ["begin", "commit", "rollback"])
@pytest.mark.parametrize("style", ["sql", "direct"])
@pytest.mark.parametrize("depth", [1, 2])
@pytest.mark.parametrize("handling", ["caught", "escaping"])
def test_manual_controls_cannot_change_managed_scope(
    database, action, style, depth, handling
):
    path, db, reader = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()
    revision = db.storage.revision

    def run_scope():
        with ExitStack() as scopes:
            for _ in range(depth):
                scopes.enter_context(db.transaction())
            db.execute("INSERT INTO records VALUES (2, 'pending')")
            db.execute("CREATE TABLE staged (id int, note str)")
            db.execute("CREATE INDEX staged_note ON staged (note)")
            staged = _snapshot(db)
            if handling == "escaping":
                _control(db, action, style)
                pytest.fail("manual control did not reject the managed scope")
            with pytest.raises(TransactionScopeError) as caught:
                _control(db, action, style)
            assert caught.value.action == action
            assert caught.value.transaction_depth == depth
            assert db.transactions.transaction_depth() == depth
            assert _snapshot(db) == staged
            assert db.storage.revision == revision
            assert path.read_bytes() == original_bytes
            _assert_active(db, reader, depth)
            db.execute("INSERT INTO records VALUES (3, 'continued')")

    if handling == "escaping":
        with pytest.raises(TransactionScopeError) as caught:
            run_scope()
        assert caught.value.action == action
        assert caught.value.transaction_depth == depth
        assert _snapshot(db) == original
        assert path.read_bytes() == original_bytes
        assert db.storage.revision == revision
    else:
        run_scope()
        assert db.execute("SELECT * FROM records ORDER BY id") == [
            (1, "original"), (2, "pending"), (3, "continued"),
        ]
        assert "staged" in db.tables()
        assert db.storage.revision == revision + 1
    assert db.transactions.transaction_depth() == 0
    db.close()
    assert _snapshot(reader) == _snapshot(db)
    with _reopen(path) as reopened:
        assert _snapshot(reopened) == _snapshot(db)


@contextmanager
def _reopen(path):
    db = _open(path)
    try:
        yield db
    finally:
        db.close()


def test_caught_inner_scope_error_leaves_outer_work_active(database):
    path, db, reader = database
    original_bytes = path.read_bytes()
    with db.transaction():
        db.execute("INSERT INTO records VALUES (2, 'outer')")
        with pytest.raises(TransactionScopeError):
            with db.transaction():
                db.execute("INSERT INTO records VALUES (3, 'inner')")
                db.execute("CREATE TABLE discarded (id int)")
                db.execute("COMMIT")
        assert db.execute("SELECT * FROM records ORDER BY id") == [
            (1, "original"), (2, "outer"),
        ]
        assert "discarded" not in db.tables()
        assert path.read_bytes() == original_bytes
        _assert_active(db, reader, 1)
        db.execute("INSERT INTO records VALUES (4, 'after')")
    assert reader.execute("SELECT id FROM records ORDER BY id") == [(1,), (2,), (4,)]


@pytest.mark.parametrize("outcome", ["commit", "rollback"])
def test_managed_context_preserves_manual_parent(database, outcome):
    path, db, reader = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()
    db.begin_transaction()
    db.execute("INSERT INTO records VALUES (2, 'manual parent')")
    with db.transaction():
        db.execute("CREATE TABLE staged (id int)")
        with db.transaction():
            db.execute("INSERT INTO records VALUES (3, 'managed child')")
    staged = _snapshot(db)
    assert db.transactions.transaction_depth() == 1
    assert path.read_bytes() == original_bytes
    _assert_active(db, reader, 1)
    _control(db, outcome, "direct")
    assert _snapshot(reader) == (staged if outcome == "commit" else original)
    if outcome == "rollback":
        assert path.read_bytes() == original_bytes


@pytest.mark.parametrize("resolution", ["commit", "rollback"])
@pytest.mark.parametrize("style", ["sql", "direct"])
def test_failed_final_commit_releases_scope_for_manual_resolution(
    database, monkeypatch, resolution, style
):
    path, db, reader = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()

    def fail_replace(*args, **kwargs):
        raise OSError("replacement unavailable")

    with monkeypatch.context() as failure:
        failure.setattr(os, "replace", fail_replace)
        with pytest.raises(OSError, match="replacement unavailable"):
            with db.transaction():
                db.execute("INSERT INTO records VALUES (2, 'retryable')")
                db.execute("CREATE TABLE staged (id int)")
    staged = _snapshot(db)
    assert path.read_bytes() == original_bytes
    _assert_active(db, reader, 1)
    assert _control(db, resolution, style).transaction_depth == 0
    expected = staged if resolution == "commit" else original
    assert _snapshot(reader) == expected
    with _reopen(path) as reopened:
        assert _snapshot(reopened) == expected
    if resolution == "rollback":
        assert path.read_bytes() == original_bytes
    assert _control(db, "begin", style).transaction_depth == 1
    assert _control(db, "rollback", style).transaction_depth == 0


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit])
def test_base_exception_unwinds_nested_scopes_and_releases_guard(database, error):
    path, db, reader = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()
    with pytest.raises(error, match="abort scopes"):
        with db.transaction():
            db.execute("INSERT INTO records VALUES (2, 'outer')")
            with db.transaction():
                db.execute("CREATE TABLE discarded (id int)")
                raise error("abort scopes")
    assert db.transactions.transaction_depth() == 0
    assert _snapshot(db) == original
    assert _snapshot(reader) == original
    assert path.read_bytes() == original_bytes
    db.begin_transaction()
    db.rollback_transaction()


def test_normal_exit_rejects_and_discards_extra_raw_layer(database):
    path, db, reader = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()
    with pytest.raises(TransactionScopeError) as caught:
        with db.transaction():
            db.execute("INSERT INTO records VALUES (2, 'managed')")
            db.transactions.begin_transaction()
            db.execute("CREATE TABLE raw_child (id int)")
    assert caught.value.action == "exit"
    assert caught.value.transaction_depth == 2
    assert db.transactions.transaction_depth() == 0
    assert _snapshot(reader) == original
    assert _snapshot(db) == original
    assert path.read_bytes() == original_bytes


def test_normal_exit_does_not_commit_replacement_raw_layer_or_manual_parent(database):
    path, db, reader = database
    original_bytes = path.read_bytes()
    db.begin_transaction()
    db.execute("INSERT INTO records VALUES (2, 'manual parent')")
    with pytest.raises(TransactionScopeError) as caught:
        with db.transaction():
            db.transactions.rollback_transaction()
            db.transactions.begin_transaction()
            db.execute("INSERT INTO records VALUES (3, 'replacement')")
    assert caught.value.action == "exit"
    assert caught.value.transaction_depth == 2
    assert db.transactions.transaction_depth() == 2
    assert path.read_bytes() == original_bytes
    _assert_active(db, reader, 2)
    db.rollback_transaction()
    assert db.transactions.transaction_depth() == 1
    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "original"), (2, "manual parent"),
    ]
    db.rollback_transaction()
    assert reader.execute("SELECT * FROM records") == [(1, "original")]
