import os

import pytest

from coredb.database import Database
from coredb.exceptions import (IntegrityError, InvalidSQLStatementError,
                               ParameterBindingError, SQLParserError,
                               UnsupportedSQLOperationError)
from coredb.query_objects import (BeginTransactionQuery, ColumnDefinition, CommitTransactionQuery, CreateIndexQuery, CreateTableQuery,
                                  DeleteQuery, DropIndexQuery, DropTableQuery, InsertQuery, RollbackTransactionQuery, SelectQuery,
                                  UpdateQuery)
from coredb.sql_parser import SQLParser

DB_NAME = 'test_database.db'
_MAX_ROWS = 4000

@pytest.fixture
def db():
    # Initialize the database with a file
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME, enable_backups=False)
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


def test_insert_preserves_complex_quoted_values(db):
    db.execute(
        "INSERT INTO users VALUES "
        "(1, 'Doe, Jane', 'a = (b)   and it''s valid')"
    )

    result = db.execute("SELECT * FROM users")

    assert result == [(1, "Doe, Jane", "a = (b)   and it's valid")]


def test_insert_token_parser_supports_multiple_rows_and_quoted_identifiers(db):
    result = db.execute(
        'INSERT INTO "users" ("id", "name", "email") VALUES '
        "(-1, 'First', 'first@example.com'), (+2, 'Second', NULL);"
    )

    assert result.rows_affected == 2
    assert db.execute("SELECT * FROM users") == [
        (-1, "First", "first@example.com"),
        (2, "Second", None),
    ]


def test_insert_rejects_unbound_placeholder_without_mutation(db):
    with pytest.raises(
        ParameterBindingError,
        match="expects 1 parameter but 0 were provided",
    ):
        db.execute("INSERT INTO users VALUES (?, 'Jane', 'jane@example.com')")

    assert db.execute("SELECT * FROM users") == []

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

def test_update_no_where_updates_all_rows(db):
    # Arrange
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")

    # Act
    db.execute("UPDATE users SET email='updated@example.com'")

    # Assert
    result = db.execute("SELECT * FROM users")
    assert result == [
        (1, 'John Doe', 'updated@example.com'),
        (2, 'Jane Doe', 'updated@example.com'),
    ]

def test_update_no_where_set_null_updates_all_rows(db):
    # Arrange
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")

    # Act
    db.execute("UPDATE users SET email=NULL")

    # Assert
    result = db.execute("SELECT * FROM users")
    assert result == [
        (1, 'John Doe', None),
        (2, 'Jane Doe', None),
    ]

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
    db.execute("INSERT INTO users_with_pk VALUES (2, 'Jane Doe', 'jane@example.com')")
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
    db.storage.save()
    assert os.path.exists(DB_NAME)

def test_save_persists_data(db):
    # Insert test data and save
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.storage.save()
    
    # Create new db instance pointing to same file
    new_db = Database(DB_NAME)
    
    # Query data from new instance
    result = new_db.execute("SELECT * FROM users")
    assert result == [(1, 'John Doe', 'john@example.com')]

def test_save_persists_indexes(db):
    # Create index and save
    db.execute("CREATE INDEX ix_email ON users (email)")
    db.storage.save()
    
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

def test_select_raises_on_invalid_join_condition(db):
    db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
    db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100.0)")

    with pytest.raises(InvalidSQLStatementError) as exc:
        db.execute("SELECT users.id, orders.amount FROM users JOIN orders ON orders.id = users.id")

    assert "Invalid join condition" in str(exc.value)

def test_selectquery_repr_contains_key_fields():
    q = SelectQuery(table="users", columns=["id", "name"], join_type="inner",
                    join_table="orders", join_condition="users.id = orders.user_id",
                    where_clause="users.id=1")
    s = repr(q)
    assert "SelectQuery" in s
    assert "users" in s and "orders" in s
    assert "join_type=inner" in s or "join_type='inner'" in s  # tolerate quoting

