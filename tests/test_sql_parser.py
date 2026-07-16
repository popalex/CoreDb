import pytest

from coredb.exceptions import (InvalidSQLStatementError, SQLParserError,
                               UnsupportedSQLOperationError)
from coredb.query_objects import (BeginTransactionQuery, ColumnDefinition,
                                  CommitTransactionQuery, CreateIndexQuery,
                                  CreateTableQuery, DeleteQuery,
                                  DropIndexQuery, DropTableQuery, InsertQuery,
                                  Query, RollbackTransactionQuery, SelectQuery,
                                  UpdateQuery)
from coredb.sql_ast import LiteralExpression, PlaceholderExpression
from coredb.sql_parser import SQLParser
from coredb.sql_predicate_parser import SQLPredicateParser


@pytest.fixture
def parser():
    return SQLParser()


def select_query(*args) -> SelectQuery:
    """Build the expected SELECT query including its derived predicate AST."""
    query = SelectQuery(*args)
    if query.where_clause:
        query.where_ast = SQLPredicateParser().parse(
            query.where_clause,
            allow_placeholders=True,
        )
    return query

def test_create_table(parser):
    sql = "CREATE TABLE users(id int, name str, email text)"
    result = parser.parse(sql)
    assert result == CreateTableQuery(
        "users",
        [("id", int, False, False, False), ("name", str, False, False, False), ("email", str, False, False, False)]
    )

    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE TABLE users id int, name str, email str)")

def test_create_table_not_null(parser):
    sql = "CREATE TABLE users(id int not null, name str null, email text not null)"
    result = parser.parse(sql)
    assert result == CreateTableQuery(
        "users",
        [("id", int, False, True, False), ("name", str, False, False, False), ("email", str, False, True, False)]
    )

def test_create_table_unique_constraint(parser):
    sql = "CREATE TABLE users(id int, name str, email text unique)"
    result = parser.parse(sql)
    assert result == CreateTableQuery(
        "users",
        [("id", int, False, False, False), ("name", str, False, False, False), ("email", str, False, False, True)]
    )

def test_create_index(parser):
    sql = "CREATE INDEX ix_email ON users (email)"
    result = parser.parse(sql)
    assert result == CreateIndexQuery("users", "ix_email", "email")

    sql = "CREATE INDEX ix_email2 ON users(email)"
    result = parser.parse(sql)
    assert result == CreateIndexQuery("users", "ix_email2", "email")

def test_create_index_invalid(parser):
    # Test invalid name
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE INDEX ON users (email)")
    # Test missing parentheses
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE INDEX ON users email")

    # Test missing ON keyword
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE INDEX users (email)")

def test_insert_without_columns_with_null(parser):
    sql = "INSERT INTO users VALUES (1, 'John Doe', NULL)"
    result = parser.parse(sql)
    assert result == InsertQuery("users", None, [(1, "John Doe", None)])

def test_insert_with_columns_with_null(parser):
    sql = "INSERT INTO users (id, name, email) VALUES (1, 'John Doe', NULL)"
    result = parser.parse(sql)
    assert result == InsertQuery(
        "users",
        ["id", "name", "email"],
        [(1, "John Doe", None)]
    )


def test_insert_without_columns(parser):
    sql = "INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')"
    result = parser.parse(sql)
    assert result == InsertQuery("users", None, [(1, "John Doe", "john@example.com")])

    sql = "INSERT INTO users VALUES(1, 'John Doe', 'john@example.com')"
    result = parser.parse(sql)
    assert result == InsertQuery("users", None, [(1, "John Doe", "john@example.com")])

def test_insert_with_columns(parser):
    sql = "INSERT INTO users (id, name, email) VALUES (1, 'John Doe', 'john@example.com')"
    result = parser.parse(sql)
    assert result == InsertQuery(
        "users",
        ["id", "name", "email"],
        [(1, "John Doe", "john@example.com")]
    )

    sql = "INSERT INTO users(id, name, email) VALUES(1, 'John Doe', 'john@example.com')"
    result = parser.parse(sql)
    assert result == InsertQuery(
        "users",
        ["id", "name", "email"],
        [(1, "John Doe", "john@example.com")]
    )

    sql = "INSERT INTO users(id, name) VALUES(1, 'John Doe', 'john@example.com')"
    result = parser.parse(sql)
    assert result == InsertQuery(
        "users",
        ["id", "name"],
        [(1, "John Doe", "john@example.com")]
    )

