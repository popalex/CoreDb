"""
Tests for Transaction Result Objects (Phase 4).

This test suite verifies that transaction operations (BEGIN/COMMIT/ROLLBACK)
return proper TransactionResult objects with correct properties and behaviors.
"""

import os
import pytest

from coredb.database import Database
from coredb.result import TransactionResult
from coredb.exceptions import InvalidSQLStatementError


DB_NAME = 'test_transaction_results.db'


@pytest.fixture
def db():
    """Create a fresh database for each test."""
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME)
    db.execute("CREATE TABLE users (id int, name str, email str)")
    yield db
    # Cleanup after test
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)


class TestBeginTransactionResult:
    """Test BEGIN TRANSACTION result object."""
    
    def test_begin_returns_result_object(self, db):
        """Verify BEGIN TRANSACTION returns TransactionResult."""
        result = db.execute("BEGIN TRANSACTION")
        assert isinstance(result, TransactionResult)
    
    def test_begin_result_properties(self, db):
        """Verify BEGIN TRANSACTION result has correct properties."""
        result = db.execute("BEGIN TRANSACTION")
        assert result.action == "begin"
        assert result.success is True
        assert result.transaction_depth == 1
        db.execute("ROLLBACK")
    
    def test_begin_nested_transactions(self, db):
        """Verify nested BEGIN TRANSACTION increases depth."""
        result1 = db.execute("BEGIN TRANSACTION")
        assert result1.transaction_depth == 1
        
        result2 = db.execute("BEGIN TRANSACTION")
        assert result2.transaction_depth == 2
        
        result3 = db.execute("BEGIN TRANSACTION")
        assert result3.transaction_depth == 3
        
        db.execute("ROLLBACK")
        db.execute("ROLLBACK")
        db.execute("ROLLBACK")
    
    def test_begin_result_repr(self, db):
        """Verify BEGIN TRANSACTION result __repr__ is informative."""
        result = db.execute("BEGIN TRANSACTION")
        repr_str = repr(result)
        assert "TransactionResult" in repr_str
        assert "begin" in repr_str
        assert "True" in repr_str
        assert "1" in repr_str
        db.execute("ROLLBACK")
    
    def test_begin_result_equality(self, db):
        """Verify TransactionResult equality comparison."""
        result1 = db.execute("BEGIN TRANSACTION")
        result2 = TransactionResult(action="begin", success=True, transaction_depth=1)
        assert result1 == result2
        db.execute("ROLLBACK")
    
    def test_begin_result_not_equal_to_none(self, db):
        """Verify TransactionResult is not equal to None (backward compatibility)."""
        result = db.execute("BEGIN TRANSACTION")
        assert result != None  # noqa: E711 - exercise the result equality contract
        assert not (result == None)  # noqa: E711 - exercise equality with None
        db.execute("ROLLBACK")
    
    def test_begin_result_is_truthy(self, db):
        """Verify TransactionResult is truthy when successful."""
        result = db.execute("BEGIN TRANSACTION")
        assert bool(result) is True
        assert result  # Can be used in if statements
        db.execute("ROLLBACK")
    
    def test_begin_via_direct_api(self, db):
        """Verify db.begin_transaction() returns TransactionResult."""
        result = db.begin_transaction()
        assert isinstance(result, TransactionResult)
        assert result.action == "begin"
        assert result.success is True
        assert result.transaction_depth == 1
        db.rollback_transaction()