def test_createindex_and_coldef_repr():
    iq = CreateIndexQuery(table="users", index="ix_users_email", column="email")
    dq = DropIndexQuery(table="users", index="ix_users_email")
    cd = ColumnDefinition(name="id", column_type=int, is_primary_key=True, is_not_null=True)
    insert_q = InsertQuery(table="users", columns=["id", "name", "email"], values=[(1, "John Doe", "john@example.com")])
    update_q = UpdateQuery(table="users", set_clause={"email": "john@example.com"}, where_clause="id=1")
    delete_q = DeleteQuery(table="users", where_clause="id=1")
    create_q = CreateTableQuery(table="users", columns=["id", "name"], primary_key="id")
    drop_q = DropTableQuery(table="users")
    begin_q = BeginTransactionQuery()
    commit_q = CommitTransactionQuery()
    rollback_q = RollbackTransactionQuery()
    s = repr(insert_q)
    rs = repr(iq)
    rc = repr(cd)
    rd = repr(delete_q)
    ru = repr(update_q)
    rq = repr(dq)
    rct = repr(create_q)
    rdt = repr(drop_q)
    rbt = repr(begin_q)
    rcm = repr(commit_q)
    rrb = repr(rollback_q)
    assert "CreateIndexQuery" in rs and "ix_users_email" in rs
    assert "ColumnDefinition" in rc and "id" in rc and "int" in rc
    assert "InsertQuery" in s
    assert "users" in s
    assert "UpdateQuery" in ru
    assert "DeleteQuery" in rd
    assert "users" in ru and "users" in rd
    assert "DropIndexQuery" in rq and "ix_users_email" in rq
    assert "CreateTableQuery" in rct and "primary_key" in rct
    assert "DropTableQuery" in rdt and "users" in rdt
    assert "BeginTransactionQuery" in rbt
    assert "CommitTransactionQuery" in rcm
    assert "RollbackTransactionQuery" in rrb

# ========== ORDER BY Tests ==========

def test_order_by_asc_numeric(db):
    """Test ORDER BY with numeric column in ascending order."""
    db.execute("INSERT INTO users VALUES (3, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (1, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Charlie', 'charlie@example.com')")
    
    result = db.execute("SELECT id, name FROM users ORDER BY id ASC")
    assert result == [(1, 'Bob'), (2, 'Charlie'), (3, 'Alice')]

def test_order_by_desc_numeric(db):
    """Test ORDER BY with numeric column in descending order."""
    db.execute("INSERT INTO users VALUES (3, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (1, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Charlie', 'charlie@example.com')")
    
    result = db.execute("SELECT id, name FROM users ORDER BY id DESC")
    assert result == [(3, 'Alice'), (2, 'Charlie'), (1, 'Bob')]

def test_order_by_asc_string(db):
    """Test ORDER BY with string column in ascending order."""
    db.execute("INSERT INTO users VALUES (1, 'Charlie', 'charlie@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (3, 'Bob', 'bob@example.com')")
    
    result = db.execute("SELECT id, name FROM users ORDER BY name ASC")
    assert result == [(2, 'Alice'), (3, 'Bob'), (1, 'Charlie')]

def test_order_by_desc_string(db):
    """Test ORDER BY with string column in descending order."""
    db.execute("INSERT INTO users VALUES (1, 'Charlie', 'charlie@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (3, 'Bob', 'bob@example.com')")
    
    result = db.execute("SELECT id, name FROM users ORDER BY name DESC")
    assert result == [(1, 'Charlie'), (3, 'Bob'), (2, 'Alice')]

def test_order_by_default_asc(db):
    """Test ORDER BY defaults to ASC when direction not specified."""
    db.execute("INSERT INTO users VALUES (3, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (1, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Charlie', 'charlie@example.com')")
    
    result = db.execute("SELECT id, name FROM users ORDER BY id")
    assert result == [(1, 'Bob'), (2, 'Charlie'), (3, 'Alice')]

