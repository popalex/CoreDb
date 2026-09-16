"""
Comprehensive tests for the centralized type system.

Tests cover:
- Type casting for all supported types (int, float, str, bool)
- NULL handling
- Type conversion edge cases
- Constraint validation (NOT NULL, UNIQUE, PRIMARY KEY)
- Error handling for invalid type conversions
"""

import os
import pytest

from coredb.database import Database
from coredb.exceptions import IntegrityError, InvalidSQLStatementError

DB_NAME = 'test_type_system.db'

@pytest.fixture
def db():
    """Create a clean database for each test."""
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME, enable_backups=False)
    yield db
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)


class TestTypeCasting:
    """Test type casting functionality."""
    
    def test_cast_string_to_int(self, db):
        """Test casting string values to int."""
        db.execute("CREATE TABLE test (id int, value int)")
        db.execute("INSERT INTO test VALUES (1, '42')")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, 42)]
        assert isinstance(result[0]['value'], int)
    
    def test_cast_string_to_float(self, db):
        """Test casting string values to float."""
        db.execute("CREATE TABLE test (id int, value float)")
        db.execute("INSERT INTO test VALUES (1, '3.14')")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, 3.14)]
        assert isinstance(result[0]['value'], float)
    
    def test_cast_int_to_float(self, db):
        """Test casting int values to float."""
        db.execute("CREATE TABLE test (id int, value float)")
        db.execute("INSERT INTO test VALUES (1, 42)")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, 42.0)]
        assert isinstance(result[0]['value'], float)
    
    def test_cast_bool_to_int(self, db):
        """Test casting boolean to int."""
        db.execute("CREATE TABLE test (id int, flag int)")
        # Note: SQL parser doesn't support boolean literals yet, 
        # so we test the internal method directly
        casted = db.type_system.cast_value(True, 'int', 'flag')
        assert casted == 1
        casted = db.type_system.cast_value(False, 'int', 'flag')
        assert casted == 0
    
    def test_cast_to_string(self, db):
        """Test that everything can be cast to string."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 123)")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, '123')]
        assert isinstance(result[0]['value'], str)


class TestNullHandling:
    """Test NULL value handling."""
    
    def test_null_keyword_uppercase(self, db):
        """Test NULL keyword in uppercase."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, NULL)")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, None)]
    
    def test_null_keyword_lowercase(self, db):
        """Test NULL keyword in lowercase."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, null)")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, None)]
    
    def test_null_with_quotes(self, db):
        """Test quoted 'NULL' remains a string value."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'NULL')")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, 'NULL')]
    
    def test_null_in_update(self, db):
        """Test updating a value to NULL."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'test')")
        db.execute("UPDATE test SET value=NULL WHERE id=1")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, None)]


class TestTypeConversionErrors:
    """Test error handling for invalid type conversions."""
    
    def test_invalid_string_to_int(self, db):
        """Test that invalid string to int conversion raises error."""
        db.execute("CREATE TABLE test (id int, value int)")
        with pytest.raises(InvalidSQLStatementError, match="Cannot convert"):
            db.execute("INSERT INTO test VALUES (1, 'abc')")
    
    def test_invalid_string_to_float(self, db):
        """Test that invalid string to float conversion raises error."""
        db.execute("CREATE TABLE test (id int, value float)")
        with pytest.raises(InvalidSQLStatementError, match="Cannot convert"):
            db.execute("INSERT INTO test VALUES (1, 'not_a_number')")
    
    def test_empty_string_to_int(self, db):
        """Test that empty string cannot be converted to int."""
        db.execute("CREATE TABLE test (id int, value int)")
        with pytest.raises(InvalidSQLStatementError, match="Empty string"):
            db.execute("INSERT INTO test VALUES (1, '')")
    
    def test_empty_string_to_float(self, db):
        """Test that empty string cannot be converted to float."""
        db.execute("CREATE TABLE test (id int, value float)")
        with pytest.raises(InvalidSQLStatementError, match="Empty string"):
            db.execute("INSERT INTO test VALUES (1, '')")


class TestNotNullConstraint:
    """Test NOT NULL constraint validation."""
    
    def test_not_null_on_insert(self, db):
        """Test NOT NULL constraint prevents NULL inserts."""
        db.execute("CREATE TABLE test (id int not null, value str)")
        with pytest.raises(InvalidSQLStatementError, match="cannot be NULL"):
            db.execute("INSERT INTO test VALUES (NULL, 'test')")
    
    def test_not_null_on_update(self, db):
        """Test NOT NULL constraint prevents NULL updates."""
        db.execute("CREATE TABLE test (id int not null, value str)")
        db.execute("INSERT INTO test VALUES (1, 'test')")
        with pytest.raises(InvalidSQLStatementError, match="cannot be NULL"):
            db.execute("UPDATE test SET id=NULL WHERE id=1")
    
    def test_not_null_allows_non_null(self, db):
        """Test NOT NULL constraint allows non-NULL values."""
        db.execute("CREATE TABLE test (id int not null, value str not null)")
        db.execute("INSERT INTO test VALUES (1, 'test')")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, 'test')]


class TestUniqueConstraint:
    """Test UNIQUE constraint validation."""
    
    def test_unique_prevents_duplicate_insert(self, db):
        """Test UNIQUE constraint prevents duplicate values on insert."""
        db.execute("CREATE TABLE test (id int, email str unique)")
        db.execute("INSERT INTO test VALUES (1, 'test@example.com')")
        with pytest.raises(IntegrityError, match="UNIQUE constraint violated"):
            db.execute("INSERT INTO test VALUES (2, 'test@example.com')")
    
    def test_unique_prevents_duplicate_update(self, db):
        """Test UNIQUE constraint prevents duplicate values on update."""
        db.execute("CREATE TABLE test (id int, email str unique)")
        db.execute("INSERT INTO test VALUES (1, 'user1@example.com')")
        db.execute("INSERT INTO test VALUES (2, 'user2@example.com')")
        with pytest.raises(IntegrityError, match="UNIQUE constraint violated"):
            db.execute("UPDATE test SET email='user1@example.com' WHERE id=2")
    
    def test_unique_allows_null_values(self, db):
        """Test UNIQUE constraint allows multiple NULL values."""
        db.execute("CREATE TABLE test (id int, email str unique)")
        db.execute("INSERT INTO test VALUES (1, NULL)")
        db.execute("INSERT INTO test VALUES (2, NULL)")
        result = db.execute("SELECT * FROM test")
        assert len(result) == 2
    
    def test_unique_allows_update_to_same_value(self, db):
        """Test UNIQUE constraint allows updating a row to its current value."""
        db.execute("CREATE TABLE test (id int, email str unique)")
        db.execute("INSERT INTO test VALUES (1, 'test@example.com')")
        # This should work - updating to the same value
        db.execute("UPDATE test SET email='test@example.com' WHERE id=1")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, 'test@example.com')]

    def test_multi_row_update_cannot_create_duplicate_unique_values(self, db):
        db.execute("CREATE TABLE test (id int, email str unique)")
        db.execute("INSERT INTO test VALUES (1, 'one@example.com'), (2, 'two@example.com')")

        with pytest.raises(IntegrityError, match="UNIQUE constraint"):
            db.execute("UPDATE test SET email='same@example.com'")

        assert db.execute("SELECT * FROM test ORDER BY id") == [
            (1, 'one@example.com'),
            (2, 'two@example.com'),
        ]

    def test_failed_batch_insert_is_atomic(self, db):
        db.execute("CREATE TABLE test (id int primary key, email str)")

        with pytest.raises(IntegrityError, match="Primary key"):
            db.execute(
                "INSERT INTO test VALUES "
                "(1, 'one@example.com'), (1, 'duplicate@example.com')"
            )

        assert db.execute("SELECT * FROM test") == []

    def test_failed_batch_insert_is_statement_atomic_inside_transaction(self, db):
        db.execute("CREATE TABLE test (id int primary key, email str)")
        db.execute("BEGIN TRANSACTION")

        with pytest.raises(IntegrityError, match="Primary key"):
            db.execute(
                "INSERT INTO test VALUES "
                "(1, 'one@example.com'), (1, 'duplicate@example.com')"
            )

        assert db.execute("SELECT * FROM test") == []
        assert db.transactions.is_in_transaction()
        db.execute("ROLLBACK")


class TestPrimaryKeyConstraint:
    """Test PRIMARY KEY constraint validation."""
    
    def test_primary_key_prevents_null(self, db):
        """Test PRIMARY KEY prevents NULL values."""
        db.execute("CREATE TABLE test (id int primary key, value str)")
        with pytest.raises(IntegrityError, match="Primary key.*cannot be NULL"):
            db.execute("INSERT INTO test VALUES (NULL, 'test')")
    
    def test_primary_key_prevents_duplicates(self, db):
        """Test PRIMARY KEY prevents duplicate values."""
        db.execute("CREATE TABLE test (id int primary key, value str)")
        db.execute("INSERT INTO test VALUES (1, 'test1')")
        with pytest.raises(IntegrityError, match="Primary key violation"):
            db.execute("INSERT INTO test VALUES (1, 'test2')")
    
    def test_primary_key_update_prevents_duplicates(self, db):
        """Test PRIMARY KEY prevents duplicates on update."""
        db.execute("CREATE TABLE test (id int primary key, value str)")
        db.execute("INSERT INTO test VALUES (1, 'test1')")
        db.execute("INSERT INTO test VALUES (2, 'test2')")
        with pytest.raises(IntegrityError, match="Primary key violation"):
            db.execute("UPDATE test SET id=1 WHERE id=2")
    
    def test_primary_key_allows_update_to_new_value(self, db):
        """Test PRIMARY KEY allows updating to a new unique value."""
        db.execute("CREATE TABLE test (id int primary key, value str)")
        db.execute("INSERT INTO test VALUES (1, 'test1')")
        db.execute("UPDATE test SET id=99 WHERE id=1")
        result = db.execute("SELECT * FROM test")
        assert result == [(99, 'test1')]


class TestComplexScenarios:
    """Test complex type system scenarios."""
    
    def test_multiple_constraints(self, db):
        """Test column with multiple constraints."""
        db.execute("CREATE TABLE test (id int primary key, email str unique not null)")
        
        # Should work
        db.execute("INSERT INTO test VALUES (1, 'user1@example.com')")
        
        # NOT NULL violation
        with pytest.raises(InvalidSQLStatementError, match="cannot be NULL"):
            db.execute("INSERT INTO test VALUES (2, NULL)")
        
        # UNIQUE violation
        with pytest.raises(IntegrityError, match="UNIQUE constraint"):
            db.execute("INSERT INTO test VALUES (2, 'user1@example.com')")
        
        # PRIMARY KEY violation
        with pytest.raises(IntegrityError, match="Primary key"):
            db.execute("INSERT INTO test VALUES (1, 'user2@example.com')")
    
    def test_type_coercion_with_constraints(self, db):
        """Test type coercion works with constraint validation."""
        db.execute("CREATE TABLE test (id int primary key, score int not null)")
        
        # String should be cast to int
        db.execute("INSERT INTO test VALUES ('1', '100')")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, 100)]
        assert all(isinstance(val, int) for val in result[0].values())
    
    def test_update_multiple_columns_with_types(self, db):
        """Test updating multiple columns with different types."""
        db.execute("CREATE TABLE test (id int, name str, score int, ratio float)")
        db.execute("INSERT INTO test VALUES (1, 'Alice', 100, 0.5)")
        
        # Update with type casting
        db.execute("UPDATE test SET name='Bob', score='200', ratio='0.75' WHERE id=1")
        result = db.execute("SELECT * FROM test")
        assert result == [(1, 'Bob', 200, 0.75)]
    
    def test_batch_insert_with_type_validation(self, db):
        """Test batch insert with type casting and validation."""
        db.execute("CREATE TABLE test (id int primary key, value int)")
        db.execute("INSERT INTO test VALUES (1, '10'), (2, '20'), (3, '30')")
        
        result = db.execute("SELECT * FROM test")
        assert len(result) == 3
        assert all(isinstance(row['value'], int) for row in result)


class TestInternalMethods:
    """Test internal type system methods directly."""
    
    def test_get_column_metadata(self, db):
        """Test get_column_metadata retrieves correct metadata."""
        db.execute("CREATE TABLE test (id int primary key, email str unique not null)")
        
        current_state = db.transactions.get_current_state()
        
        metadata = db.type_system.get_column_metadata('test', 'id', current_state)
        assert metadata['type'] == 'int'
        assert metadata['primary_key'] is True
        
        metadata = db.type_system.get_column_metadata('test', 'email', current_state)
        assert metadata['type'] == 'str'
        assert metadata['unique'] is True
        assert metadata['not_null'] is True
    
    def test_get_column_metadata_invalid_table(self, db):
        """Test get_column_metadata raises error for invalid table."""
        current_state = db.transactions.get_current_state()
        
        with pytest.raises(InvalidSQLStatementError, match="does not exist"):
            db.type_system.get_column_metadata('nonexistent', 'id', current_state)
    
    def test_get_column_metadata_invalid_column(self, db):
        """Test get_column_metadata raises error for invalid column."""
        db.execute("CREATE TABLE test (id int)")
        current_state = db.transactions.get_current_state()
        
        with pytest.raises(InvalidSQLStatementError, match="does not exist"):
            db.type_system.get_column_metadata('test', 'nonexistent', current_state)
    
    def test_cast_value_bool_variations(self, db):
        """Test cast_value handles various boolean representations."""
        # True values
        for val in ['true', 'True', 'TRUE', 't', 'T', 'yes', 'Yes', 'y', 'Y', '1', 1, True]:
            result = db.type_system.cast_value(val, 'bool')
            assert result is True, f"Failed for {val}"
        
        # False values
        for val in ['false', 'False', 'FALSE', 'f', 'F', 'no', 'No', 'n', 'N', '0', 0, False, '']:
            result = db.type_system.cast_value(val, 'bool')
            assert result is False, f"Failed for {val}"
    
    def test_cast_value_preserves_types(self, db):
        """Test cast_value preserves correct Python types."""
        assert type(db.type_system.cast_value('42', 'int')) is int
        assert type(db.type_system.cast_value('3.14', 'float')) is float
        assert type(db.type_system.cast_value(42, 'str')) is str
        assert type(db.type_system.cast_value('true', 'bool')) is bool
