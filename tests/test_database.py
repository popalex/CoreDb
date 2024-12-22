import pytest
from coredb.database import Database
from coredb.sql_parser import SQLParser, SQLParserError, InvalidSQLStatementError, UnsupportedSQLOperationError
import os

DB_NAME = 'test_database.db'
_MAX_ROWS = 4000

@pytest.fixture
def db():
    # Initialize the database with a file
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME)
    db.execute("CREATE TABLE users (id int, name str, email str)")
    return db

def test_create_table(db):
    assert "users" in db.tables()

def test_insert_and_select(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    result = db.execute("SELECT * FROM users WHERE name='John Doe'")
    assert result == [(1, 'John Doe', 'john@example.com')]
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com'),(2, 'Jane Doe', 'jane@example.com')]

def test_batch_insert_and_select(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com'), (2, 'Jane Doe', 'jane@example.com')")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com'), (2, 'Jane Doe', 'jane@example.com')]

def test_batch_insert_with_many_rows_should_fail(db):
    with pytest.raises(InvalidSQLStatementError):
    # create an insert statement with 4000 rows
        values = ", ".join([f"({i}, 'User{i}', 'user{i}@example.com')" for i in range(1, _MAX_ROWS + 2)])
        db.execute(f"INSERT INTO users VALUES {values}")
        
def test_update(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("UPDATE users SET email='john.doe@example.com' WHERE name='John Doe'")
    result = db.execute("SELECT * FROM users WHERE name='John Doe'")
    assert result == [(1, 'John Doe', 'john.doe@example.com')]

def test_delete(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("DELETE FROM users WHERE name='John Doe'")
    result = db.execute("SELECT * FROM users WHERE name='John Doe'")
    assert result == []
    result = db.execute("SELECT * FROM users")
    assert result == [(2, 'Jane Doe', 'jane@example.com')]

def test_insert_and_load_from_file(db):
    # Insert test data
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    
    # Create new db instance pointing to same file
    new_db = Database(DB_NAME)
    
    # Query data from new instance
    result = new_db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com'), (2, 'Jane Doe', 'jane@example.com')]

def test_create_index(db):
    db.execute("CREATE INDEX ON users (email)")
    assert db.indexes("users") == ["email"]

def test_drop_table(db):
    db.execute("DROP TABLE users")
    assert "users" not in db.tables()

def test_drop_index(db):
    db.execute("CREATE INDEX ON users (email)")
    db.execute("DROP INDEX ON users (email)")
    assert db.indexes("users") == []

def test_select_parsing():
    parser = SQLParser()
    result = parser.parse("SELECT id, name FROM users WHERE email='john@example.com'")
    assert result == ("select", "users", ["id", "name"], "email='john@example.com'")

def test_create_index_parsing():
    parser = SQLParser()
    result = parser.parse("CREATE INDEX ON users (email)")
    assert result == ("create_index", "users", "email")
    
    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE INDEX users (email)")  # Missing ON
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE INDEX ON users email")  # Missing parentheses

def test_invalid_sql(db):
    with pytest.raises(InvalidSQLStatementError):
        db.execute("UPDATE TEST")

def test_invalid_create(db):
    with pytest.raises(InvalidSQLStatementError):
        db.execute("create table_type_that_does_not_exist")

def test_invalid_update(db):
    with pytest.raises(InvalidSQLStatementError):
        db.execute("UPDATE invalid_table SET email='john.doe@example.com' WHERE name='John Doe'")

def test_invalid_insert(db):
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO invalid_table VALUES (1, 'John Doe', 'john@example.com')")

def test_invalid_insert_columns_with_more_values(db):
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO users(id, name) VALUES (1, 'John Doe', 'john@example.com')")

def test_invalid_delete(db):
    with pytest.raises(InvalidSQLStatementError):
        db.execute("delete FROM invalid_table WHERE name='John Doe'")

def test_unsupported_sql_operation(db):
    with pytest.raises(UnsupportedSQLOperationError):
        db.execute("DROP TABLES users")

def test_transaction_insert_commit(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("COMMIT")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com'), (2, 'Jane Doe', 'jane@example.com')]

def test_transaction_select_outside_transaction(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com'), (2, 'Jane Doe', 'jane@example.com')]
    db.execute("ROLLBACK")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com')]

def test_transaction_update_commit(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("UPDATE users SET email='john.doe@example.com' WHERE name='John Doe'")
    db.execute("COMMIT")
    result = db.execute("SELECT * FROM users WHERE name='John Doe'")
    assert result == [(1, 'John Doe', 'john.doe@example.com')]

def test_transaction_update_rollback(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("UPDATE users SET email='john.doe@example.com' WHERE name='John Doe'")
    db.execute("ROLLBACK")
    result = db.execute("SELECT * FROM users WHERE name='John Doe'")
    assert result == [(1, 'John Doe', 'john@example.com')]

def test_transaction_insert_rollback(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("ROLLBACK")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com')]