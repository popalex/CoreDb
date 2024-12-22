import pytest
from coredb.sql_parser import SQLParser, InvalidSQLStatementError, UnsupportedSQLOperationError

@pytest.fixture
def parser():
    return SQLParser()

def test_parse_create_table(parser):
    sql = "CREATE TABLE users (id int, name str, email str)"
    result = parser.parse(sql)
    assert result == (
        "create_table",
        "users",
        [("id", int), ("name", str), ("email", str)]
    )

    sql = "CREATE TABLE users(id int, name str, email str)"
    result = parser.parse(sql)
    assert result == (
        "create_table",
        "users",
        [("id", int), ("name", str), ("email", str)]
    )

    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE TABLE users id int, name str, email str)")

def test_parse_create_index(parser):
    sql = "CREATE INDEX ON users (email)"
    result = parser.parse(sql)
    assert result == ("create_index", "users", "email")

    sql = "CREATE INDEX ON users(email)"
    result = parser.parse(sql)
    assert result == ("create_index", "users", "email")

    # Test missing parentheses
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE INDEX ON users email")

    # Test missing ON keyword
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE INDEX users (email)")

def test_parse_insert_without_columns(parser):
    sql = "INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')"
    result = parser.parse(sql)
    assert result == ("insert", "users", None, [("1", "'John Doe'", "'john@example.com'")])

    sql = "INSERT INTO users VALUES(1, 'John Doe', 'john@example.com')"
    result = parser.parse(sql)
    assert result == ("insert", "users", None, [("1", "'John Doe'", "'john@example.com'")])

def test_parse_insert_with_columns(parser):
    sql = "INSERT INTO users (id, name, email) VALUES (1, 'John Doe', 'john@example.com')"
    result = parser.parse(sql)
    assert result == (
        "insert",
        "users",
        ["id", "name", "email"],
        [("1", "'John Doe'", "'john@example.com'")]
    )

    sql = "INSERT INTO users(id, name, email) VALUES(1, 'John Doe', 'john@example.com')"
    result = parser.parse(sql)
    assert result == (
        "insert",
        "users",
        ["id", "name", "email"],
        [("1", "'John Doe'", "'john@example.com'")]
    )

    sql = "INSERT INTO users(id, name) VALUES(1, 'John Doe', 'john@example.com')"
    result = parser.parse(sql)
    assert result == (
        "insert",
        "users",
        ["id", "name"],
        [("1", "'John Doe'", "'john@example.com'")]
    )

def test_parse_insert_multiple_values(parser):
    sql = "INSERT INTO users(id, name) VALUES(1, 'John Doe', 'john@example.com'), (2, 'Jane Doe', 'jane@example.com')"
    result = parser.parse(sql)
    assert result == (
        "insert",
        "users",
        ["id", "name"],
        [("1", "'John Doe'", "'john@example.com'"), ("2", "'Jane Doe'", "'jane@example.com'")]
    )

def test_parse_insert_invalid(parser):
    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("INSERT users VALUES (1, 'John Doe', 'john@example.com')")

def test_parse_select(parser):
    sql = "SELECT * FROM users"
    result = parser.parse(sql)
    assert result == ("select","users", ["*"] , None)

    sql = "SELECT id, name FROM users"
    result = parser.parse(sql)
    assert result == ("select", "users", ["id", "name"],  None)

    sql = "SELECT id, name FROM users WHERE email='john@example.com'"
    result = parser.parse(sql)
    assert result == ("select", "users", ["id", "name"], "email='john@example.com'")

    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("SELECT id name FROMS users")

def test_parse_update(parser):
    sql = "UPDATE users SET name='John Doe', email='john@example.com' WHERE id=1"
    result = parser.parse(sql)
    assert result == (
        "update",
        "users",
        {'name': 'John Doe', 'email': 'john@example.com'},
        "id=1"
    )

    sql = "UPDATE users SET name='Jane Doe'"
    result = parser.parse(sql)
    assert result == (
        "update",
        "users",
        {'name': 'Jane Doe'},
        None
    )

    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("UPDATE users name='John Doe' WHERE id=1")

def test_parse_delete(parser):
    sql = "DELETE FROM users WHERE id=1"
    result = parser.parse(sql)
    assert result == ("delete", "users", "id=1")

    sql = "DELETE FROM users"
    result = parser.parse(sql)
    assert result == ("delete", "users", None)

    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("DELETE users WHERE id=1")

def test_invalid_command(parser):
    with pytest.raises(UnsupportedSQLOperationError):
        parser.parse("DROP TABLES users")

    with pytest.raises(UnsupportedSQLOperationError):
        parser.parse("ALTER TABLE users ADD COLUMN age int")

def test_edge_cases(parser):
    # Extra spaces
    sql = "  INSERT INTO users   VALUES ( 1 , 'John' , 'john@example.com' )  "
    result = parser.parse(sql)
    assert result == ("insert", "users", None, [("1", "'John'", "'john@example.com'")])

    sql = "SELECT    *    FROM   users   WHERE   id = 1  "
    result = parser.parse(sql)
    assert result == ("select", "users", ["*"],  "id = 1")

    # Mixed case commands
    sql = "SeLeCt * fRoM users"
    result = parser.parse(sql)
    assert result == ("select", "users", ["*"],  None)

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
    assert result == ("drop_table", "users", None)

def test_drop_index(parser):
    sql = "DROP INDEX ON users (email)"
    result = parser.parse(sql)
    assert result == ("drop_index", "users", "email")

    sql = "DROP INDEX ON users(email)"
    result = parser.parse(sql)
    assert result == ("drop_index", "users", "email")

def test_transaction_commit(parser):
    sql = "COMMIT"
    result = parser.parse(sql)
    assert result == ("commit",)

def test_transaction_rollback(parser):
    sql = "ROLLBACK"
    result = parser.parse(sql)
    assert result == ("rollback",)

def test_transaction_begin(parser):
    sql = "BEGIN TRANSACTION"
    result = parser.parse(sql)
    assert result == ("begin_transaction",)

def test_invalid_transaction(parser):
    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("BEGIN")