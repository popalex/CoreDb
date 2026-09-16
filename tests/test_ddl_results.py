"""
Tests for DDL Result Objects (Phase 3).

This test suite verifies that DDL operations (CREATE TABLE, DROP TABLE, CREATE INDEX, DROP INDEX)
return proper result objects with correct properties and behaviors.
"""

import os
import pytest

from coredb.database import Database
from coredb.result import CreateTableResult, DropTableResult, CreateIndexResult, DropIndexResult


DB_NAME = 'test_ddl_results.db'


@pytest.fixture
def db():
    """Create a fresh database for each test."""
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME)
    yield db
    # Cleanup after test
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)


class TestCreateTableResult:
    """Test CreateTableResult object."""
    
    def test_create_table_returns_result_object(self, db):
        """Verify CREATE TABLE returns CreateTableResult."""
        result = db.execute("CREATE TABLE users (id int, name str, email str)")
        assert isinstance(result, CreateTableResult)
    
    def test_create_table_result_properties(self, db):
        """Verify CreateTableResult has correct properties."""
        result = db.execute("CREATE TABLE users (id int, name str, email str)")
        assert result.table_name == "users"
        assert result.columns_created == 3
    
    def test_create_table_with_constraints(self, db):
        """Verify CreateTableResult works with constraints."""
        result = db.execute("CREATE TABLE products (id int PRIMARY KEY, name str NOT NULL, price float)")
        assert result.table_name == "products"
        assert result.columns_created == 3
    
    def test_create_table_single_column(self, db):
        """Verify CreateTableResult with single column."""
        result = db.execute("CREATE TABLE simple (id int)")
        assert result.table_name == "simple"
        assert result.columns_created == 1
    
    def test_create_table_many_columns(self, db):
        """Verify CreateTableResult with many columns."""
        result = db.execute("CREATE TABLE wide (col1 int, col2 str, col3 float, col4 str, col5 int, col6 bool)")
        assert result.table_name == "wide"
        assert result.columns_created == 6
    
    def test_create_table_result_repr(self, db):
        """Verify CreateTableResult __repr__ is informative."""
        result = db.execute("CREATE TABLE users (id int, name str)")
        repr_str = repr(result)
        assert "CreateTableResult" in repr_str
        assert "users" in repr_str
        assert "2" in repr_str
    
    def test_create_table_result_equality(self, db):
        """Verify CreateTableResult equality comparison."""
        result1 = db.execute("CREATE TABLE users (id int, name str)")
        result2 = CreateTableResult(table_name="users", columns_created=2)
        assert result1 == result2
    
    def test_create_table_result_not_equal_to_none(self, db):
        """Verify CreateTableResult is not equal to None (backward compatibility)."""
        result = db.execute("CREATE TABLE users (id int, name str)")
        assert result != None  # noqa: E711 - exercise the result equality contract
        assert not (result == None)  # noqa: E711 - exercise equality with None
    
    def test_create_table_result_is_truthy(self, db):
        """Verify CreateTableResult is truthy."""
        result = db.execute("CREATE TABLE users (id int, name str)")
        assert bool(result) is True
        assert result  # Can be used in if statements
    
    def test_create_table_via_direct_api(self, db):
        """Verify db.create_table() returns CreateTableResult."""
        result = db.create_table("users", [("id", int, False, False, False), ("name", str, False, False, False)])
        assert isinstance(result, CreateTableResult)
        assert result.table_name == "users"
        assert result.columns_created == 2


class TestDropTableResult:
    """Test DropTableResult object."""
    
    def test_drop_table_returns_result_object(self, db):
        """Verify DROP TABLE returns DropTableResult."""
        db.execute("CREATE TABLE users (id int, name str)")
        result = db.execute("DROP TABLE users")
        assert isinstance(result, DropTableResult)
    
    def test_drop_table_result_properties(self, db):
        """Verify DropTableResult has correct properties."""
        db.execute("CREATE TABLE users (id int, name str)")
        result = db.execute("DROP TABLE users")
        assert result.table_name == "users"
    
    def test_drop_table_result_repr(self, db):
        """Verify DropTableResult __repr__ is informative."""
        db.execute("CREATE TABLE users (id int, name str)")
        result = db.execute("DROP TABLE users")
        repr_str = repr(result)
        assert "DropTableResult" in repr_str
        assert "users" in repr_str
    
    def test_drop_table_result_equality(self, db):
        """Verify DropTableResult equality comparison."""
        db.execute("CREATE TABLE users (id int, name str)")
        result1 = db.execute("DROP TABLE users")
        result2 = DropTableResult(table_name="users")
        assert result1 == result2
    
    def test_drop_table_result_not_equal_to_none(self, db):
        """Verify DropTableResult is not equal to None (backward compatibility)."""
        db.execute("CREATE TABLE users (id int, name str)")
        result = db.execute("DROP TABLE users")
        assert result != None  # noqa: E711 - exercise the result equality contract
        assert not (result == None)  # noqa: E711 - exercise equality with None
    
    def test_drop_table_result_is_truthy(self, db):
        """Verify DropTableResult is truthy."""
        db.execute("CREATE TABLE users (id int, name str)")
        result = db.execute("DROP TABLE users")
        assert bool(result) is True
        assert result
    
    def test_drop_table_via_direct_api(self, db):
        """Verify db.drop_table() returns DropTableResult."""
        db.create_table("users", [("id", int, False, False, False)])
        result = db.drop_table("users")
        assert isinstance(result, DropTableResult)
        assert result.table_name == "users"


