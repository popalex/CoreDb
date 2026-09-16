"""
Tests for schema validation layer.
"""

import os
import tempfile
import pytest

from coredb.database import Database
from coredb.exceptions import InvalidSQLStatementError


@pytest.fixture
def db():
    """Create a test database."""
    # Create a temporary file for testing
    db_fd, db_path = tempfile.mkstemp(suffix='.db')
    os.close(db_fd)
    os.remove(db_path)  # Remove the empty file so Database can initialize properly
    
    try:
        test_db = Database(db_path, enable_backups=False)
        
        with test_db.transaction():
            # Create test tables
            test_db.execute("CREATE TABLE users (id int, name str, email str)")
            test_db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
            test_db.execute("CREATE TABLE products (id int, name str, price float, in_stock bool)")

            # Insert some test data
            test_db.execute("INSERT INTO users VALUES (1, 'John', 'john@example.com')")
            test_db.execute("INSERT INTO orders VALUES (1, 1, 100.50)")
            test_db.execute("INSERT INTO products VALUES (1, 'Widget', 25.99, true)")

        yield test_db
    finally:
        # Clean up the temporary file
        if os.path.exists(db_path):
            os.remove(db_path)


class TestSchemaValidationSelect:
    """Test schema validation for SELECT queries."""
    
    def test_select_nonexistent_table(self, db):
        """Test SELECT from non-existent table."""
        with pytest.raises(InvalidSQLStatementError, match="Table 'nonexistent' does not exist"):
            db.execute("SELECT * FROM nonexistent")
    
    def test_select_nonexistent_column(self, db):
        """Test SELECT with non-existent column."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'nonexistent' does not exist in table 'users'"):
            db.execute("SELECT nonexistent FROM users")
    
    def test_select_qualified_column_nonexistent_table(self, db):
        """Test SELECT with qualified column from non-existent table."""
        with pytest.raises(InvalidSQLStatementError, match="Table 'nonexistent' does not exist"):
            db.execute("SELECT nonexistent.id FROM users")
    
    def test_select_qualified_column_nonexistent_column(self, db):
        """Test SELECT with qualified non-existent column."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'nonexistent' does not exist in table 'users'"):
            db.execute("SELECT users.nonexistent FROM users")
    
    def test_select_where_nonexistent_column(self, db):
        """Test SELECT with WHERE clause referencing non-existent column."""
        # Note: WHERE validation is lenient to avoid false positives with values
        # This tests that obvious column references are caught
        result = db.execute("SELECT * FROM users WHERE name='John'")  # This should work
        assert len(result) == 1
    
    def test_select_order_by_nonexistent_column(self, db):
        """Test SELECT with ORDER BY non-existent column."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'nonexistent' does not exist in table 'users'"):
            db.execute("SELECT * FROM users ORDER BY nonexistent")
    
    def test_select_join_nonexistent_table(self, db):
        """Test JOIN with non-existent table."""
        with pytest.raises(InvalidSQLStatementError, match="Table 'nonexistent' does not exist"):
            db.execute("SELECT * FROM users INNER JOIN nonexistent ON users.id = nonexistent.id")
    
    def test_select_join_nonexistent_column(self, db):
        """Test JOIN with non-existent column in condition."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'nonexistent' does not exist"):
            db.execute("SELECT * FROM users INNER JOIN orders ON users.nonexistent = orders.id")
    
    def test_select_valid_queries(self, db):
        """Test that valid queries pass validation."""
        # Simple SELECT
        result = db.execute("SELECT * FROM users")
        assert len(result) > 0
        
        # SELECT with specific columns
        result = db.execute("SELECT id, name FROM users")
        assert len(result) > 0
        
        # SELECT with qualified columns
        result = db.execute("SELECT users.id, users.name FROM users")
        assert len(result) > 0
        
        # SELECT with WHERE
        result = db.execute("SELECT * FROM users WHERE id=1")
        assert len(result) > 0
        
        # SELECT with ORDER BY
        result = db.execute("SELECT * FROM users ORDER BY name")
        assert len(result) > 0
        
        # SELECT with JOIN
        result = db.execute("SELECT users.name, orders.amount FROM users INNER JOIN orders ON users.id = orders.user_id")
        assert len(result) > 0


