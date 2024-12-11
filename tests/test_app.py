import pytest
from coredb.database import Database
from coredb.sql_parser import SQLParserError, InvalidSQLStatementError, UnsupportedSQLOperationError
import os

@pytest.fixture
def db():
    # Initialize the database with a file
    if os.path.exists('test_database.json'):
        os.remove('test_database.json')
    db = Database('test_database.json')
    db.execute("CREATE TABLE users (id int, name str, email str)")
    return db

def test_create_table(db):
    assert "users" in db.tables

def test_insert_and_select(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    result = db.execute("SELECT * FROM users WHERE name='John Doe'")
    assert result == [(1, 'John Doe', 'john@example.com')]
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com'),(2, 'Jane Doe', 'jane@example.com')]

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

def test_invalid_sql(db):
    with pytest.raises(InvalidSQLStatementError):
        db.execute("UPDATE TEST")
        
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
        db.execute("DROP TABLE users")