class TestCreateIndexResult:
    """Test CreateIndexResult object."""
    
    def test_create_index_returns_result_object(self, db):
        """Verify CREATE INDEX returns CreateIndexResult."""
        db.execute("CREATE TABLE users (id int, name str, email str)")
        result = db.execute("CREATE INDEX idx_name ON users (name)")
        assert isinstance(result, CreateIndexResult)
    
    def test_create_index_result_properties(self, db):
        """Verify CreateIndexResult has correct properties."""
        db.execute("CREATE TABLE users (id int, name str, email str)")
        result = db.execute("CREATE INDEX idx_name ON users (name)")
        assert result.index_name == "idx_name"
        assert result.table_name == "users"
        assert result.column_name == "name"
    
    def test_create_index_auto_generated_name(self, db):
        """Verify CreateIndexResult with auto-generated index name."""
        db.execute("CREATE TABLE users (id int, email str)")
        # When no index name is provided via direct API, it auto-generates
        result = db.create_index("users", "email")
        assert result.index_name == "users_email_idx"
        assert result.table_name == "users"
        assert result.column_name == "email"
    
    def test_create_index_result_repr(self, db):
        """Verify CreateIndexResult __repr__ is informative."""
        db.execute("CREATE TABLE users (id int, name str)")
        result = db.execute("CREATE INDEX idx_name ON users (name)")
        repr_str = repr(result)
        assert "CreateIndexResult" in repr_str
        assert "idx_name" in repr_str
        assert "users" in repr_str
        assert "name" in repr_str
    
    def test_create_index_result_equality(self, db):
        """Verify CreateIndexResult equality comparison."""
        db.execute("CREATE TABLE users (id int, name str)")
        result1 = db.execute("CREATE INDEX idx_name ON users (name)")
        result2 = CreateIndexResult(index_name="idx_name", table_name="users", column_name="name")
        assert result1 == result2
    
    def test_create_index_result_not_equal_to_none(self, db):
        """Verify CreateIndexResult is not equal to None (backward compatibility)."""
        db.execute("CREATE TABLE users (id int, name str)")
        result = db.execute("CREATE INDEX idx_name ON users (name)")
        assert result != None  # noqa: E711 - exercise the result equality contract
        assert not (result == None)  # noqa: E711 - exercise equality with None
    
    def test_create_index_result_is_truthy(self, db):
        """Verify CreateIndexResult is truthy."""
        db.execute("CREATE TABLE users (id int, name str)")
        result = db.execute("CREATE INDEX idx_name ON users (name)")
        assert bool(result) is True
        assert result
    
    def test_create_index_via_direct_api(self, db):
        """Verify db.create_index() returns CreateIndexResult."""
        db.create_table("users", [("id", int, False, False, False), ("email", str, False, False, False)])
        result = db.create_index("users", "email", "idx_email")
        assert isinstance(result, CreateIndexResult)
        assert result.index_name == "idx_email"
        assert result.table_name == "users"
        assert result.column_name == "email"
    
    def test_create_multiple_indexes(self, db):
        """Verify multiple indexes return correct results."""
        db.execute("CREATE TABLE users (id int, name str, email str)")
        result1 = db.execute("CREATE INDEX idx_name ON users (name)")
        result2 = db.execute("CREATE INDEX idx_email ON users (email)")
        
        assert result1.index_name == "idx_name"
        assert result1.column_name == "name"
        assert result2.index_name == "idx_email"
        assert result2.column_name == "email"