def test_insert_multiple_values(parser):
    sql = "INSERT INTO users(id, name) VALUES(1, 'John Doe', 'john@example.com'), (2, 'Jane Doe', 'jane@example.com')"
    result = parser.parse(sql)
    assert result == InsertQuery(
        "users",
        ["id", "name"],
        [(1, "John Doe", "john@example.com"), (2, "Jane Doe", "jane@example.com")]
    )

def test_insert_invalid(parser):
    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("INSERT users VALUES (1, 'John Doe', 'john@example.com')")


def test_insert_builds_typed_scalar_expressions(parser):
    sql = "INSERT INTO metrics VALUES (-1, +2.5, TRUE, FALSE, NULL, ?)"

    result = parser.parse(sql)

    assert result.values == [
        (
            LiteralExpression(-1),
            LiteralExpression(2.5),
            LiteralExpression(True),
            LiteralExpression(False),
            LiteralExpression(None),
            PlaceholderExpression(0, -1),
        )
    ]
    assert result.values[0][0].source_position == sql.index("-1")
    assert result.values[0][-1].source_position == sql.index("?")
    with pytest.raises(
        InvalidSQLStatementError,
        match="Parameter placeholder 1 is not bound",
    ):
        result.literal_values()


def test_insert_preserves_complex_quoted_literals(parser):
    sql = (
        "INSERT INTO notes VALUES "
        "(1, 'Doe, Jane', 'a = (b)', 'a   b', 'It''s fine')"
    )

    result = parser.parse(sql)

    assert result.literal_values() == [
        (1, "Doe, Jane", "a = (b)", "a   b", "It's fine")
    ]


def test_insert_accepts_quoted_table_and_column_identifiers(parser):
    result = parser.parse(
        'INSERT INTO "user data" ("record id", "display""name") '
        "VALUES (1, 'Jane')"
    )

    assert result.table == "user data"
    assert result.columns == ["record id", 'display"name']
    assert result.literal_values() == [(1, "Jane")]


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO users VALUES ()",
        "INSERT INTO users () VALUES (1)",
        "INSERT INTO users VALUES (1,)",
        "INSERT INTO users VALUES (,1)",
        "INSERT INTO users VALUES (1) (2)",
        "INSERT INTO users VALUES (1),",
        "INSERT INTO users VALUES (name)",
        "INSERT INTO users VALUES (-'name')",
        "INSERT INTO users VALUES (1) trailing",
        "INSERT INTO users VALUES (1); SELECT 1",
        "INSERT INTO users VALUES (1);;",
    ],
)
def test_insert_rejects_malformed_or_trailing_input(parser, sql):
    with pytest.raises(InvalidSQLStatementError):
        parser.parse(sql)


def test_insert_cache_does_not_alias_literal_whitespace(parser):
    compact = parser.parse("INSERT INTO notes VALUES ('a b')")
    misses_after_first = parser.cache_stats()["misses"]
    spaced = parser.parse("INSERT INTO notes VALUES ('a   b')")

    assert parser.cache_stats()["misses"] == misses_after_first + 1
    assert compact.literal_values() == [("a b",)]
    assert spaced.literal_values() == [("a   b",)]

def test_select(parser):
    sql = "SELECT * FROM users"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"] , None, None, None, None)

    sql = "SELECT id, name FROM users"
    result = parser.parse(sql)
    assert result == select_query("users", ["id", "name"],  None, None, None, None)

    sql = "SELECT id, name FROM users WHERE email='john@example.com'"
    result = parser.parse(sql)
    assert result == select_query("users", ["id", "name"], None, None, None, "email='john@example.com'")

    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("SELECT id name FROMS users")

