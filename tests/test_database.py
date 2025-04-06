import os

import pytest

from coredb.database import Database
from coredb.query_objects import CreateIndexQuery
from coredb.sql_parser import (IntegrityError, InvalidSQLStatementError,
                               SQLParser, SQLParserError,
                               UnsupportedSQLOperationError)

DB_NAME = 'test_database.db'
_MAX_ROWS = 4000

@pytest.fixture
def db():
    # Initialize the database with a file
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME)
    db.execute("CREATE TABLE users (id int, name str, email str)")
    db.execute("CREATE TABLE users_not_null (id int not null, name str not null, email str not null)")
    return db

def test_create_table(db):
    assert "users" in db.tables()

def test_create_table_with_primary_key(db):
    db.execute("CREATE TABLE users_with_pk (id int PRIMARY KEY, name str, email str)")
    assert "users" in db.tables()
    assert db.primary_key("users_with_pk") == "id"

def test_create_table_duplicate_table(db):
    with pytest.raises(InvalidSQLStatementError):
        db.execute("CREATE TABLE users (id int, name str, email str)")

def test_insert_and_select(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    result = db.execute("SELECT * FROM users WHERE name='John Doe'")
    assert result == [(1, 'John Doe', 'john@example.com')]
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com'),(2, 'Jane Doe', 'jane@example.com')]

def test_insert_with_null(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', NULL)")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com'),(2, 'Jane Doe', None)]

def test_insert_with_not_null_on_not_null_table(db):
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO users_not_null VALUES (1, 'John Doe', NULL)")
    
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO users_not_null VALUES (1, NULL, 'john@example.com')")

    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO users_not_null VALUES (NULL, NULL, 'john@example.com')")

    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO users_not_null VALUES (NULL, NULL, NULL)")         

def test_insert_with_primary_key(db):
    db.execute("CREATE TABLE users_with_pk (id int PRIMARY KEY, name str, email str)")
    db.execute("INSERT INTO users_with_pk VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users_with_pk VALUES (3, 'Other Doe', 'other@example.com')")
    db.execute("INSERT INTO users_with_pk VALUES (2, 'Jane Doe', 'jane@example.com')")
    result = db.execute("SELECT * FROM users_with_pk")
    assert result == [(1, 'John Doe', 'john@example.com'),
                      (2, 'Jane Doe', 'jane@example.com'), 
                      (3, 'Other Doe', 'other@example.com')]

def test_insert_with_unique_constraint(db):
    db.execute("CREATE TABLE users_with_uq (id int, name str, email str unique)")
    db.execute("INSERT INTO users_with_uq VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users_with_uq VALUES (3, 'Other Doe', 'other@example.com')")
    db.execute("INSERT INTO users_with_uq VALUES (2, 'Jane Doe', 'jane@example.com')")
    result = db.execute("SELECT * FROM users_with_uq")
    assert result == [(1, 'John Doe', 'john@example.com'),
                      (3, 'Other Doe', 'other@example.com')
                      (2, 'Jane Doe', 'jane@example.com')]

def test_insert_with_unique_constraint(db):
    db.execute("CREATE TABLE users_with_uq (id int, name str, email str unique)")
    db.execute("INSERT INTO users_with_uq VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users_with_uq VALUES (3, 'Other Doe', 'other@example.com')")
    with pytest.raises(IntegrityError):
        db.execute("INSERT INTO users_with_uq VALUES (2, 'Jane Doe', 'other@example.com')")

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

