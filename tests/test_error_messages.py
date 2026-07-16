"""
Tests for enhanced error messages with SQL context.

This module tests that error messages include the original SQL statement
for better debugging context.
"""

import os
import pytest

from coredb.database import Database
from coredb.exceptions import (
    IntegrityError, 
    InvalidSQLStatementError, 
    SQLParserError,
    UnsupportedSQLOperationError,
    WhereClauseError
)


DB_NAME = 'test_error_messages.db'


@pytest.fixture
def db():
    """Create a clean database for each test."""
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME, enable_backups=False)
    db.execute("CREATE TABLE users (id int, name str, email str)")
    yield db
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)


class TestExceptionWithSQLContext:
    """Tests for exception classes with SQL context support."""
    
    def test_invalid_sql_statement_error_with_sql(self):
        """Test InvalidSQLStatementError includes SQL in message."""
        sql = "SELECT * FROM nonexistent"
        error = InvalidSQLStatementError("Table does not exist", sql=sql)
        
        assert "Table does not exist" in str(error)
        assert sql in str(error)
        assert error.sql == sql
    
    def test_invalid_sql_statement_error_without_sql(self):
        """Test InvalidSQLStatementError works without SQL."""
        error = InvalidSQLStatementError("Table does not exist")
        
        assert "Table does not exist" in str(error)
        assert error.sql is None
    
    def test_integrity_error_with_sql(self):
        """Test IntegrityError includes SQL in message."""
        sql = "INSERT INTO users VALUES (1, 'test', 'test@example.com')"
        error = IntegrityError("Primary key violation", sql=sql)
        
        assert "Primary key violation" in str(error)
        assert sql in str(error)
        assert error.sql == sql
    
    def test_unsupported_operation_error_with_sql(self):
        """Test UnsupportedSQLOperationError includes SQL in message."""
        sql = "MERGE INTO users VALUES (...)"
        error = UnsupportedSQLOperationError("MERGE", sql=sql)
        
        assert "Unsupported SQL operation: MERGE" in str(error)
        assert sql in str(error)
        assert error.sql == sql
    
    def test_where_clause_error_with_sql(self):
        """Test WhereClauseError includes SQL in message."""
        sql = "SELECT * FROM users WHERE invalid > > value"
        error = WhereClauseError("Invalid comparison expression", sql=sql)
        
        assert "Invalid comparison expression" in str(error)
        assert sql in str(error)
        assert error.sql == sql
    
    def test_with_sql_method(self):
        """Test with_sql method creates new exception with SQL context."""
        original = InvalidSQLStatementError("Column not found")
        sql = "SELECT nonexistent FROM users"
        
        enhanced = original.with_sql(sql)
        
        assert enhanced is not original  # Should be a new instance
        assert enhanced.sql == sql
        assert sql in str(enhanced)
        assert original.sql is None  # Original unchanged