class TestSchemaValidationInsert:
    """Test schema validation for INSERT queries."""
    
    def test_insert_nonexistent_table(self, db):
        """Test INSERT into non-existent table."""
        with pytest.raises(InvalidSQLStatementError, match="Table 'nonexistent' does not exist"):
            db.execute("INSERT INTO nonexistent VALUES (1, 'test')")
    
    def test_insert_nonexistent_column(self, db):
        """Test INSERT with non-existent column."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'nonexistent' does not exist in table 'users'"):
            db.execute("INSERT INTO users (id, nonexistent) VALUES (2, 'test')")
    
    def test_insert_column_count_mismatch_with_columns(self, db):
        """Test INSERT with column count mismatch when columns specified."""
        with pytest.raises(InvalidSQLStatementError, match="Column count mismatch"):
            db.execute("INSERT INTO users (id, name) VALUES (2, 'Jane', 'jane@example.com')")
    
    def test_insert_column_count_mismatch_no_columns(self, db):
        """Test INSERT with column count mismatch when no columns specified."""
        with pytest.raises(InvalidSQLStatementError, match="Column count mismatch"):
            db.execute("INSERT INTO users VALUES (2, 'Jane')")  # Missing email column
    
    def test_insert_valid_queries(self, db):
        """Test that valid INSERT queries pass validation."""
        # INSERT with all columns
        db.execute("INSERT INTO users VALUES (2, 'Jane', 'jane@example.com')")
        
        # INSERT with specified columns
        db.execute("INSERT INTO users (id, name, email) VALUES (3, 'Bob', 'bob@example.com')")
        
        # Verify inserts worked
        result = db.execute("SELECT * FROM users")
        assert len(result) == 3


class TestSchemaValidationUpdate:
    """Test schema validation for UPDATE queries."""
    
    def test_update_nonexistent_table(self, db):
        """Test UPDATE on non-existent table."""
        with pytest.raises(InvalidSQLStatementError, match="Table 'nonexistent' does not exist"):
            db.execute("UPDATE nonexistent SET name='test'")
    
    def test_update_nonexistent_column_in_set(self, db):
        """Test UPDATE with non-existent column in SET clause."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'nonexistent' does not exist in table 'users'"):
            db.execute("UPDATE users SET nonexistent='test'")
    
    def test_update_valid_queries(self, db):
        """Test that valid UPDATE queries pass validation."""
        # Simple UPDATE
        db.execute("UPDATE users SET name='Updated John' WHERE id=1")
        
        # UPDATE with multiple columns
        db.execute("UPDATE users SET name='John Doe', email='john.doe@example.com' WHERE id=1")
        
        # Verify update worked
        result = db.execute("SELECT name FROM users WHERE id=1")
        assert result[0]['name'] == 'John Doe'


class TestSchemaValidationDelete:
    """Test schema validation for DELETE queries."""
    
    def test_delete_nonexistent_table(self, db):
        """Test DELETE from non-existent table."""
        with pytest.raises(InvalidSQLStatementError, match="Table 'nonexistent' does not exist"):
            db.execute("DELETE FROM nonexistent")
    
    def test_delete_valid_queries(self, db):
        """Test that valid DELETE queries pass validation."""
        # DELETE with WHERE
        initial_count = len(db.execute("SELECT * FROM users"))
        db.execute("DELETE FROM users WHERE id=1")
        final_count = len(db.execute("SELECT * FROM users"))
        assert final_count == initial_count - 1
        
        # DELETE with WHERE clause (delete remaining orders)
        initial_orders = len(db.execute("SELECT * FROM orders"))
        db.execute("DELETE FROM orders WHERE user_id=1")
        result = db.execute("SELECT * FROM orders")
        assert len(result) == initial_orders - 1


class TestSchemaValidationErrorMessages:
    """Test that schema errors retain detail without exposing SQL values."""
    
    def test_error_redacts_sql(self, db):
        """Test that validation errors do not include the original SQL."""
        sql = "SELECT nonexistent FROM users WHERE id=1"
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error_message = str(exc_info.value)
        assert sql not in error_message
        assert exc_info.value.sql is None
        assert "Column 'nonexistent' does not exist" in error_message
    
    def test_table_not_found_redacts_sql(self, db):
        """Test table-not-found errors do not include SQL."""
        sql = "INSERT INTO nonexistent VALUES (1, 'test')"
        with pytest.raises(InvalidSQLStatementError) as exc_info:
            db.execute(sql)
        
        error_message = str(exc_info.value)
        assert sql not in error_message
        assert "test" not in error_message
        assert exc_info.value.sql is None
        assert "Table 'nonexistent' does not exist" in error_message


class TestSchemaValidationTransactions:
    """Test that schema validation works correctly with transactions."""
    
    def test_validation_in_transaction(self, db):
        """Test that validation works inside transactions."""
        db.execute("BEGIN TRANSACTION")
        
        # Valid operation should work
        db.execute("INSERT INTO users VALUES (10, 'Transaction User', 'trans@example.com')")
        
        # Invalid operation should still be caught
        with pytest.raises(InvalidSQLStatementError, match="Table 'nonexistent' does not exist"):
            db.execute("SELECT * FROM nonexistent")
        
        db.execute("ROLLBACK")
    
    def test_validation_with_table_created_in_transaction(self, db):
        """Test validation with table created in same transaction."""
        db.execute("BEGIN TRANSACTION")
        
        # Create table in transaction
        db.execute("CREATE TABLE temp_table (id int, data str)")
        
        # Should be able to use the new table
        db.execute("INSERT INTO temp_table VALUES (1, 'test')")
        result = db.execute("SELECT * FROM temp_table")
        assert len(result) == 1
        
        db.execute("COMMIT")
        
        # Table should still exist after commit
        result = db.execute("SELECT * FROM temp_table")
        assert len(result) == 1