def test_update(parser):
    sql = "UPDATE users SET name='John Doe', email='john@example.com' WHERE id=1"
    result = parser.parse(sql)
    assert result == UpdateQuery(
        "users",
        {'name': 'John Doe', 'email': 'john@example.com'},
        "id=1"
    )

    sql = "UPDATE users SET name='Jane Doe'"
    result = parser.parse(sql)
    assert result == UpdateQuery(
        "users",
        {'name': 'Jane Doe'},
        None
    )

    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("UPDATE users name='John Doe' WHERE id=1")

def test_update_with_null(parser):
    sql = "UPDATE users SET name=NULL, email='john@example.com' WHERE id=1"
    result = parser.parse(sql)
    assert result == UpdateQuery(
        "users",
        {'name': None, 'email': 'john@example.com'},
        "id=1"
    )


def test_update_preserves_complex_assignment_literals(parser):
    result = parser.parse(
        "UPDATE notes SET title='Doe, Jane', body='a = (b)   and it''s valid' "
        "WHERE id=1"
    )

    assert result.literal_set_clause() == {
        "title": "Doe, Jane",
        "body": "a = (b)   and it's valid",
    }
    assert result.where_clause == "id=1"


def test_update_builds_ordered_placeholder_assignments(parser):
    result = parser.parse(
        "UPDATE notes SET title=?, body='fixed', score=? WHERE id=1"
    )

    assert isinstance(result.set_clause["title"], PlaceholderExpression)
    assert result.set_clause["title"].index == 0
    assert isinstance(result.set_clause["body"], LiteralExpression)
    assert isinstance(result.set_clause["score"], PlaceholderExpression)
    assert result.set_clause["score"].index == 1


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE notes SET",
        "UPDATE notes SET title",
        "UPDATE notes SET title=",
        "UPDATE notes SET title='value',",
        "UPDATE notes SET = 'value'",
        "UPDATE notes SET title=unquoted",
        "UPDATE notes SET title='one', title='two'",
        "UPDATE notes SET title='value' trailing",
        "UPDATE notes SET title='value' WHERE",
        "UPDATE notes SET title='value'; SELECT 1",
    ],
)
def test_update_rejects_malformed_or_trailing_input(parser, sql):
    with pytest.raises(InvalidSQLStatementError):
        parser.parse(sql)


def test_update_preserves_where_placeholders_for_structural_binding(parser):
    query = parser.parse("UPDATE notes SET title=? WHERE id=?")

    assert isinstance(query.set_clause["title"], PlaceholderExpression)
    assert query.set_clause["title"].index == 0
    assert query.where_clause == "id=?"


def test_update_cache_does_not_alias_assignment_whitespace(parser):
    compact = parser.parse("UPDATE notes SET title='a b' WHERE id=1")
    misses_after_first = parser.cache_stats()["misses"]
    spaced = parser.parse("UPDATE notes SET title='a   b' WHERE id=1")

    assert parser.cache_stats()["misses"] == misses_after_first + 1
    assert compact.literal_set_clause() == {"title": "a b"}
    assert spaced.literal_set_clause() == {"title": "a   b"}

def test_delete(parser):
    sql = "DELETE FROM users WHERE id=1"
    result = parser.parse(sql)
    assert result.table == "users"
    assert result.where_clause == "id=1"
    assert result.where_ast == {"op": "=", "left": "id", "right": 1}

    sql = "DELETE FROM users"
    result = parser.parse(sql)
    assert result == DeleteQuery("users", None)

    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("DELETE users WHERE id=1")

def test_delete_with_null(parser):
    sql = "DELETE FROM users WHERE name=NULL"
    result = parser.parse(sql)
    assert result.table == "users"
    assert result.where_clause == "name=NULL"
    assert result.where_ast == {"op": "=", "left": "name", "right": None}