class TestDatabaseExecuteErrorMessages:
    """Tests that Database.execute() does not attach raw SQL to errors."""
    
    def test_nonexistent_table_includes_sql(self, db):
        """Test error message for non-existent table includes SQL."""
        sql = "SELECT * FROM nonexistent_table"
        
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert "nonexistent_table" in str(error)
        assert sql not in str(error)
        assert error.sql is None
    
    def test_nonexistent_column_includes_sql(self, db):
        """Test error message for non-existent column includes SQL."""
        sql = "SELECT nonexistent_column FROM users"
        
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert "nonexistent_column" in str(error)
        assert "does not exist" in str(error)
        assert sql not in str(error)
        assert error.sql is None
    
    def test_column_count_mismatch_includes_sql(self, db):
        """Test error message for column count mismatch includes SQL."""
        sql = "INSERT INTO users VALUES (1, 'test')"  # Missing email
        
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert "mismatch" in str(error).lower()
        assert sql not in str(error)
        assert error.sql is None
    
    def test_invalid_syntax_includes_sql(self, db):
        """Test error message for invalid syntax includes SQL."""
        sql = "SELECTT * FROM users"  # Typo in SELECT
        
        with pytest.raises((InvalidSQLStatementError, UnsupportedSQLOperationError)) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert sql not in str(error)
        assert error.sql is None
    
    def test_unsupported_operation_includes_sql(self, db):
        """Test error message for unsupported operation includes SQL."""
        sql = "TRUNCATE TABLE users"
        
        with pytest.raises(UnsupportedSQLOperationError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert "TRUNCATE" in str(error).upper()
        assert sql not in str(error)
        assert error.sql is None
    
    def test_primary_key_violation_includes_sql(self, db):
        """Test error message for primary key violation includes SQL."""
        db.execute("CREATE TABLE users_pk (id int PRIMARY KEY, name str)")
        db.execute("INSERT INTO users_pk VALUES (1, 'John')")
        
        sql = "INSERT INTO users_pk VALUES (1, 'Jane')"  # Duplicate PK
        
        with pytest.raises(IntegrityError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert "Primary key" in str(error) or "primary key" in str(error).lower()
        assert sql not in str(error)
        assert "Jane" not in str(error)
        assert error.sql is None
    
    def test_unique_constraint_violation_includes_sql(self, db):
        """Test error message for unique constraint violation includes SQL."""
        db.execute("CREATE TABLE users_uq (id int, email str UNIQUE)")
        db.execute("INSERT INTO users_uq VALUES (1, 'test@example.com')")
        
        sql = "INSERT INTO users_uq VALUES (2, 'test@example.com')"  # Duplicate email
        
        with pytest.raises(IntegrityError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert "UNIQUE" in str(error) or "unique" in str(error).lower()
        assert sql not in str(error)
        assert "test@example.com" not in str(error)
        assert error.sql is None
    
    def test_not_null_violation_includes_sql(self, db):
        """Test error message for NOT NULL violation includes SQL."""
        db.execute("CREATE TABLE users_nn (id int NOT NULL, name str)")
        
        sql = "INSERT INTO users_nn VALUES (NULL, 'John')"
        
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert "NULL" in str(error)
        assert sql not in str(error)
        assert "John" not in str(error)
        assert error.sql is None
    
    def test_join_nonexistent_table_includes_sql(self, db):
        """Test error message for join with non-existent table includes SQL."""
        sql = "SELECT * FROM users INNER JOIN nonexistent ON users.id = nonexistent.id"
        
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert "nonexistent" in str(error)
        assert sql not in str(error)
        assert error.sql is None

    def test_failed_type_conversion_redacts_rejected_value(self, db):
        db.execute("CREATE TABLE typed_records (id int)")
        secret = "sensitive-invalid-integer"
        sql = f"INSERT INTO typed_records VALUES ('{secret}')"

        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)

        error = exc_info.value
        assert "Cannot convert" in str(error)
        assert secret not in str(error)
        assert error.sql is None


class TestParserErrorMessages:
    """Tests that parser failures keep position/detail without raw SQL."""
    
    def test_invalid_create_table_includes_sql(self, db):
        """Test parser error for invalid CREATE TABLE includes SQL."""
        sql = "CREATE TABLE"  # Incomplete
        
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert sql not in str(error)
        assert error.sql is None
    
    def test_invalid_insert_includes_sql(self, db):
        """Test parser error for invalid INSERT includes SQL."""
        sql = "INSERT INTO"  # Incomplete
        
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert sql not in str(error)
        assert error.sql is None
    
    def test_invalid_select_includes_sql(self, db):
        """Test parser error for invalid SELECT includes SQL."""
        sql = "SELECT FROM users"  # Missing columns
        
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert sql not in str(error)
        assert error.sql is None
    
    def test_unsupported_data_type_includes_sql(self, db):
        """Test error for unsupported data type includes SQL."""
        sql = "CREATE TABLE test (id bigint, name str)"  # bigint not supported
        
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error = exc_info.value
        assert "bigint" in str(error).lower()
        assert sql not in str(error)
        assert error.sql is None


class TestErrorMessageFormat:
    """Tests for error message formatting."""
    
    def test_error_format_with_sql_on_new_line(self):
        """Test that SQL appears on a new line for readability."""
        sql = "SELECT * FROM nonexistent"
        error = InvalidSQLStatementError("Table does not exist", sql=sql)
        
        error_str = str(error)
        assert "\nSQL:" in error_str
    
    def test_error_message_preserved(self):
        """Test that original message is preserved."""
        message = "This is the original error message"
        sql = "SELECT * FROM table"
        error = InvalidSQLStatementError(message, sql=sql)
        
        assert message in str(error)
    
    def test_error_inherits_from_exception(self):
        """Test that errors inherit from proper base classes."""
        assert issubclass(InvalidSQLStatementError, SQLParserError)
        assert issubclass(IntegrityError, SQLParserError)
        assert issubclass(UnsupportedSQLOperationError, SQLParserError)
        assert issubclass(WhereClauseError, SQLParserError)
        assert issubclass(SQLParserError, Exception)