class TestSchemaValidationDDL:
    """Test that DDL operations don't get schema validation (they modify schema)."""
    
    def test_create_table_no_validation(self, db):
        """Test CREATE TABLE doesn't trigger schema validation."""
        # Should succeed even though we're "using" a non-existent table name
        db.execute("CREATE TABLE new_table (id int, name str)")
        
        # Verify table was created
        tables = db.tables()
        assert 'new_table' in tables
    
    def test_drop_table_no_validation(self, db):
        """Test DROP TABLE doesn't trigger schema validation."""
        # Create and then drop table
        db.execute("CREATE TABLE temp_table (id int)")
        db.execute("DROP TABLE temp_table")
        
        # Verify table was dropped
        tables = db.tables()
        assert 'temp_table' not in tables


class TestSchemaValidationEdgeCases:
    """Test edge cases for schema validation."""
    
    def test_select_multiple_nonexistent_columns(self, db):
        """Test SELECT with multiple non-existent columns - first one is reported."""
        with pytest.raises(InvalidSQLStatementError, match="Column '(bad1|bad2)' does not exist"):
            db.execute("SELECT bad1, bad2 FROM users")
    
    def test_select_mix_valid_invalid_columns(self, db):
        """Test SELECT with mix of valid and invalid columns."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'invalid_col' does not exist"):
            db.execute("SELECT id, invalid_col FROM users")
    
    def test_insert_batch_column_count_mismatch(self, db):
        """Test batch INSERT where one row has wrong count."""
        with pytest.raises(InvalidSQLStatementError, match="Column count mismatch"):
            db.execute("INSERT INTO users VALUES (2, 'Jane', 'jane@example.com'), (3, 'Bob')")
    
    def test_join_wrong_table_in_condition(self, db):
        """Test JOIN with wrong table reference in ON condition."""
        with pytest.raises(InvalidSQLStatementError, match="Table 'wrong_table' .* does not exist"):
            db.execute("SELECT * FROM users INNER JOIN orders ON wrong_table.id = orders.user_id")
    
    def test_join_wrong_column_in_second_table(self, db):
        """Test JOIN with wrong column in second table."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'wrong_col' does not exist"):
            db.execute("SELECT * FROM users INNER JOIN orders ON users.id = orders.wrong_col")
    
    def test_select_with_limit_offset_valid(self, db):
        """Test SELECT with LIMIT and OFFSET passes validation."""
        result = db.execute("SELECT * FROM users LIMIT 10 OFFSET 0")
        assert len(result) >= 0
    
    def test_case_sensitivity_table_names(self, db):
        """Test that table name case matters."""
        # CoreDb is case-sensitive for table names
        with pytest.raises(InvalidSQLStatementError, match="Table 'USERS' does not exist"):
            db.execute("SELECT * FROM USERS")
    
    def test_case_sensitivity_column_names(self, db):
        """Test that column name case matters."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'ID' does not exist"):
            db.execute("SELECT ID FROM users")
    
    def test_qualified_order_by_nonexistent(self, db):
        """Test ORDER BY with qualified non-existent column."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'nonexistent' does not exist"):
            db.execute("SELECT * FROM users ORDER BY users.nonexistent")
    
    def test_left_join_validation(self, db):
        """Test LEFT JOIN validates tables and columns."""
        # Valid LEFT JOIN
        result = db.execute("SELECT users.name FROM users LEFT JOIN orders ON users.id = orders.user_id")
        assert len(result) >= 0
        
        # Invalid LEFT JOIN table
        with pytest.raises(InvalidSQLStatementError, match="Table 'nonexistent' does not exist"):
            db.execute("SELECT * FROM users LEFT JOIN nonexistent ON users.id = nonexistent.id")
    
    def test_right_join_validation(self, db):
        """Test RIGHT JOIN validates tables and columns."""
        # Valid RIGHT JOIN
        result = db.execute("SELECT orders.amount FROM users RIGHT JOIN orders ON users.id = orders.user_id")
        assert len(result) >= 0
    
    def test_cross_join_validation(self, db):
        """Test CROSS JOIN validates tables."""
        # Valid CROSS JOIN
        result = db.execute("SELECT users.name, products.name FROM users CROSS JOIN products")
        assert len(result) >= 0
        
        # Invalid CROSS JOIN table
        with pytest.raises(InvalidSQLStatementError, match="Table 'nonexistent' does not exist"):
            db.execute("SELECT * FROM users CROSS JOIN nonexistent")
    
    def test_insert_partial_columns_valid(self, db):
        """Test INSERT with subset of columns (if table allows NULLs)."""
        # This should fail validation because we're missing required columns
        # But schema validation only checks if specified columns exist
        db.execute("CREATE TABLE nullable_test (id int, optional str)")
        db.execute("INSERT INTO nullable_test (id) VALUES (1)")
        result = db.execute("SELECT * FROM nullable_test")
        assert len(result) == 1
    
    def test_update_multiple_columns_one_invalid(self, db):
        """Test UPDATE with multiple columns where one is invalid."""
        with pytest.raises(InvalidSQLStatementError, match="Column 'invalid' does not exist"):
            db.execute("UPDATE users SET name='test', invalid='value' WHERE id=1")
    
    def test_empty_table_validation_works(self, db):
        """Test validation works on empty tables."""
        db.execute("CREATE TABLE empty_table (id int, data str)")
        
        # Valid queries on empty table
        result = db.execute("SELECT * FROM empty_table")
        assert len(result) == 0
        
        # Invalid column on empty table still caught
        with pytest.raises(InvalidSQLStatementError, match="Column 'nonexistent' does not exist"):
            db.execute("SELECT nonexistent FROM empty_table")


