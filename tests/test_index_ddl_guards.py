"""CREATE/DROP INDEX existence guard regressions."""

from copy import deepcopy

import pytest

from coredb import CreateIndexResult, Database, DropIndexResult
from coredb.exceptions import InvalidSQLStatementError, SQLParserError
from coredb.query_objects import CreateIndexQuery, DropIndexQuery
from coredb.sql_parser import SQLParser


def test_parser_records_index_existence_guards() -> None:
    parser = SQLParser()

    created = parser.parse(
        'CREATE INDEX IF NOT EXISTS "note index" '
        'ON "audit records" ("event note")'
    )
    dropped = parser.parse(
        'DROP INDEX IF EXISTS "note index" ON "audit records"'
    )

    assert created == CreateIndexQuery(
        "audit records",
        "note index",
        "event note",
        if_not_exists=True,
    )
    assert created.if_not_exists is True
    assert "if_not_exists=True" in repr(created)
    assert dropped == DropIndexQuery(
        "audit records", "note index", if_exists=True
    )
    assert dropped.if_exists is True
    assert "if_exists=True" in repr(dropped)

    assert parser.parse(
        "CREATE INDEX plain ON records (note)"
    ).if_not_exists is False
    assert parser.parse(
        "DROP INDEX plain ON records"
    ).if_exists is False


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE INDEX IF ix ON records (note)",
        "CREATE INDEX IF EXISTS ix ON records (note)",
        "CREATE INDEX IF NOT ix ON records (note)",
        "CREATE INDEX IF NOT EXISTS ON records (note)",
        "DROP INDEX IF ix ON records",
        "DROP INDEX IF NOT EXISTS ix ON records",
        "DROP INDEX IF EXISTS ON records",
    ],
)
def test_parser_rejects_malformed_index_guards(sql: str) -> None:
    with pytest.raises(SQLParserError):
        SQLParser().parse(sql)


def test_create_if_not_exists_exact_noop_has_no_side_effects(tmp_path) -> None:
    path = tmp_path / "create_index_guard.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int, note str)")
    db.execute("INSERT INTO records VALUES (1, 'one')")

    created = db.execute(
        "CREATE INDEX IF NOT EXISTS note_idx ON records (note)"
    )
    assert isinstance(created, CreateIndexResult)
    assert created.created is True
    db.execute("SELECT id FROM records WHERE note='one'")
    revision = db.storage.revision
    state = deepcopy(db.storage.get_state())
    cache = db.query_cache.stats()
    original_file = path.read_bytes()

    skipped = db.execute(
        "CREATE INDEX IF NOT EXISTS note_idx ON records (note)"
    )

    assert skipped == CreateIndexResult(
        "note_idx", "records", "note", created=False
    )
    assert skipped.created is False
    assert bool(skipped) is True
    assert "created=False" in repr(skipped)
    assert db.storage.get_state() == state
    assert db.storage.revision == revision
    assert path.read_bytes() == original_file
    after = db.query_cache.stats()
    assert after["schema_version"] == cache["schema_version"]
    assert after["size"] == cache["size"]
    assert db.transactions.transaction_depth() == 0

    with pytest.raises(InvalidSQLStatementError, match="already exists"):
        db.execute("CREATE INDEX note_idx ON records (note)")


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE INDEX IF NOT EXISTS note_idx ON records (id)",
        "CREATE INDEX IF NOT EXISTS other_note ON records (note)",
    ],
    ids=("same-name-different-target", "different-name-same-target"),
)
def test_create_guard_does_not_hide_conflicting_identity(
    tmp_path,
    sql: str,
) -> None:
    db = Database(str(tmp_path / "conflict.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, note str)")
    db.execute("CREATE INDEX note_idx ON records (note)")
    revision = db.storage.revision

    with pytest.raises(InvalidSQLStatementError, match="already exists"):
        db.execute(sql)

    assert db.index_names() == ["note_idx"]
    assert db.indexes("records") == ["note"]
    assert db.storage.revision == revision


def test_drop_if_exists_missing_noop_has_no_side_effects(tmp_path) -> None:
    path = tmp_path / "drop_index_guard.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int)")
    db.execute("SELECT * FROM records")
    revision = db.storage.revision
    cache = db.query_cache.stats()
    original_file = path.read_bytes()

    skipped = db.execute("DROP INDEX IF EXISTS missing_idx ON records")

    assert skipped == DropIndexResult("missing_idx", dropped=False)
    assert skipped.dropped is False
    assert bool(skipped) is True
    assert "dropped=False" in repr(skipped)
    assert db.storage.revision == revision
    assert path.read_bytes() == original_file
    after = db.query_cache.stats()
    assert after["schema_version"] == cache["schema_version"]
    assert after["size"] == cache["size"]

    with pytest.raises(InvalidSQLStatementError, match="does not exist"):
        db.execute("DROP INDEX missing_idx ON records")


