"""Exercise the transaction contract through public operations and reopen."""

import os
import stat

import pytest

from coredb import (
    ActiveTransactionError,
    Database,
    DatabaseLockError,
    DatabaseLockTimeoutError,
    IndeterminateCommitError,
    TransactionResult,
)
from coredb.exceptions import IntegrityError, InvalidSQLStatementError
from coredb.storage.file_lock import FileLock


def _open(path):
    return Database(str(path), enable_backups=False, auto_recover=False, lock_timeout=0)


def _snapshot(db):
    tables = {}
    for table in sorted(db.tables()):
        result = db.execute(f"SELECT * FROM {table} ORDER BY id")
        tables[table] = {
            "columns": result.columns,
            "rows": result.fetchall(),
            "primary_key": db.primary_key(table),
            "indexes": sorted(db.indexes(table)),
        }
    return {"tables": tables, "index_names": sorted(db.index_names())}


def _reopened_snapshot(path):
    db = _open(path)
    try:
        return _snapshot(db)
    finally:
        db.close()


def _control(db, action, style):
    if style == "sql":
        result = db.execute("BEGIN TRANSACTION" if action == "begin" else action.upper())
    else:
        result = getattr(db, f"{action}_transaction")()
    assert isinstance(result, TransactionResult)
    assert result.action == action
    assert result.success is True
    return result.transaction_depth


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "transaction-contract.db"
    db = _open(path)
    with db.transaction():
        db.execute("CREATE TABLE records (id int PRIMARY KEY, label str UNIQUE)")
        db.execute("INSERT INTO records VALUES (1, 'original'), (2, 'second')")
        db.execute("CREATE TABLE obsolete (id int)")
    yield path, db
    db.close()


@pytest.mark.parametrize("style", ["sql", "direct"])
@pytest.mark.parametrize("outcome", ["commit", "rollback"])
def test_outer_transaction_publishes_data_and_schema_together(database, style, outcome):
    path, db = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()
    assert _control(db, "begin", style) == 1
    db.execute("UPDATE records SET label = 'updated' WHERE id = 1")
    db.execute("DELETE FROM records WHERE id = 2")
    db.execute("CREATE TABLE staged (id int, note str)")
    db.execute("INSERT INTO staged VALUES (3, 'staged')")
    db.execute("CREATE INDEX staged_note ON staged (note)")
    db.execute("DROP TABLE obsolete")
    staged = _snapshot(db)
    assert staged != original
    assert path.read_bytes() == original_bytes

    assert _control(db, outcome, style) == 0
    expected = staged if outcome == "commit" else original
    assert _snapshot(db) == expected
    assert _reopened_snapshot(path) == expected
    if outcome == "rollback":
        assert path.read_bytes() == original_bytes


@pytest.mark.parametrize("style", ["sql", "direct"])
@pytest.mark.parametrize("inner_outcome", ["commit", "rollback"])
@pytest.mark.parametrize("outer_outcome", ["commit", "rollback"])
def test_nested_savepoint_only_publishes_at_outer_commit(
    database, style, inner_outcome, outer_outcome
):
    path, db = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()
    assert _control(db, "begin", style) == 1
    db.execute("INSERT INTO records VALUES (3, 'outer')")
    outer = _snapshot(db)
    assert _control(db, "begin", style) == 2
    db.execute("DELETE FROM records WHERE id = 1")
    db.execute("DROP TABLE obsolete")
    db.execute("CREATE TABLE nested (id int)")
    db.execute("CREATE INDEX nested_id ON nested (id)")
    nested = _snapshot(db)

    assert _control(db, inner_outcome, style) == 1
    merged = nested if inner_outcome == "commit" else outer
    assert _snapshot(db) == merged
    with pytest.raises(ActiveTransactionError) as pending:
        db.close()
    assert pending.value.transaction_depth == 1
    assert path.read_bytes() == original_bytes

    assert _control(db, outer_outcome, style) == 0
    expected = merged if outer_outcome == "commit" else original
    assert _snapshot(db) == expected
    assert _reopened_snapshot(path) == expected


_FAILED_STATEMENTS = [
    pytest.param(
        "INSERT INTO records VALUES (4, 'partial'), (1, 'duplicate')",
        IntegrityError, id="partial-batch",
    ),
    pytest.param("UPDATE records SET label = 'duplicate'", IntegrityError,
                 id="whole-table-unique"),
    pytest.param("CREATE INDEX bad_index ON records (missing)",
                 InvalidSQLStatementError, id="invalid-ddl"),
]


