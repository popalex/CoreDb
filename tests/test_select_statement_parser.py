import pytest

from coredb import Database
from coredb.exceptions import SQLParserError
from coredb.sql_ast import PlaceholderExpression
from coredb.sql_parser import SQLParser


def test_tokenized_select_builds_structural_query() -> None:
    query = SQLParser().parse(
        'SELECT "users"."id", "orders"."total" FROM "users" '
        'LEFT JOIN "orders" ON "users"."id"="orders"."user_id" '
        'WHERE "users"."name"=? ORDER BY "orders"."total" DESC '
        'LIMIT 5 OFFSET 2;'
    )

    assert query.table == "users"
    assert query.columns == ["users.id", "orders.total"]
    assert query.join_type == "left"
    assert query.join_table == "orders"
    assert query.join_condition == '"users"."id"="orders"."user_id"'
    assert query.where_clause == '"users"."name"=?'
    assert isinstance(query.where_ast["right"], PlaceholderExpression)
    assert query.order_by == "orders.total"
    assert query.order_direction == "DESC"
    assert query.limit == 5
    assert query.offset == 2


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT FROM users",
        "SELECT * users",
        "SELECT * FROM users trailing",
        "SELECT * FROM users WHERE",
        "SELECT * FROM users WHERE id=1 trailing",
        "SELECT * FROM users ORDER id",
        "SELECT * FROM users LIMIT -1",
        "SELECT * FROM users JOIN orders",
        "SELECT * FROM users CROSS JOIN orders ON users.id=orders.id",
        "SELECT * FROM users; DELETE FROM users",
    ],
)
def test_tokenized_select_rejects_malformed_or_trailing_input(sql: str) -> None:
    with pytest.raises(SQLParserError):
        SQLParser().parse(sql)


def test_select_cache_does_not_alias_literal_whitespace() -> None:
    parser = SQLParser()
    compact = parser.parse("SELECT * FROM users WHERE note='a b'")
    spaced = parser.parse("SELECT * FROM users WHERE note='a   b'")

    assert parser.cache_stats()["misses"] == 2
    assert compact.where_ast["right"] == "a b"
    assert spaced.where_ast["right"] == "a   b"


def test_tokenized_select_executes_quoted_identifiers_and_bound_predicate(
    tmp_path,
) -> None:
    db = Database(
        str(tmp_path / "select_statement_parser.db"),
        enable_backups=False,
    )
    db.execute("CREATE TABLE records (id int PRIMARY KEY, note str)")
    db.execute(
        "INSERT INTO records VALUES (?, ?), (?, ?)",
        (1, "a   b", 2, "second"),
    )

    result = db.execute(
        'SELECT "id", "note" FROM "records" WHERE "note"=? '
        'ORDER BY "id" LIMIT 1',
        ("a   b",),
    )

    assert result == [(1, "a   b")]