def test_update_with_null(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("UPDATE users SET email=NULL WHERE name='John Doe'")
    result = db.execute("SELECT * FROM users WHERE name='John Doe'")
    assert result == [(1, 'John Doe', None)]

def test_update_with_null_on_not_null_table(db):
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO users_not_null VALUES (1, 'John Doe', 'john@example.com')")
        db.execute("INSERT INTO users_not_null VALUES (2, 'Jane Doe', 'jane@example.com')")
        db.execute("UPDATE users_not_null SET email=NULL WHERE name='John Doe'")

def test_update_with_unique_constraint(db):
    db.execute("CREATE TABLE users_with_uq (id int, name str, email str unique)")
    db.execute("INSERT INTO users_with_uq VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users_with_uq VALUES (3, 'Other Doe', 'other@example.com')")
    with pytest.raises(IntegrityError):
        db.execute("UPDATE users_with_uq SET email='other@example.com' WHERE name='John Doe'")

def test_update_with_primary_key(db):
    db.execute("CREATE TABLE users_with_pk (id int PRIMARY KEY, name str, email str)")
    db.execute("INSERT INTO users_with_pk VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users_with_pk VALUES (3, 'Other Doe', 'other@example.com')")
    db.execute("INSERT INTO users_with_pk VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("UPDATE users_with_pk SET id=4 WHERE name='John Doe'")
    result = db.execute("SELECT * FROM users_with_pk")
    assert result == [(2, 'Jane Doe', 'jane@example.com'), 
                      (3, 'Other Doe', 'other@example.com'),
                      (4, 'John Doe', 'john@example.com')]

def test_delete(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("DELETE FROM users WHERE name='John Doe'")
    result = db.execute("SELECT * FROM users WHERE name='John Doe'")
    assert result == []
    result = db.execute("SELECT * FROM users")
    assert result == [(2, 'Jane Doe', 'jane@example.com')]

def test_delete_with_null(db):
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', NULL)")
    db.execute("DELETE FROM users WHERE email = NULL")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com')]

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
    db.execute("CREATE INDEX ix_users ON users (email)")
    assert db.indexes("users") == ["email"]

def test_drop_table(db):
    db.execute("DROP TABLE users")
    assert "users" not in db.tables()

def test_drop_index(db):
    db.execute("CREATE INDEX ix_email ON users (email)")
    db.execute("DROP INDEX ix_email ON users")
    assert db.indexes("users") == []

def test_create_index_parsing():
    parser = SQLParser()
    result = parser.parse("CREATE INDEX ix_email ON users (email)")
    assert result == CreateIndexQuery(table="users", index="ix_email", column="email")
    
def test_drop_index_parsing_with_errors():
    parser = SQLParser()
    # Test invalid syntax
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE INDEX users (email)")  # Missing ON
    with pytest.raises(InvalidSQLStatementError):
        parser.parse("CREATE INDEX ON users email")  # Missing parentheses

def test_insert_duplicate_primary_key(db):
    db.execute("CREATE TABLE users_with_pk (id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
    db.execute("INSERT INTO users_with_pk VALUES (1, 'John Doe', 'john@example.com')")
    try:
        db.execute("INSERT INTO users_with_pk VALUES (1, 'Jane Doe', 'jane@example.com')")
        assert False, "Expected an integrity error due to duplicate primary key"
    except IntegrityError:
        pass
    db.execute("DROP TABLE users")

def test_update_duplicate_primary_key(db):
    db.execute("CREATE TABLE users_with_pk (id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
    db.execute("INSERT INTO users_with_pk VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users_with_pk VALUES (2, 'Jane Doe', ''jane@example.com')")
    try:
        db.execute("UPDATE users_with_pk SET id = 1 WHERE id = 2")
        assert False, "Expected an integrity error due to duplicate primary key"
    except IntegrityError:
        pass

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
        
def test_save_creates_file(db):
    # Ensure the database file is created after saving
    db._save()
    assert os.path.exists(DB_NAME)

def test_save_persists_data(db):
    # Insert test data and save
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db._save()
    
    # Create new db instance pointing to same file
    new_db = Database(DB_NAME)
    
    # Query data from new instance
    result = new_db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com')]

def test_save_persists_indexes(db):
    # Create index and save
    db.execute("CREATE INDEX ix_email ON users (email)")
    db._save()
    
    # Create new db instance pointing to same file
    new_db = Database(DB_NAME)
    
    # Check if index is persisted
    assert new_db.indexes("users") == ["email"]

def test_select_with_join(db):
    db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100.0)")
    result = db.execute("SELECT users.id, orders.amount FROM users JOIN orders ON users.id = orders.user_id WHERE users.name='John Doe'")
    db.execute("DROP TABLE orders")
    assert result == [(1, 100.0)]

def test_select_with_inner_join(db):
    db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100.0)")
    result = db.execute("SELECT users.id, orders.amount FROM users INNER JOIN orders ON users.id = orders.user_id WHERE users.name='John Doe'")
    db.execute("DROP TABLE orders")
    assert result == [(1, 100.0)]

def test_select_with_left_join(db):
    db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100.0)")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    # result = db.execute("SELECT users.id, orders.amount FROM users LEFT JOIN orders ON users.id = orders.user_id ORDER BY users.id")
    result = db.execute("SELECT users.id, orders.amount FROM users LEFT JOIN orders ON users.id = orders.user_id")
    db.execute("DROP TABLE orders")
    assert result == [(1, 100.0), (2, None)]

def test_select_with_left_join_and_where(db):
    db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100.0)")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("INSERT INTO orders VALUES (2, 2, 200.0)")
    result = db.execute("SELECT users.id, orders.amount FROM users LEFT JOIN orders ON users.id = orders.user_id WHERE users.name='John Doe'")
    db.execute("DROP TABLE orders")
    assert result == [(1, 100.0)]

def test_select_with_right_join(db):
    db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100.0)")
    db.execute("INSERT INTO orders VALUES (2, 2, 200.0)")
    # result = db.execute("SELECT users.id, orders.amount FROM users RIGHT JOIN orders ON users.id = orders.user_id ORDER BY orders.id")
    result = db.execute("SELECT users.id, orders.amount FROM users RIGHT JOIN orders ON users.id = orders.user_id")
    db.execute("DROP TABLE orders")
    assert result == [(1, 100.0), (None, 200.0)]

def test_select_with_right_join_and_where(db):
    db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100.0)")
    db.execute("INSERT INTO orders VALUES (2, 2, 200.0)")
    result = db.execute("SELECT users.id, orders.amount FROM users RIGHT JOIN orders ON users.id = orders.user_id WHERE users.name='John Doe'")
    db.execute("DROP TABLE orders")
    assert result == [(1, 100.0)]

def test_select_with_cross_join(db):
    db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100.0)")
    db.execute("INSERT INTO orders VALUES (2, 2, 200.0)")
    #TODO: ORDER BY users.id, orders.id
    result = db.execute("SELECT users.id, orders.amount FROM users CROSS JOIN orders")
    db.execute("DROP TABLE orders")
    assert result == [(1, 100.0), (1, 200.0), (2, 100.0), (2, 200.0)]

def test_select_with_cross_join_and_where(db):
    db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100.0)")
    db.execute("INSERT INTO orders VALUES (2, 2, 200.0)")
    #TODO: ORDER BY users.id, orders.id
    result = db.execute("SELECT users.id, orders.amount FROM users CROSS JOIN orders WHERE users.name='John Doe'")
    db.execute("DROP TABLE orders")
    assert result == [(1, 100.0), (1, 200.0)]