@pytest.mark.parametrize("statement,error", _FAILED_STATEMENTS)
def test_failed_autocommit_statement_preserves_previous_commits(database, statement, error):
    path, db = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()
    with pytest.raises(error):
        db.execute(statement)
    assert _snapshot(db) == original
    assert path.read_bytes() == original_bytes
    db.close()
    assert _reopened_snapshot(path) == original

    db.execute("INSERT INTO records VALUES (3, 'after-failure')")
    assert _reopened_snapshot(path) == _snapshot(db)
    assert db.execute("SELECT id FROM records ORDER BY id").fetchall() == [(1,), (2,), (3,)]


@pytest.mark.parametrize("style", ["sql", "direct"])
@pytest.mark.parametrize("statement,error", _FAILED_STATEMENTS)
def test_caught_statement_failure_preserves_outer_work(database, style, statement, error):
    path, db = database
    original_bytes = path.read_bytes()
    assert _control(db, "begin", style) == 1
    db.execute("INSERT INTO records VALUES (3, 'before-failure')")
    before_failure = _snapshot(db)
    with pytest.raises(error):
        db.execute(statement)
    assert _snapshot(db) == before_failure
    with pytest.raises(ActiveTransactionError) as pending:
        db.close()
    assert pending.value.transaction_depth == 1
    assert path.read_bytes() == original_bytes

    db.execute("INSERT INTO records VALUES (5, 'after-failure')")
    assert _control(db, "commit", style) == 0
    assert _reopened_snapshot(path) == _snapshot(db)
    assert db.execute("SELECT id FROM records ORDER BY id").fetchall() == [
        (1,), (2,), (3,), (5,),
    ]


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
def test_context_body_failure_rolls_back_data_and_ddl(database, error):
    path, db = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()
    with pytest.raises(error, match="abort scope"):
        with db.transaction() as active:
            assert active is db
            db.execute("DROP TABLE obsolete")
            with db.transaction():
                db.execute("CREATE TABLE nested (id int)")
                db.execute("INSERT INTO records VALUES (3, 'nested')")
            raise error("abort scope")
    db.close()
    assert path.read_bytes() == original_bytes
    assert _snapshot(db) == original
    assert _reopened_snapshot(path) == original


def test_caught_nested_context_failure_preserves_parent_scope(database):
    path, db = database
    original_bytes = path.read_bytes()
    with db.transaction():
        db.execute("INSERT INTO records VALUES (3, 'outer')")
        outer = _snapshot(db)
        with pytest.raises(ValueError, match="abort inner"):
            with db.transaction():
                db.execute("DROP TABLE obsolete")
                db.execute("CREATE TABLE nested (id int)")
                db.execute("INSERT INTO records VALUES (4, 'inner')")
                raise ValueError("abort inner")
        assert _snapshot(db) == outer
        assert path.read_bytes() == original_bytes
        db.execute("INSERT INTO records VALUES (5, 'after-inner')")
    db.close()
    assert _reopened_snapshot(path) == _snapshot(db)
    assert db.execute("SELECT id FROM records ORDER BY id").fetchall() == [
        (1,), (2,), (3,), (5,),
    ]


@pytest.mark.parametrize("style", ["sql", "direct"])
@pytest.mark.parametrize("outcome", ["commit", "rollback"])
def test_read_only_scope_preserves_logical_data(database, style, outcome):
    path, db = database
    original = _snapshot(db)
    assert _control(db, "begin", style) == 1
    assert _snapshot(db) == original
    assert _control(db, outcome, style) == 0
    db.close()
    assert _snapshot(db) == original
    assert _reopened_snapshot(path) == original


def test_read_only_context_preserves_logical_data(database):
    path, db = database
    original = _snapshot(db)
    with db.transaction():
        assert _snapshot(db) == original
    db.close()
    assert _reopened_snapshot(path) == original


@pytest.mark.parametrize("style", ["sql", "direct"])
@pytest.mark.parametrize("outcome", ["commit", "rollback"])
def test_primary_key_promotion_follows_transaction_outcome(database, style, outcome):
    path, db = database
    with db.transaction():
        db.execute("CREATE TABLE promoted (id int, note str)")
        db.execute("INSERT INTO promoted VALUES (2, 'second'), (1, 'first')")
    original = _snapshot(db)
    original_bytes = path.read_bytes()
    assert db.primary_key("promoted") is None
    assert _control(db, "begin", style) == 1
    db.create_primary_key("promoted", "id")
    assert db.primary_key("promoted") == "id"
    promoted = _snapshot(db)
    assert path.read_bytes() == original_bytes

    assert _control(db, outcome, style) == 0
    expected = promoted if outcome == "commit" else original
    assert _snapshot(db) == expected
    assert _reopened_snapshot(path) == expected