def test_order_by_with_where(db):
    """Test ORDER BY combined with WHERE clause."""
    db.execute("INSERT INTO users VALUES (3, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (1, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Charlie', 'charlie@example.com')")
    db.execute("INSERT INTO users VALUES (4, 'Alice', 'alice2@example.com')")
    
    result = db.execute("SELECT id, name, email FROM users WHERE name='Alice' ORDER BY id DESC")
    assert result == [(4, 'Alice', 'alice2@example.com'), (3, 'Alice', 'alice@example.com')]

def test_order_by_with_null_values(db):
    """Test ORDER BY handles NULL values correctly (NULLs should be sorted first)."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', NULL)")
    db.execute("INSERT INTO users VALUES (3, 'Charlie', 'charlie@example.com')")
    
    result = db.execute("SELECT name, email FROM users ORDER BY email ASC")
    assert result == [('Bob', None), ('Alice', 'alice@example.com'), ('Charlie', 'charlie@example.com')]

def test_order_by_with_null_values_desc(db):
    """Test ORDER BY DESC with NULL values (NULLs should still be sorted first)."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', NULL)")
    db.execute("INSERT INTO users VALUES (3, 'Charlie', 'charlie@example.com')")
    
    result = db.execute("SELECT name, email FROM users ORDER BY email DESC")
    assert result == [('Bob', None), ('Charlie', 'charlie@example.com'), ('Alice', 'alice@example.com')]

def test_order_by_all_columns(db):
    """Test ORDER BY with SELECT *."""
    db.execute("INSERT INTO users VALUES (3, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (1, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Charlie', 'charlie@example.com')")
    
    result = db.execute("SELECT * FROM users ORDER BY name ASC")
    assert result == [(3, 'Alice', 'alice@example.com'), (1, 'Bob', 'bob@example.com'), (2, 'Charlie', 'charlie@example.com')]

def test_order_by_nonexistent_column(db):
    """Test ORDER BY with column not in SELECT list raises error."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    
    with pytest.raises(InvalidSQLStatementError):
        db.execute("SELECT name FROM users ORDER BY id")

def test_order_by_empty_table(db):
    """Test ORDER BY on empty table returns empty result."""
    result = db.execute("SELECT * FROM users ORDER BY id ASC")
    assert result == []

# LIMIT and OFFSET tests
def test_limit_basic(db):
    """Test basic LIMIT functionality."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (3, 'Charlie', 'charlie@example.com')")
    db.execute("INSERT INTO users VALUES (4, 'David', 'david@example.com')")
    
    result = db.execute("SELECT * FROM users LIMIT 2")
    assert len(result) == 2
    assert result == [(1, 'Alice', 'alice@example.com'), (2, 'Bob', 'bob@example.com')]

def test_limit_larger_than_rows(db):
    """Test LIMIT with value larger than number of rows."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    
    result = db.execute("SELECT * FROM users LIMIT 10")
    assert len(result) == 2
    assert result == [(1, 'Alice', 'alice@example.com'), (2, 'Bob', 'bob@example.com')]

def test_limit_zero(db):
    """Test LIMIT 0 returns empty result."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    
    result = db.execute("SELECT * FROM users LIMIT 0")
    assert result == []

def test_offset_basic(db):
    """Test basic OFFSET functionality."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (3, 'Charlie', 'charlie@example.com')")
    db.execute("INSERT INTO users VALUES (4, 'David', 'david@example.com')")
    
    result = db.execute("SELECT * FROM users OFFSET 2")
    assert len(result) == 2
    assert result == [(3, 'Charlie', 'charlie@example.com'), (4, 'David', 'david@example.com')]

def test_offset_larger_than_rows(db):
    """Test OFFSET with value larger than number of rows."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    
    result = db.execute("SELECT * FROM users OFFSET 10")
    assert result == []