class TestCommitTransactionResult:
    """Test COMMIT result object."""
    
    def test_commit_returns_result_object(self, db):
        """Verify COMMIT returns TransactionResult."""
        db.execute("BEGIN TRANSACTION")
        result = db.execute("COMMIT")
        assert isinstance(result, TransactionResult)
    
    def test_commit_result_properties(self, db):
        """Verify COMMIT result has correct properties."""
        db.execute("BEGIN TRANSACTION")
        result = db.execute("COMMIT")
        assert result.action == "commit"
        assert result.success is True
        assert result.transaction_depth == 0
    
    def test_commit_nested_transactions(self, db):
        """Verify nested COMMIT decreases depth."""
        db.execute("BEGIN TRANSACTION")
        db.execute("BEGIN TRANSACTION")
        db.execute("BEGIN TRANSACTION")
        
        result1 = db.execute("COMMIT")
        assert result1.transaction_depth == 2
        
        result2 = db.execute("COMMIT")
        assert result2.transaction_depth == 1
        
        result3 = db.execute("COMMIT")
        assert result3.transaction_depth == 0
    
    def test_commit_without_transaction_raises_error(self, db):
        """Verify COMMIT without transaction raises error."""
        with pytest.raises(InvalidSQLStatementError, match="No transaction in progress"):
            db.execute("COMMIT")
    
    def test_commit_result_repr(self, db):
        """Verify COMMIT result __repr__ is informative."""
        db.execute("BEGIN TRANSACTION")
        result = db.execute("COMMIT")
        repr_str = repr(result)
        assert "TransactionResult" in repr_str
        assert "commit" in repr_str
        assert "True" in repr_str
        assert "0" in repr_str
    
    def test_commit_result_equality(self, db):
        """Verify TransactionResult equality for COMMIT."""
        db.execute("BEGIN TRANSACTION")
        result1 = db.execute("COMMIT")
        result2 = TransactionResult(action="commit", success=True, transaction_depth=0)
        assert result1 == result2
    
    def test_commit_result_is_truthy(self, db):
        """Verify COMMIT TransactionResult is truthy."""
        db.execute("BEGIN TRANSACTION")
        result = db.execute("COMMIT")
        assert bool(result) is True
        assert result
    
    def test_commit_via_direct_api(self, db):
        """Verify db.commit_transaction() returns TransactionResult."""
        db.begin_transaction()
        result = db.commit_transaction()
        assert isinstance(result, TransactionResult)
        assert result.action == "commit"
        assert result.success is True
        assert result.transaction_depth == 0


class TestRollbackTransactionResult:
    """Test ROLLBACK result object."""
    
    def test_rollback_returns_result_object(self, db):
        """Verify ROLLBACK returns TransactionResult."""
        db.execute("BEGIN TRANSACTION")
        result = db.execute("ROLLBACK")
        assert isinstance(result, TransactionResult)
    
    def test_rollback_result_properties(self, db):
        """Verify ROLLBACK result has correct properties."""
        db.execute("BEGIN TRANSACTION")
        result = db.execute("ROLLBACK")
        assert result.action == "rollback"
        assert result.success is True
        assert result.transaction_depth == 0
    
    def test_rollback_nested_transactions(self, db):
        """Verify nested ROLLBACK decreases depth."""
        db.execute("BEGIN TRANSACTION")
        db.execute("BEGIN TRANSACTION")
        db.execute("BEGIN TRANSACTION")
        
        result1 = db.execute("ROLLBACK")
        assert result1.transaction_depth == 2
        
        result2 = db.execute("ROLLBACK")
        assert result2.transaction_depth == 1
        
        result3 = db.execute("ROLLBACK")
        assert result3.transaction_depth == 0
    
    def test_rollback_without_transaction_raises_error(self, db):
        """Verify ROLLBACK without transaction raises error."""
        with pytest.raises(InvalidSQLStatementError, match="No transaction in progress"):
            db.execute("ROLLBACK")
    
    def test_rollback_result_repr(self, db):
        """Verify ROLLBACK result __repr__ is informative."""
        db.execute("BEGIN TRANSACTION")
        result = db.execute("ROLLBACK")
        repr_str = repr(result)
        assert "TransactionResult" in repr_str
        assert "rollback" in repr_str
        assert "True" in repr_str
        assert "0" in repr_str
    
    def test_rollback_result_equality(self, db):
        """Verify TransactionResult equality for ROLLBACK."""
        db.execute("BEGIN TRANSACTION")
        result1 = db.execute("ROLLBACK")
        result2 = TransactionResult(action="rollback", success=True, transaction_depth=0)
        assert result1 == result2
    
    def test_rollback_result_is_truthy(self, db):
        """Verify ROLLBACK TransactionResult is truthy."""
        db.execute("BEGIN TRANSACTION")
        result = db.execute("ROLLBACK")
        assert bool(result) is True
        assert result
    
    def test_rollback_via_direct_api(self, db):
        """Verify db.rollback_transaction() returns TransactionResult."""
        db.begin_transaction()
        result = db.rollback_transaction()
        assert isinstance(result, TransactionResult)
        assert result.action == "rollback"
        assert result.success is True
        assert result.transaction_depth == 0