def test_delete_token_parser_preserves_structure_and_literals(parser):
    query = parser.parse(
        'DELETE FROM "audit records" WHERE "event note"=\'a   b\' AND id=?;'
    )

    assert query.table == "audit records"
    assert query.where_clause == '"event note"=\'a   b\' AND id=?'
    assert query.where_ast["left"] == {
        "op": "=",
        "left": "event note",
        "right": "a   b",
    }
    assert isinstance(query.where_ast["right"]["right"], PlaceholderExpression)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE records WHERE id=1",
        "DELETE FROM",
        "DELETE FROM records WHERE",
        "DELETE FROM records trailing",
        "DELETE FROM records WHERE id=1 trailing",
        "DELETE FROM records; DELETE FROM records",
    ],
)
def test_delete_token_parser_rejects_malformed_or_trailing_input(parser, sql):
    with pytest.raises(SQLParserError):
        parser.parse(sql)


def test_delete_cache_does_not_alias_literal_whitespace(parser):
    compact = parser.parse("DELETE FROM records WHERE note='a b'")
    misses_after_first = parser.cache_stats()["misses"]
    spaced = parser.parse("DELETE FROM records WHERE note='a   b'")

    assert parser.cache_stats()["misses"] == misses_after_first + 1
    assert compact.where_ast["right"] == "a b"
    assert spaced.where_ast["right"] == "a   b"

def test_invalid_command(parser):
    with pytest.raises(UnsupportedSQLOperationError):
        parser.parse("DROP TABLES users")

    with pytest.raises(UnsupportedSQLOperationError):
        parser.parse("ALTER TABLE users ADD COLUMN age int")

def test_edge_cases(parser):
    # Extra spaces
    sql = "  INSERT INTO users   VALUES ( 1 , 'John' , 'john@example.com' )  "
    result = parser.parse(sql)
    assert result == InsertQuery("users", None, [(1, "John", "john@example.com")])

    sql = "SELECT    *    FROM   users   WHERE   id = 1  "
    result = parser.parse(sql)
    assert result == select_query("users", ["*"], None, None, None, "id = 1")

    # Mixed case commands
    sql = "SeLeCt * fRoM users"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"],  None, None, None, None)

def test_unsupported_operations(parser):
    # Unsupported operation
    with pytest.raises(UnsupportedSQLOperationError):
        parser.parse("UNKNOWN COMMAND")

def test_missing_components(parser):
    # Missing components
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("SELECT")

def test_drop_table(parser):
    sql = "DROP TABLE users"
    result = parser.parse(sql)
    assert result == DropTableQuery("users",)

def test_drop_index(parser):
    sql = "DROP INDEX ix_email ON users"
    result = parser.parse(sql)
    assert result == DropIndexQuery("users", "ix_email")

def test_drop_index_invalid(parser):
    # Test invalid name
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("DROP INDEX ON users (email)")

    # Test missing parentheses
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("DROP INDEX ON users email")

    # Test missing ON keyword
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("DROP INDEX users (email)")

def test_transaction_commit(parser):
    sql = "COMMIT"
    result = parser.parse(sql)
    assert result == CommitTransactionQuery()

def test_transaction_rollback(parser):
    sql = "ROLLBACK"
    result = parser.parse(sql)
    assert result == RollbackTransactionQuery()

def test_transaction_begin(parser):
    sql = "BEGIN TRANSACTION"
    result = parser.parse(sql)
    assert result == BeginTransactionQuery()

def test_invalid_transaction(parser):
    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("BEGIN")

def test_select_all(parser):
    sql = "SELECT * FROM users"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"], None, None, None, None)

def test_select_with_multiple_where(parser):
    sql = "SELECT * FROM users WHERE name='John' AND age>25"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"],  None, None, None, "name='John' AND age>25")

def test_update_multiple_sets(parser):
    sql = "UPDATE users SET name='John', email='new@example.com' WHERE id=1"
    result = parser.parse(sql)
    assert result == UpdateQuery("users", {"name": 'John', "email": 'new@example.com'}, "id=1")

def test_delete_with_complex_where(parser):
    sql = "DELETE FROM users WHERE age>25 AND status='active'"
    result = parser.parse(sql)
    assert result.table == "users"
    assert result.where_clause == "age>25 AND status='active'"
    assert result.where_ast["op"] == "AND"
    assert result.where_ast["left"] == {
        "op": ">",
        "left": "age",
        "right": 25,
    }
    assert result.where_ast["right"] == {
        "op": "=",
        "left": "status",
        "right": "active",
    }