def test_offset_zero(db):
    """Test OFFSET 0 returns all rows."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    
    result = db.execute("SELECT * FROM users OFFSET 0")
    assert len(result) == 2

def test_limit_and_offset_combined(db):
    """Test LIMIT and OFFSET used together."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (3, 'Charlie', 'charlie@example.com')")
    db.execute("INSERT INTO users VALUES (4, 'David', 'david@example.com')")
    db.execute("INSERT INTO users VALUES (5, 'Eve', 'eve@example.com')")
    
    result = db.execute("SELECT * FROM users LIMIT 2 OFFSET 1")
    assert len(result) == 2
    assert result == [(2, 'Bob', 'bob@example.com'), (3, 'Charlie', 'charlie@example.com')]

def test_limit_offset_with_where(db):
    """Test LIMIT and OFFSET with WHERE clause."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Alice', 'alice2@example.com')")
    db.execute("INSERT INTO users VALUES (3, 'Alice', 'alice3@example.com')")
    db.execute("INSERT INTO users VALUES (4, 'Bob', 'bob@example.com')")
    
    result = db.execute("SELECT * FROM users WHERE name='Alice' LIMIT 2 OFFSET 1")
    assert len(result) == 2
    assert result == [(2, 'Alice', 'alice2@example.com'), (3, 'Alice', 'alice3@example.com')]

def test_limit_offset_with_order_by(db):
    """Test LIMIT and OFFSET with ORDER BY clause."""
    db.execute("INSERT INTO users VALUES (3, 'Charlie', 'charlie@example.com')")
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (4, 'David', 'david@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    
    result = db.execute("SELECT * FROM users ORDER BY name ASC LIMIT 2 OFFSET 1")
    assert len(result) == 2
    assert result == [(2, 'Bob', 'bob@example.com'), (3, 'Charlie', 'charlie@example.com')]

def test_limit_offset_pagination(db):
    """Test pagination using LIMIT and OFFSET."""
    # Insert 10 rows
    for i in range(1, 11):
        db.execute(f"INSERT INTO users VALUES ({i}, 'User{i}', 'user{i}@example.com')")
    
    # First page
    page1 = db.execute("SELECT * FROM users LIMIT 3 OFFSET 0")
    assert len(page1) == 3
    assert page1[0] == {'id': 1, 'name': 'User1', 'email': 'user1@example.com'}
    
    # Second page
    page2 = db.execute("SELECT * FROM users LIMIT 3 OFFSET 3")
    assert len(page2) == 3
    assert page2[0] == {'id': 4, 'name': 'User4', 'email': 'user4@example.com'}
    
    # Third page
    page3 = db.execute("SELECT * FROM users LIMIT 3 OFFSET 6")
    assert len(page3) == 3
    assert page3[0] == {'id': 7, 'name': 'User7', 'email': 'user7@example.com'}
    
    # Fourth page (partial)
    page4 = db.execute("SELECT * FROM users LIMIT 3 OFFSET 9")
    assert len(page4) == 1
    assert page4[0] == {'id': 10, 'name': 'User10', 'email': 'user10@example.com'}

def test_limit_with_select_columns(db):
    """Test LIMIT with specific column selection."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (3, 'Charlie', 'charlie@example.com')")
    
    result = db.execute("SELECT name, email FROM users LIMIT 2")
    assert len(result) == 2
    assert result == [('Alice', 'alice@example.com'), ('Bob', 'bob@example.com')]

def test_limit_offset_empty_table(db):
    """Test LIMIT and OFFSET on empty table."""
    result = db.execute("SELECT * FROM users LIMIT 5 OFFSET 2")
    assert result == []


# ========== Edge Case Tests ==========

def test_select_single_row(db):
    """Test selecting a single row from table."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    result = db.execute("SELECT * FROM users")
    assert len(result) == 1


def test_update_nonexistent_row(db):
    """Test UPDATE with WHERE that matches no rows."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("UPDATE users SET name='Updated' WHERE id=999")
    result = db.execute("SELECT * FROM users")
    assert result == [(1, 'Alice', 'alice@example.com')]