class TestTransactionResultWithDMLOperations:
    """Test TransactionResult with actual database operations."""
    
    def test_transaction_with_insert_commit(self, db):
        """Verify transaction result with INSERT and COMMIT."""
        begin_result = db.execute("BEGIN TRANSACTION")
        assert begin_result.transaction_depth == 1
        
        insert_result = db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
        assert insert_result.rows_affected == 1
        
        commit_result = db.execute("COMMIT")
        assert commit_result.transaction_depth == 0
        assert commit_result.success is True
        
        # Verify data persisted
        rows = db.execute("SELECT * FROM users")
        assert len(rows) == 1
    
    def test_transaction_with_insert_rollback(self, db):
        """Verify transaction result with INSERT and ROLLBACK."""
        begin_result = db.execute("BEGIN TRANSACTION")
        assert begin_result.transaction_depth == 1
        
        db.execute("INSERT INTO users VALUES (1, 'Bob', 'bob@example.com')")
        
        rollback_result = db.execute("ROLLBACK")
        assert rollback_result.transaction_depth == 0
        assert rollback_result.success is True
        
        # Verify data was not persisted
        rows = db.execute("SELECT * FROM users")
        assert len(rows) == 0
    
    def test_nested_transaction_results(self, db):
        """Verify nested transaction results track depth correctly."""
        result1 = db.execute("BEGIN TRANSACTION")
        assert result1.transaction_depth == 1
        
        db.execute("INSERT INTO users VALUES (1, 'Charlie', 'charlie@example.com')")
        
        result2 = db.execute("BEGIN TRANSACTION")
        assert result2.transaction_depth == 2
        
        db.execute("INSERT INTO users VALUES (2, 'Diana', 'diana@example.com')")
        
        commit_inner = db.execute("COMMIT")
        assert commit_inner.transaction_depth == 1
        
        commit_outer = db.execute("COMMIT")
        assert commit_outer.transaction_depth == 0
        
        # Both inserts should be persisted
        rows = db.execute("SELECT * FROM users")
        assert len(rows) == 2
    
    def test_transaction_with_ddl_operations(self, db):
        """Verify transaction results with DDL operations."""
        begin_result = db.execute("BEGIN TRANSACTION")
        assert begin_result.transaction_depth == 1
        
        table_result = db.execute("CREATE TABLE products (id int, name str)")
        assert table_result.table_name == "products"
        
        commit_result = db.execute("COMMIT")
        assert commit_result.success is True
        
        # Verify table was created
        assert "products" in db.tables()


class TestTransactionResultBackwardCompatibility:
    """Test backward compatibility of TransactionResult objects."""
    
    def test_old_code_checking_none_still_works(self, db):
        """Verify old code that checked for None still works."""
        result = db.execute("BEGIN TRANSACTION")
        
        # Old code might have done: if result is None:
        # This should be False now
        if result is None:
            pytest.fail("Result should not be None")
        
        # Or: if not result: (this should pass because result is truthy)
        if not result:
            pytest.fail("Result should be truthy")
        
        db.execute("ROLLBACK")
    
    def test_result_can_be_ignored(self, db):
        """Verify transaction operations can still be called without using the result."""
        # This is common in existing code - just execute without capturing result
        db.execute("BEGIN TRANSACTION")
        db.execute("INSERT INTO users VALUES (1, 'Eve', 'eve@example.com')")
        db.execute("COMMIT")
        
        # No assertions needed - just verify it doesn't raise errors
    
    def test_transaction_result_validation(self, db):
        """Verify TransactionResult validates action parameter."""
        with pytest.raises(ValueError, match="Invalid transaction action"):
            TransactionResult(action="invalid", success=True, transaction_depth=0)


class TestTransactionResultDepthTracking:
    """Test transaction depth tracking accuracy."""
    
    def test_depth_tracking_complex_nesting(self, db):
        """Verify depth tracking with complex nested transactions."""
        depths = []
        
        # Begin 3 nested transactions
        for i in range(1, 4):
            result = db.execute("BEGIN TRANSACTION")
            depths.append(result.transaction_depth)
            assert result.transaction_depth == i
        
        # Rollback inner transaction
        result = db.execute("ROLLBACK")
        assert result.transaction_depth == 2
        
        # Begin another nested transaction
        result = db.execute("BEGIN TRANSACTION")
        assert result.transaction_depth == 3
        
        # Commit all remaining
        for expected_depth in [2, 1, 0]:
            result = db.execute("COMMIT")
            assert result.transaction_depth == expected_depth
    
    def test_depth_zero_outside_transaction(self, db):
        """Verify depth is 0 outside of any transaction."""
        # Start and commit a transaction
        db.execute("BEGIN TRANSACTION")
        result = db.execute("COMMIT")
        assert result.transaction_depth == 0
        
        # Start and rollback another
        db.execute("BEGIN TRANSACTION")
        result = db.execute("ROLLBACK")
        assert result.transaction_depth == 0