class TestDropIndexResult:
    """Test DropIndexResult object."""
    
    def test_drop_index_returns_result_object(self, db):
        """Verify DROP INDEX returns DropIndexResult."""
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("CREATE INDEX idx_name ON users (name)")
        result = db.execute("DROP INDEX idx_name ON users")
        assert isinstance(result, DropIndexResult)
    
    def test_drop_index_result_properties(self, db):
        """Verify DropIndexResult has correct properties."""
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("CREATE INDEX idx_name ON users (name)")
        result = db.execute("DROP INDEX idx_name ON users")
        assert result.index_name == "idx_name"
    
    def test_drop_index_result_repr(self, db):
        """Verify DropIndexResult __repr__ is informative."""
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("CREATE INDEX idx_name ON users (name)")
        result = db.execute("DROP INDEX idx_name ON users")
        repr_str = repr(result)
        assert "DropIndexResult" in repr_str
        assert "idx_name" in repr_str
    
    def test_drop_index_result_equality(self, db):
        """Verify DropIndexResult equality comparison."""
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("CREATE INDEX idx_name ON users (name)")
        result1 = db.execute("DROP INDEX idx_name ON users")
        result2 = DropIndexResult(index_name="idx_name")
        assert result1 == result2
    
    def test_drop_index_result_not_equal_to_none(self, db):
        """Verify DropIndexResult is not equal to None (backward compatibility)."""
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("CREATE INDEX idx_name ON users (name)")
        result = db.execute("DROP INDEX idx_name ON users")
        assert result != None  # noqa: E711 - exercise the result equality contract
        assert not (result == None)  # noqa: E711 - exercise equality with None
    
    def test_drop_index_result_is_truthy(self, db):
        """Verify DropIndexResult is truthy."""
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("CREATE INDEX idx_name ON users (name)")
        result = db.execute("DROP INDEX idx_name ON users")
        assert bool(result) is True
        assert result
    
    def test_drop_index_via_direct_api(self, db):
        """Verify db.drop_index() returns DropIndexResult."""
        db.create_table("users", [("id", int, False, False, False), ("name", str, False, False, False)])
        db.create_index("users", "name", "idx_name")
        result = db.drop_index("idx_name")
        assert isinstance(result, DropIndexResult)
        assert result.index_name == "idx_name"


class TestDDLResultsInTransactions:
    """Test DDL result objects work correctly within transactions."""
    
    def test_create_table_in_transaction_returns_result(self, db):
        """Verify CREATE TABLE in transaction returns result."""
        db.execute("BEGIN TRANSACTION")
        result = db.execute("CREATE TABLE users (id int, name str)")
        assert isinstance(result, CreateTableResult)
        assert result.table_name == "users"
        db.execute("COMMIT")
    
    def test_create_index_in_transaction_returns_result(self, db):
        """Verify CREATE INDEX in transaction returns result."""
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("BEGIN TRANSACTION")
        result = db.execute("CREATE INDEX idx_name ON users (name)")
        assert isinstance(result, CreateIndexResult)
        assert result.index_name == "idx_name"
        db.execute("COMMIT")
    
    def test_drop_operations_in_transaction_return_results(self, db):
        """Verify DROP operations in transaction return results."""
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("CREATE INDEX idx_name ON users (name)")
        
        db.execute("BEGIN TRANSACTION")
        drop_idx_result = db.execute("DROP INDEX idx_name ON users")
        drop_tbl_result = db.execute("DROP TABLE users")
        
        assert isinstance(drop_idx_result, DropIndexResult)
        assert isinstance(drop_tbl_result, DropTableResult)
        
        db.execute("COMMIT")
    
    def test_rollback_still_returns_result_objects(self, db):
        """Verify result objects are returned even if transaction is rolled back."""
        db.execute("BEGIN TRANSACTION")
        result = db.execute("CREATE TABLE temp (id int)")
        assert isinstance(result, CreateTableResult)
        
        db.execute("ROLLBACK")
        # Table shouldn't exist after rollback
        assert "temp" not in db.tables()


class TestDDLResultsBackwardCompatibility:
    """Test backward compatibility of DDL result objects."""
    
    def test_old_code_checking_none_still_works(self, db):
        """Verify old code that checked for None still works."""
        result = db.execute("CREATE TABLE users (id int, name str)")
        
        # Old code might have done: if result is None:
        # This should be False now
        if result is None:
            pytest.fail("Result should not be None")
        
        # Or: if not result: (this should pass because result is truthy)
        if not result:
            pytest.fail("Result should be truthy")
    
    def test_result_can_be_ignored(self, db):
        """Verify DDL operations can still be called without using the result."""
        # This is common in existing code - just execute without capturing result
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("CREATE INDEX idx_name ON users (name)")
        db.execute("DROP INDEX idx_name ON users")
        db.execute("DROP TABLE users")
        
        # No assertions needed - just verify it doesn't raise errors