def test_drop_guard_does_not_hide_wrong_table_qualifier(tmp_path) -> None:
    db = Database(str(tmp_path / "wrong_table.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, note str)")
    db.execute("CREATE TABLE other (id int)")
    db.execute("CREATE INDEX note_idx ON records (note)")
    revision = db.storage.revision

    with pytest.raises(
        InvalidSQLStatementError,
        match="belongs to table records, not other",
    ):
        db.execute("DROP INDEX IF EXISTS note_idx ON other")

    assert db.index_names() == ["note_idx"]
    assert db.indexes("records") == ["note"]
    assert db.storage.revision == revision


def test_successful_drop_if_exists_reports_change_and_reopens(tmp_path) -> None:
    path = tmp_path / "successful_index_drop.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int, note str)")
    db.execute("CREATE INDEX note_idx ON records (note)")
    revision = db.storage.revision

    dropped = db.execute("DROP INDEX IF EXISTS note_idx ON records")

    assert dropped == DropIndexResult("note_idx")
    assert dropped.dropped is True
    assert db.storage.revision == revision + 1
    assert db.index_names() == []
    assert db.indexes("records") == []
    reopened = Database(str(path), enable_backups=False)
    assert reopened.index_names() == []
    assert reopened.indexes("records") == []


def test_direct_index_guards_match_sql_semantics(tmp_path) -> None:
    db = Database(str(tmp_path / "direct_index_guards.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, note str)")

    assert db.create_index(
        "records", "note", "note_idx", if_not_exists=True
    ).created is True
    revision = db.storage.revision
    version = db.query_cache.stats()["schema_version"]
    assert db.create_index(
        "records", "note", "note_idx", if_not_exists=True
    ).created is False
    assert db.storage.revision == revision
    assert db.query_cache.stats()["schema_version"] == version

    assert db.drop_index("note_idx", if_exists=True).dropped is True
    revision = db.storage.revision
    version = db.query_cache.stats()["schema_version"]
    assert db.drop_index("note_idx", if_exists=True).dropped is False
    assert db.storage.revision == revision
    assert db.query_cache.stats()["schema_version"] == version


def test_index_guards_use_current_transaction_state_and_one_outer_commit(
    tmp_path,
) -> None:
    path = tmp_path / "transaction_index_guards.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int, note str)")
    revision = db.storage.revision

    db.begin_transaction()
    created = db.execute(
        "CREATE INDEX IF NOT EXISTS note_idx ON records (note)"
    )
    skipped_create = db.execute(
        "CREATE INDEX IF NOT EXISTS note_idx ON records (note)"
    )
    skipped_drop = db.execute(
        "DROP INDEX IF EXISTS missing_idx ON records"
    )

    assert created.created is True
    assert skipped_create.created is False
    assert skipped_drop.dropped is False
    assert db.transactions.transaction_depth() == 1
    assert db.storage.revision == revision
    assert db.index_names() == ["note_idx"]

    db.commit_transaction()
    assert db.storage.revision == revision + 1
    reopened = Database(str(path), enable_backups=False)
    assert reopened.index_names() == ["note_idx"]
    assert reopened.indexes("records") == ["note"]


def test_guarded_index_change_rolls_back_with_outer_transaction(tmp_path) -> None:
    db = Database(str(tmp_path / "index_guard_rollback.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, note str)")

    with pytest.raises(RuntimeError, match="abort guarded index DDL"):
        with db.transaction():
            result = db.execute(
                "CREATE INDEX IF NOT EXISTS note_idx ON records (note)"
            )
            assert result.created is True
            raise RuntimeError("abort guarded index DDL")

    assert db.index_names() == []
    assert db.execute(
        "DROP INDEX IF EXISTS note_idx ON records"
    ).dropped is False
