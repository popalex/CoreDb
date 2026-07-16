"""CREATE/DROP TABLE existence guard regressions."""

import pytest

from coredb import CreateTableResult, Database, DropTableResult
from coredb.exceptions import InvalidSQLStatementError, SQLParserError
from coredb.query_objects import CreateTableQuery, DropTableQuery
from coredb.sql_parser import SQLParser


def test_parser_records_table_existence_guards() -> None:
    parser = SQLParser()

    created = parser.parse(
        'CREATE TABLE IF NOT EXISTS "audit records" ("event id" int)'
    )
    dropped = parser.parse('DROP TABLE IF EXISTS "audit records"')

    assert created == CreateTableQuery(
        "audit records",
        [("event id", int, False, False, False)],
        if_not_exists=True,
    )
    assert created.if_not_exists is True
    assert "if_not_exists=True" in repr(created)
    assert dropped == DropTableQuery("audit records", if_exists=True)
    assert dropped.if_exists is True
    assert "if_exists=True" in repr(dropped)

    assert parser.parse("CREATE TABLE plain (id int)").if_not_exists is False
    assert parser.parse("DROP TABLE plain").if_exists is False


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE IF records (id int)",
        "CREATE TABLE IF EXISTS records (id int)",
        "CREATE TABLE IF NOT records (id int)",
        "CREATE TABLE IF NOT EXISTS (id int)",
        "DROP TABLE IF records",
        "DROP TABLE IF NOT EXISTS records",
        "DROP TABLE IF EXISTS",
    ],
)
def test_parser_rejects_malformed_table_guards(sql: str) -> None:
    with pytest.raises(SQLParserError):
        SQLParser().parse(sql)


def test_create_if_not_exists_noop_preserves_state_revision_file_and_cache(
    tmp_path,
) -> None:
    path = tmp_path / "create_guard.db"
    db = Database(str(path), enable_backups=False)
    created = db.execute(
        "CREATE TABLE IF NOT EXISTS records (id int PRIMARY KEY, note str)"
    )
    assert isinstance(created, CreateTableResult)
    assert created.created is True
    assert created.columns_created == 2
    db.execute("INSERT INTO records VALUES (1, 'original')")
    db.execute("SELECT * FROM records WHERE id=1")

    revision = db.storage.revision
    cache = db.query_cache.stats()
    original_file = path.read_bytes()

    skipped = db.execute(
        "CREATE TABLE IF NOT EXISTS records (replacement float)"
    )

    assert skipped == CreateTableResult(
        "records", columns_created=0, created=False
    )
    assert skipped.created is False
    assert bool(skipped) is True
    assert "created=False" in repr(skipped)
    assert db.storage.revision == revision
    assert path.read_bytes() == original_file
    after = db.query_cache.stats()
    assert after["schema_version"] == cache["schema_version"]
    assert after["size"] == cache["size"]
    assert db.execute("SELECT * FROM records WHERE id=1") == [
        (1, "original")
    ]
    assert db.transactions.transaction_depth() == 0

    with pytest.raises(InvalidSQLStatementError, match="already exists"):
        db.execute("CREATE TABLE records (replacement float)")


def test_drop_if_exists_noop_preserves_state_revision_file_and_cache(
    tmp_path,
) -> None:
    path = tmp_path / "drop_guard.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int)")
    db.execute("SELECT * FROM records")
    revision = db.storage.revision
    cache = db.query_cache.stats()
    original_file = path.read_bytes()

    skipped = db.execute("DROP TABLE IF EXISTS missing")

    assert skipped == DropTableResult("missing", dropped=False)
    assert skipped.dropped is False
    assert bool(skipped) is True
    assert "dropped=False" in repr(skipped)
    assert db.tables() == ["records"]
    assert db.storage.revision == revision
    assert path.read_bytes() == original_file
    after = db.query_cache.stats()
    assert after["schema_version"] == cache["schema_version"]
    assert after["size"] == cache["size"]

    with pytest.raises(InvalidSQLStatementError, match="does not exist"):
        db.execute("DROP TABLE missing")


def test_successful_drop_if_exists_reports_change_and_reopens(tmp_path) -> None:
    path = tmp_path / "successful_drop.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int PRIMARY KEY, note str UNIQUE)")
    revision = db.storage.revision

    dropped = db.execute("DROP TABLE IF EXISTS records")

    assert dropped == DropTableResult("records")
    assert dropped.dropped is True
    assert db.storage.revision == revision + 1
    assert db.tables() == []
    assert db.index_names() == []
    reopened = Database(str(path), enable_backups=False)
    assert reopened.tables() == []
    assert reopened.index_names() == []


def test_direct_table_guards_match_sql_semantics(tmp_path) -> None:
    db = Database(str(tmp_path / "direct_guards.db"), enable_backups=False)
    columns = [("id", int, False, False, False)]

    assert db.create_table(
        "records", columns, if_not_exists=True
    ).created is True
    revision = db.storage.revision
    version = db.query_cache.stats()["schema_version"]
    assert db.create_table(
        "records", columns, if_not_exists=True
    ).created is False
    assert db.storage.revision == revision
    assert db.query_cache.stats()["schema_version"] == version

    assert db.drop_table("records", if_exists=True).dropped is True
    revision = db.storage.revision
    version = db.query_cache.stats()["schema_version"]
    assert db.drop_table("records", if_exists=True).dropped is False
    assert db.storage.revision == revision
    assert db.query_cache.stats()["schema_version"] == version


def test_table_guards_use_current_transaction_state_and_one_outer_commit(
    tmp_path,
) -> None:
    path = tmp_path / "transaction_guards.db"
    db = Database(str(path), enable_backups=False)
    revision = db.storage.revision

    db.begin_transaction()
    created = db.execute(
        "CREATE TABLE IF NOT EXISTS records (id int PRIMARY KEY)"
    )
    skipped_create = db.execute(
        "CREATE TABLE IF NOT EXISTS records (replacement str)"
    )
    skipped_drop = db.execute("DROP TABLE IF EXISTS missing")

    assert created.created is True
    assert skipped_create.created is False
    assert skipped_drop.dropped is False
    assert db.transactions.transaction_depth() == 1
    assert db.storage.revision == revision
    assert db.tables() == ["records"]

    db.commit_transaction()
    assert db.storage.revision == revision + 1
    reopened = Database(str(path), enable_backups=False)
    assert reopened.tables() == ["records"]


def test_guarded_table_change_rolls_back_with_outer_transaction(tmp_path) -> None:
    db = Database(str(tmp_path / "guard_rollback.db"), enable_backups=False)

    with pytest.raises(RuntimeError, match="abort guarded DDL"):
        with db.transaction():
            result = db.execute(
                "CREATE TABLE IF NOT EXISTS records (id int)"
            )
            assert result.created is True
            raise RuntimeError("abort guarded DDL")

    assert db.tables() == []
    assert db.execute("DROP TABLE IF EXISTS records").dropped is False