@pytest.mark.parametrize("mode", ["autocommit", "manual", "context"])
@pytest.mark.parametrize("resolution", ["retry", "rollback"])
def test_prepublication_io_failure_has_a_definite_uncommitted_outcome(
    database, monkeypatch, mode, resolution
):
    path, db = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()

    def fail_replace(*args, **kwargs):
        raise OSError("replacement unavailable")

    if mode == "manual":
        db.begin_transaction()
        db.execute("INSERT INTO records VALUES (3, 'pending')")
    with monkeypatch.context() as failure:
        failure.setattr(os, "replace", fail_replace)
        with pytest.raises(OSError, match="replacement unavailable"):
            if mode == "manual":
                db.commit_transaction()
            elif mode == "context":
                with db.transaction():
                    db.execute("INSERT INTO records VALUES (3, 'pending')")
            else:
                db.execute("INSERT INTO records VALUES (3, 'pending')")
    assert path.read_bytes() == original_bytes
    if mode == "autocommit":
        db.close()
        assert _snapshot(db) == original
        if resolution == "retry":
            db.execute("INSERT INTO records VALUES (3, 'pending')")
    else:
        with pytest.raises(ActiveTransactionError) as pending:
            db.close()
        assert pending.value.transaction_depth == 1
        assert db.execute("SELECT id FROM records ORDER BY id").fetchall() == [(1,), (2,), (3,)]
        result = (db.commit_transaction() if resolution == "retry"
                  else db.rollback_transaction())
        assert result.transaction_depth == 0
    db.close()
    assert _reopened_snapshot(path) == _snapshot(db)
    assert db.execute("SELECT id FROM records ORDER BY id").fetchall() == (
        [(1,), (2,), (3,)] if resolution == "retry" else [(1,), (2,)]
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory sync contract")
@pytest.mark.parametrize("mode", ["autocommit", "manual", "context"])
def test_indeterminate_commit_disables_handle_and_requires_reopen(database, monkeypatch, mode):
    path, db = database
    fsync = os.fsync

    def fail_directory_sync(descriptor):
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise OSError("directory sync unavailable")
        return fsync(descriptor)

    with monkeypatch.context() as failure:
        failure.setattr(os, "fsync", fail_directory_sync)
        with pytest.raises(IndeterminateCommitError) as uncertain:
            if mode == "manual":
                db.begin_transaction()
                db.execute("INSERT INTO records VALUES (3, 'published')")
                db.commit_transaction()
            elif mode == "context":
                with db.transaction():
                    db.execute("INSERT INTO records VALUES (3, 'published')")
            else:
                db.execute("INSERT INTO records VALUES (3, 'published')")
    assert uncertain.value.filename == str(path)
    assert uncertain.value.attempted_revision == uncertain.value.previous_revision + 1
    assert isinstance(uncertain.value.__cause__, OSError)
    db.close()
    published = path.read_bytes()
    for operation in (
        lambda: db.execute("SELECT * FROM records"),
        lambda: db.execute("INSERT INTO records VALUES (4, 'unsafe-retry')"),
        db.begin_transaction,
        db.tables,
    ):
        with pytest.raises(IndeterminateCommitError):
            operation()
        assert path.read_bytes() == published
    reopened = _open(path)
    assert reopened.execute("SELECT id FROM records ORDER BY id").fetchall() == [(1,), (2,), (3,)]
    reopened.execute("INSERT INTO records VALUES (4, 'new-handle')")
    assert _reopened_snapshot(path) == _snapshot(reopened)
    reopened.close()


@pytest.mark.parametrize("timeout,error", [
    (0, DatabaseLockError), (0.01, DatabaseLockTimeoutError),
])
@pytest.mark.parametrize("operation", ["open", "autocommit"])
def test_lock_contention_reports_typed_failure_without_publishing(
    database, timeout, error, operation
):
    path, db = database
    original = _snapshot(db)
    original_bytes = path.read_bytes()
    writer = Database(str(path), enable_backups=False, lock_timeout=timeout)
    with FileLock(str(path), mode="exclusive", timeout=0):
        with pytest.raises(error) as blocked:
            if operation == "open":
                Database(str(path), enable_backups=False, lock_timeout=timeout)
            else:
                writer.execute("INSERT INTO records VALUES (3, 'blocked')")
        assert type(blocked.value) is error
        assert blocked.value.filename == str(path)
        if timeout:
            assert blocked.value.timeout == timeout
        assert path.read_bytes() == original_bytes
    writer.close()
    assert _snapshot(writer) == original
    assert _reopened_snapshot(path) == original
    writer.execute("INSERT INTO records VALUES (3, 'after-lock')")
    assert _reopened_snapshot(path) == _snapshot(writer)
    writer.close()
