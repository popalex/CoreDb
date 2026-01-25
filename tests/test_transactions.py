import pytest
from coredb.database import Database
from coredb.exceptions import SQLParserError, InvalidSQLStatementError, UnsupportedSQLOperationError
from coredb.sql_parser import SQLParser
import os

DB_NAME = 'test_database_trans.db'

@pytest.fixture
def db():
    # Initialize the database with a file
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME)
    db.execute("CREATE TABLE users (id int, name str, email str)")
    return db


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

def test_transaction_delete_commit(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("DELETE FROM users WHERE name='John Doe'")
    db.execute("COMMIT")
    result = db.execute("SELECT * FROM users")
    assert result == [(2, 'Jane Doe', 'jane@example.com')]

def test_transaction_delete_rollback(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("DELETE FROM users WHERE name='John Doe'")
    db.execute("ROLLBACK")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com'), (2, 'Jane Doe', 'jane@example.com')]

def test_transaction_create_index_commit(db):
    db.execute("CREATE INDEX ix_email ON users (email)")
    db.execute("BEGIN TRANSACTION")
    db.execute("CREATE INDEX ix_name ON users (name)")
    db.execute("COMMIT")
    assert db.indexes("users") == ["email", "name"]
    
def test_transaction_create_index_rollback(db):
    db.execute("CREATE INDEX ON users (email)")
    db.execute("BEGIN TRANSACTION")
    db.execute("CREATE INDEX ON users (name)")
    db.execute("ROLLBACK")
    assert db.indexes("users") == ["email"]

def test_transaction_create_index_rollback(db):
        db.execute("CREATE INDEX ix_email ON users (email)")
        db.execute("BEGIN TRANSACTION")
        db.execute("CREATE INDEX ix_name ON users (name)")
        db.execute("ROLLBACK")
        assert db.indexes("users") == ["email"]

def test_transaction_drop_table_commit(db):
    db.execute("CREATE TABLE temp (id int, name str)")
    db.execute("INSERT INTO temp VALUES (1, 'Temp User')")
    db.execute("BEGIN TRANSACTION")
    db.execute("DROP TABLE temp")
    db.execute("COMMIT")
    assert "temp" not in db.tables()

def test_transaction_drop_table_rollback(db):
    db.execute("CREATE TABLE temp (id int, name str)")
    db.execute("INSERT INTO temp VALUES (1, 'Temp User')")
    db.execute("BEGIN TRANSACTION")
    db.execute("DROP TABLE temp")
    db.execute("ROLLBACK")
    assert "temp" in db.tables()

def test_transaction_create_table_commit(db):
    db.execute("BEGIN TRANSACTION")
    db.execute("CREATE TABLE temp (id int, name str)")
    db.execute("COMMIT")
    assert "temp" in db.tables()

def test_transaction_create_table_rollback(db):
    db.execute("BEGIN TRANSACTION")
    db.execute("CREATE TABLE temp (id int, name str)")
    db.execute("ROLLBACK")
    assert "temp" not in db.tables()

def test_nested_transaction_commit(db):
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("COMMIT")
    db.execute("COMMIT")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com'), (2, 'Jane Doe', 'jane@example.com')]

def test_nested_transaction_rollback_commit(db):
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("ROLLBACK")
    db.execute("COMMIT")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com')]

def test_nested_transaction_commit_rollback(db):
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("COMMIT")
    db.execute("ROLLBACK")
    result = db.execute("SELECT * FROM users")
    assert result == []

def test_nested_transaction_commit_rollback_with_primary_keys(db):
    db.execute("CREATE TABLE users_with_pk (id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users_with_pk VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("BEGIN TRANSACTION")
    db.execute("INSERT INTO users_with_pk VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("COMMIT")
    db.execute("ROLLBACK")
    result = db.execute("SELECT * FROM users_with_pk")
    assert result == []
    assert db.primary_key("users_with_pk") == "id"
    db.execute("DROP TABLE users_with_pk")

def test_transaction_create_index_rollback(db):
    db.execute("CREATE INDEX ix_email ON users (email)")
    db.execute("BEGIN TRANSACTION")
    db.execute("CREATE INDEX ix_name ON users (name)")
    db.execute("ROLLBACK")
    assert db.indexes("users") == ["email"]
    assert db.index_names() == ["ix_email"]

def test_transaction_create_index_commit(db):
    db.execute("CREATE INDEX ix_email ON users (email)")
    db.execute("BEGIN TRANSACTION")
    db.execute("CREATE INDEX ix_name ON users (name)")
    db.execute("COMMIT")
    assert db.indexes("users") == ["email", "name"]
    assert db.index_names() == ["ix_email", "ix_name"]