def test_create_table_with_primary_key(parser):
    sql = "CREATE TABLE products (id int PRIMARY KEY, name str)"
    result = parser.parse(sql)
    assert result == CreateTableQuery("products", [("id", int, True, False, False), ("name", str, False, False, False)])

def test_create_table_with_multiple_primary_keys(parser):
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE TABLE products (id int PRIMARY KEY, name str PRIMARY KEY)")

def test_create_table_unique(parser):
    sql = "CREATE TABLE products (id int UNIQUE, name str)"
    result = parser.parse(sql)
    assert result == CreateTableQuery("products", [("id", int, False, False, True), ("name", str, False, False, False)])

def test_invalid_column_definition(parser):
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE TABLE test (id invalid_type)")

def test_invalid_where_clause(parser):
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("SELECT * FROM users WHERE")

def test_case_insensitivity(parser):
    sql = "select * FROM users WHERE name='John'"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"], None, None, None, "name='John'")

def test_select_with_inner_join(parser):
    sql = "SELECT users.id, orders.id FROM users INNER JOIN orders ON users.id = orders.user_id WHERE users.name='John'"
    result = parser.parse(sql)
    assert result == select_query("users", ["users.id", "orders.id"], "inner", "orders", "users.id = orders.user_id", "users.name='John'")

def test_select_with_left_join(parser):
    sql = "SELECT users.id, orders.id FROM users LEFT JOIN orders ON users.id = orders.user_id WHERE users.name='John'"
    result = parser.parse(sql)
    assert result == select_query("users", ["users.id", "orders.id"], "left", "orders", "users.id = orders.user_id", "users.name='John'")

def test_select_with_right_join(parser):
    sql = "SELECT users.id, orders.id FROM users RIGHT JOIN orders ON users.id = orders.user_id WHERE users.name='John'"
    result = parser.parse(sql)
    assert result == select_query("users", ["users.id", "orders.id"], "right", "orders", "users.id = orders.user_id", "users.name='John'")

def test_select_with_default_inner_join(parser):
    sql = "SELECT users.id, orders.id FROM users JOIN orders ON users.id = orders.user_id WHERE users.name='John'"
    result = parser.parse(sql)
    assert result == select_query("users", ["users.id", "orders.id"], "inner", "orders", "users.id = orders.user_id", "users.name='John'")

def test_select_with_cross_join(parser):
    sql = "SELECT users.id, orders.id FROM users CROSS JOIN orders WHERE users.name='John'"
    result = parser.parse(sql)
    assert result == select_query("users", ["users.id", "orders.id"], "cross", "orders", None, "users.name='John'")

def test_select_with_cross_join_simple(parser):
    sql = "SELECT users.id, orders.id FROM users CROSS JOIN orders"
    result = parser.parse(sql)
    assert result == select_query("users", ["users.id", "orders.id"], "cross", "orders", None, None)

# ========== ORDER BY Parser Tests ==========

def test_select_with_order_by_asc(parser):
    sql = "SELECT id, name FROM users ORDER BY id ASC"
    result = parser.parse(sql)
    assert result == select_query("users", ["id", "name"], None, None, None, None, "id", "ASC")

def test_select_with_order_by_desc(parser):
    sql = "SELECT id, name FROM users ORDER BY name DESC"
    result = parser.parse(sql)
    assert result == select_query("users", ["id", "name"], None, None, None, None, "name", "DESC")

def test_select_with_order_by_default(parser):
    """Test ORDER BY defaults to ASC when no direction specified."""
    sql = "SELECT id, name FROM users ORDER BY id"
    result = parser.parse(sql)
    assert result == select_query("users", ["id", "name"], None, None, None, None, "id", "ASC")

def test_select_with_order_by_and_where(parser):
    sql = "SELECT id, name FROM users WHERE id=5 ORDER BY name DESC"
    result = parser.parse(sql)
    assert result == select_query("users", ["id", "name"], None, None, None, "id=5", "name", "DESC")

