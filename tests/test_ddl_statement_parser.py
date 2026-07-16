import pytest

from coredb import Database
from coredb.exceptions import SQLParserError
from coredb.query_objects import (CreateIndexQuery, CreateTableQuery,
                                  DropIndexQuery, DropTableQuery)
from coredb.sql_parser import SQLParser


def test_tokenized_create_table_parses_quoted_columns_and_constraints() -> None:
    query = SQLParser().parse(
        'CREATE TABLE "audit records" ('
        '"event id" integer PRIMARY KEY, '
        '"event note" text NOT NULL UNIQUE, '
        '"enabled" boolean NULL);'
    )

    assert query == CreateTableQuery(
        "audit records",
        [
            ("event id", int, True, False, False),
            ("event note", str, False, True, True),
            ("enabled", bool, False, False, False),
        ],
    )


def test_tokenized_index_and_drop_statements_parse_quoted_identifiers() -> None:
    parser = SQLParser()

    assert parser.parse(
        'CREATE INDEX "note index" ON "audit records" ("event note")'
    ) == CreateIndexQuery("audit records", "note index", "event note")
    assert parser.parse(
        'DROP INDEX "note index" ON "audit records"'
    ) == DropIndexQuery("audit records", "note index")
    assert parser.parse('DROP TABLE "audit records"') == DropTableQuery(
        "audit records"
    )


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE records ()",
        "CREATE TABLE records (id)",
        "CREATE TABLE records (id unknown)",
        "CREATE TABLE records (id int PRIMARY)",
        "CREATE TABLE records (id int, other int PRIMARY KEY, third int PRIMARY KEY)",
        "CREATE TABLE records (id int) trailing",
        "CREATE INDEX ix ON records (id, other)",
        "CREATE INDEX ix records (id)",
        "DROP TABLE records trailing",
        "DROP INDEX ix records",
        "DROP TABLE records; DROP TABLE records",
    ],
)
def test_tokenized_ddl_rejects_malformed_or_trailing_input(sql: str) -> None:
    with pytest.raises(SQLParserError):
        SQLParser().parse(sql)


def test_tokenized_ddl_executes_quoted_identifier_lifecycle(tmp_path) -> None:
    db = Database(
        str(tmp_path / "ddl_statement_parser.db"),
        enable_backups=False,
    )

    db.execute(
        'CREATE TABLE "audit records" ('
        '"event id" int PRIMARY KEY, "event note" str NOT NULL)'
    )
    db.execute(
        'INSERT INTO "audit records" ("event id", "event note") VALUES (?, ?)',
        (1, "created"),
    )
    db.execute(
        'CREATE INDEX "note index" ON "audit records" ("event note")'
    )

    assert db.execute(
        'SELECT "event id" FROM "audit records" WHERE "event note"=?',
        ("created",),
    ) == [(1,)]

    db.execute('DROP INDEX "note index" ON "audit records"')
    db.execute('DROP TABLE "audit records"')
    assert db.tables() == []


def test_malformed_ddl_does_not_change_schema(tmp_path) -> None:
    db = Database(
        str(tmp_path / "ddl_statement_atomicity.db"),
        enable_backups=False,
    )
    db.execute("CREATE TABLE records (id int PRIMARY KEY)")

    with pytest.raises(SQLParserError):
        db.execute("CREATE TABLE partial (id int) trailing")

    assert db.tables() == ["records"]
