import pytest

from coredb import Database
from coredb.exceptions import SQLParserError


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "delete_statement_parser.db"),
        enable_backups=False,
    )
    database.execute("CREATE TABLE records (id int PRIMARY KEY, note str)")
    database.execute(
        "INSERT INTO records VALUES (?, ?), (?, ?)",
        (1, "a b", 2, "a   b"),
    )
    return database


def test_tokenized_delete_executes_quoted_identifiers_and_exact_literals(
    db: Database,
) -> None:
    result = db.execute(
        'DELETE FROM "records" WHERE "note"=\'a   b\''
    )

    assert result.rows_affected == 1
    assert db.execute("SELECT * FROM records") == [(1, "a b")]


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM records trailing",
        "DELETE FROM records WHERE id=1 trailing",
        "DELETE FROM records; DELETE FROM records",
    ],
)
def test_malformed_delete_does_not_mutate_rows(db: Database, sql: str) -> None:
    before = db.execute("SELECT * FROM records ORDER BY id").fetchall()

    with pytest.raises(SQLParserError):
        db.execute(sql)

    assert db.execute("SELECT * FROM records ORDER BY id").fetchall() == before