def test_delete_nonexistent_row(db):
    """Test DELETE with WHERE that matches no rows."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("DELETE FROM users WHERE id=999")
    result = db.execute("SELECT * FROM users")
    assert len(result) == 1


def test_create_multiple_tables(db):
    """Test creating and using multiple tables."""
    db.execute("CREATE TABLE orders (id int, product str)")
    db.execute("CREATE TABLE products (id int, name str)")
    
    db.execute("INSERT INTO orders VALUES (1, 'widget')")
    db.execute("INSERT INTO products VALUES (1, 'Widget')")
    
    assert 'orders' in db.tables()
    assert 'products' in db.tables()
    
    db.execute("DROP TABLE orders")
    db.execute("DROP TABLE products")


def test_insert_special_characters_in_string(db):
    """Test inserting strings with special characters."""
    db.execute("INSERT INTO users VALUES (1, 'O''Brien', 'obrien@example.com')")
    result = db.execute("SELECT * FROM users WHERE id=1")
    assert len(result) == 1


def test_select_with_spaces_in_values(db):
    """Test SELECT with values containing spaces."""
    db.execute("INSERT INTO users VALUES (1, 'John Doe Jr', 'john@example.com')")
    result = db.execute("SELECT * FROM users WHERE name='John Doe Jr'")
    assert len(result) == 1


def test_multiple_updates_same_row(db):
    """Test multiple updates to the same row."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("UPDATE users SET name='Bob' WHERE id=1")
    db.execute("UPDATE users SET email='bob@example.com' WHERE id=1")
    db.execute("UPDATE users SET name='Charlie', email='charlie@example.com' WHERE id=1")
    
    result = db.execute("SELECT * FROM users WHERE id=1")
    assert result == [(1, 'Charlie', 'charlie@example.com')]


def test_large_batch_insert(db):
    """Test batch insert with maximum allowed rows."""
    values = ", ".join([f"({i}, 'User{i}', 'user{i}@example.com')" for i in range(1, 1001)])
    db.execute(f"INSERT INTO users VALUES {values}")
    result = db.execute("SELECT * FROM users")
    assert len(result) == 1000


def test_drop_and_recreate_table(db):
    """Test dropping and recreating a table with same name."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("DROP TABLE users")
    db.execute("CREATE TABLE users (id int, name str, email str)")
    
    result = db.execute("SELECT * FROM users")
    assert len(result) == 0  # New table should be empty


def test_index_lookup_returns_correct_results(db):
    """Test that index-based lookups return the same results as full scans."""
    # Insert test data
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    db.execute("INSERT INTO users VALUES (3, 'Charlie', 'alice@example.com')")  # Duplicate email
    db.execute("INSERT INTO users VALUES (4, 'David', 'david@example.com')")
    
    # Query WITHOUT index (full scan)
    result_no_index = db.execute("SELECT * FROM users WHERE email = 'alice@example.com'")
    
    # Create index
    db.execute("CREATE INDEX ix_email ON users (email)")
    
    # Query WITH index (should use index lookup)
    result_with_index = db.execute("SELECT * FROM users WHERE email = 'alice@example.com'")
    
    # Both should return the same results
    assert len(result_with_index) == 2
    assert result_with_index == result_no_index
    
    # Verify correct rows returned
    emails = [row['email'] for row in result_with_index]
    assert all(email == 'alice@example.com' for email in emails)


def test_index_lookup_no_match(db):
    """Test index lookup when no rows match."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("CREATE INDEX ix_email ON users (email)")
    
    result = db.execute("SELECT * FROM users WHERE email = 'nonexistent@example.com'")
    assert len(result) == 0
    assert result == []


def test_index_not_used_for_complex_where(db):
    """Test that complex WHERE clauses still work (fall back to full scan)."""
    db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")
    db.execute("CREATE INDEX ix_email ON users (email)")
    
    # Complex WHERE with AND - should fall back to full scan but still work
    result = db.execute("SELECT * FROM users WHERE email = 'alice@example.com' AND name = 'Alice'")
    assert len(result) == 1
    assert result[0]['name'] == 'Alice'