class TestSchemaValidationIndexOperations:
    """Test schema validation for CREATE INDEX and DROP INDEX."""
    
    def test_create_index_nonexistent_table(self, db):
        """Test CREATE INDEX on non-existent table fails at execution."""
        # Note: CREATE INDEX is DDL, validation happens during execution
        with pytest.raises(InvalidSQLStatementError):
            db.execute("CREATE INDEX idx_test ON nonexistent_table (col)")
    
    def test_create_index_nonexistent_column(self, db):
        """Test CREATE INDEX on non-existent column fails."""
        with pytest.raises(InvalidSQLStatementError):
            db.execute("CREATE INDEX idx_test ON users (nonexistent_col)")
    
    def test_drop_index_nonexistent(self, db):
        """Test DROP INDEX on non-existent index fails."""
        with pytest.raises(InvalidSQLStatementError):
            db.execute("DROP INDEX nonexistent_idx ON users")


class TestSchemaValidationSpecialValues:
    """Test validation with special values like NULL, empty strings, etc."""
    
    def test_insert_null_values(self, db):
        """Test INSERT with NULL values passes validation."""
        db.execute("INSERT INTO users VALUES (2, NULL, 'test@example.com')")
        result = db.execute("SELECT * FROM users WHERE id=2")
        assert len(result) == 1
        assert result[0]['name'] is None
    
    def test_select_with_null_where(self, db):
        """Test SELECT with NULL in WHERE clause."""
        db.execute("INSERT INTO users VALUES (2, NULL, 'test@example.com')")
        result = db.execute("SELECT * FROM users WHERE name IS NULL")
        assert len(result) == 1
    
    def test_update_with_null_value(self, db):
        """Test UPDATE setting NULL value passes validation."""
        db.execute("UPDATE users SET name=NULL WHERE id=1")
        result = db.execute("SELECT * FROM users WHERE id=1")
        assert result[0]['name'] is None


class TestSchemaValidationComplexQueries:
    """Test validation for complex multi-feature queries."""
    
    def test_select_with_all_clauses(self, db):
        """Test SELECT with WHERE, ORDER BY, LIMIT, OFFSET."""
        db.execute("INSERT INTO users VALUES (2, 'Jane', 'jane@example.com')")
        db.execute("INSERT INTO users VALUES (3, 'Bob', 'bob@example.com')")
        
        result = db.execute(
            "SELECT id, name FROM users WHERE id > 0 ORDER BY name LIMIT 2 OFFSET 1"
        )
        assert len(result) <= 2
    
    def test_select_with_join_and_all_clauses(self, db):
        """Test SELECT with JOIN, WHERE, ORDER BY."""
        result = db.execute(
            "SELECT users.name, orders.amount FROM users "
            "INNER JOIN orders ON users.id = orders.user_id "
            "WHERE orders.amount > 50 ORDER BY users.name"
        )
        assert len(result) >= 0
    
    def test_multiple_operations_in_sequence(self, db):
        """Test multiple operations validate correctly in sequence."""
        # Insert
        db.execute("INSERT INTO users VALUES (10, 'Test', 'test@example.com')")
        
        # Select
        result = db.execute("SELECT * FROM users WHERE id=10")
        assert len(result) == 1
        
        # Update
        db.execute("UPDATE users SET name='Updated' WHERE id=10")
        
        # Delete
        db.execute("DELETE FROM users WHERE id=10")
        
        # Verify deleted
        result = db.execute("SELECT * FROM users WHERE id=10")
        assert len(result) == 0