def test_select_with_order_by_all_columns(parser):
    sql = "SELECT * FROM users ORDER BY name ASC"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"], None, None, None, None, "name", "ASC")

def test_select_with_join_and_order_by(parser):
    sql = "SELECT users.id, orders.id FROM users INNER JOIN orders ON users.id = orders.user_id ORDER BY users.id DESC"
    result = parser.parse(sql)
    assert result == select_query("users", ["users.id", "orders.id"], "inner", "orders", "users.id = orders.user_id", None, "users.id", "DESC")

def test_select_with_join_where_and_order_by(parser):
    sql = "SELECT users.id, orders.total FROM users LEFT JOIN orders ON users.id = orders.user_id WHERE users.name='John' ORDER BY orders.total ASC"
    result = parser.parse(sql)
    assert result == select_query("users", ["users.id", "orders.total"], "left", "orders", "users.id = orders.user_id", "users.name='John'", "orders.total", "ASC")

# LIMIT and OFFSET parser tests
def test_select_with_limit(parser):
    """Test parsing SELECT with LIMIT."""
    sql = "SELECT * FROM users LIMIT 10"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"], None, None, None, None, None, "ASC", 10, None)

def test_select_with_offset(parser):
    """Test parsing SELECT with OFFSET."""
    sql = "SELECT * FROM users OFFSET 5"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"], None, None, None, None, None, "ASC", None, 5)

def test_select_with_limit_and_offset(parser):
    """Test parsing SELECT with both LIMIT and OFFSET."""
    sql = "SELECT id, name FROM users LIMIT 10 OFFSET 20"
    result = parser.parse(sql)
    assert result == select_query("users", ["id", "name"], None, None, None, None, None, "ASC", 10, 20)

def test_select_with_where_and_limit(parser):
    """Test parsing SELECT with WHERE and LIMIT."""
    sql = "SELECT * FROM users WHERE name='John' LIMIT 5"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"], None, None, None, "name='John'", None, "ASC", 5, None)

def test_select_with_order_by_and_limit(parser):
    """Test parsing SELECT with ORDER BY and LIMIT."""
    sql = "SELECT * FROM users ORDER BY id DESC LIMIT 3"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"], None, None, None, None, "id", "DESC", 3, None)

def test_select_with_order_by_limit_and_offset(parser):
    """Test parsing SELECT with ORDER BY, LIMIT, and OFFSET."""
    sql = "SELECT id, name FROM users ORDER BY name ASC LIMIT 5 OFFSET 10"
    result = parser.parse(sql)
    assert result == select_query("users", ["id", "name"], None, None, None, None, "name", "ASC", 5, 10)

def test_select_with_where_order_by_limit_offset(parser):
    """Test parsing SELECT with WHERE, ORDER BY, LIMIT, and OFFSET."""
    sql = "SELECT * FROM users WHERE id=5 ORDER BY name DESC LIMIT 2 OFFSET 1"
    result = parser.parse(sql)
    assert result == select_query("users", ["*"], None, None, None, "id=5", "name", "DESC", 2, 1)

def test_select_with_join_and_limit(parser):
    """Test parsing SELECT with JOIN and LIMIT."""
    sql = "SELECT users.id, orders.id FROM users INNER JOIN orders ON users.id = orders.user_id LIMIT 10"
    result = parser.parse(sql)
    assert result == select_query("users", ["users.id", "orders.id"], "inner", "orders", "users.id = orders.user_id", None, None, "ASC", 10, None)

def test_select_with_all_clauses(parser):
    """Test parsing SELECT with JOIN, WHERE, ORDER BY, LIMIT, and OFFSET."""
    sql = "SELECT users.id, orders.total FROM users LEFT JOIN orders ON users.id = orders.user_id WHERE users.name='John' ORDER BY orders.total ASC LIMIT 5 OFFSET 2"
    result = parser.parse(sql)
    assert result == select_query("users", ["users.id", "orders.total"], "left", "orders", "users.id = orders.user_id", "users.name='John'", "orders.total", "ASC", 5, 2)
