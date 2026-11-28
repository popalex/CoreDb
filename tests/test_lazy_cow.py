"""
Tests for True Lazy Copy-On-Write Transaction Optimization.

Verifies that:
- READ operations (SELECT) during transactions do NOT copy any data
- WRITE operations (INSERT/UPDATE/DELETE) copy ONLY the affected table
- Unmodified tables are never copied regardless of transaction size
- Rollback discards only the copied data
- Nested transactions work correctly with lazy proxies
- Constraint validation works through lazy proxies
- Write-protection guards block accidental mutation through proxies
- Index operations work correctly through lazy proxies
"""

import copy
import pytest

from coredb.database import Database
from coredb.transactions.lazy_state import LazyTablesDict, LazyIndexesDict
from coredb.exceptions import IntegrityError, InvalidSQLStatementError


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db(tmp_path):
    """Create a database with multiple tables for isolation testing."""
    db = Database(str(tmp_path / "test_cow.db"), enable_backups=False)
    
    with db.transaction():
        # Table A: users
        db.execute("CREATE TABLE users (id INT PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE)")
        db.execute("INSERT INTO users (id, name, email) VALUES (1, 'Alice', 'alice@test.com')")
        db.execute("INSERT INTO users (id, name, email) VALUES (2, 'Bob', 'bob@test.com')")
        db.execute("INSERT INTO users (id, name, email) VALUES (3, 'Charlie', 'charlie@test.com')")

        # Table B: orders
        db.execute("CREATE TABLE orders (id INT PRIMARY KEY, user_id INT NOT NULL, amount FLOAT)")
        db.execute("INSERT INTO orders (id, user_id, amount) VALUES (100, 1, 49.99)")
        db.execute("INSERT INTO orders (id, user_id, amount) VALUES (101, 2, 99.50)")
        db.execute("INSERT INTO orders (id, user_id, amount) VALUES (102, 1, 25.00)")

        # Table C: products (no primary key, no index)
        db.execute("CREATE TABLE products (name TEXT, price FLOAT)")
        db.execute("INSERT INTO products (name, price) VALUES ('Widget', 9.99)")
        db.execute("INSERT INTO products (name, price) VALUES ('Gadget', 19.99)")

    return db


@pytest.fixture
def small_db(tmp_path):
    """Minimal database for focused tests."""
    db = Database(str(tmp_path / "test_small.db"), enable_backups=False)
    db.execute("CREATE TABLE items (id INT PRIMARY KEY, value TEXT)")
    db.execute("INSERT INTO items (id, value) VALUES (1, 'one')")
    db.execute("INSERT INTO items (id, value) VALUES (2, 'two')")
    return db


# ===========================================================================
# Test: Lazy Proxy Types
# ===========================================================================

class TestLazyProxyTypes:
    """Verify that transaction state uses lazy proxy dicts."""
    
    def test_transaction_state_uses_lazy_tables_dict(self, db):
        """During a transaction, tables should be a LazyTablesDict proxy."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        assert isinstance(state['tables'], LazyTablesDict)
        db.rollback_transaction()
    
    def test_transaction_state_uses_lazy_indexes_dict(self, db):
        """During a transaction, indexes should be a LazyIndexesDict proxy."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        assert isinstance(state['indexes'], LazyIndexesDict)
        db.rollback_transaction()
    
    def test_non_transaction_state_uses_plain_dicts(self, db):
        """Outside transactions, state should use plain dicts (no proxy overhead)."""
        state = db.transactions._get_current_state()
        
        assert not isinstance(state['tables'], LazyTablesDict)
        assert not isinstance(state['indexes'], LazyIndexesDict)
        assert isinstance(state['tables'], dict)
    
    def test_proxy_supports_contains(self, db):
        """LazyTablesDict must support 'in' operator."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        assert 'users' in state['tables']
        assert 'orders' in state['tables']
        assert 'nonexistent' not in state['tables']
        db.rollback_transaction()
    
    def test_proxy_supports_iteration(self, db):
        """LazyTablesDict must support iteration (keys)."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        table_names = set(state['tables'])
        assert table_names == {'users', 'orders', 'products'}
        db.rollback_transaction()
    
    def test_proxy_supports_len(self, db):
        """LazyTablesDict must support len()."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        assert len(state['tables']) == 3
        db.rollback_transaction()
    
    def test_proxy_supports_items(self, db):
        """LazyTablesDict must support .items()."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        items = dict(state['tables'].items())
        assert 'users' in items
        assert 'orders' in items
        assert len(items) == 3
        db.rollback_transaction()
    
    def test_proxy_supports_get_with_default(self, db):
        """LazyTablesDict.get() must return default for missing keys."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        assert state['tables'].get('nonexistent') is None
        assert state['tables'].get('nonexistent', 'default') == 'default'
        assert state['tables'].get('users') is not None
        db.rollback_transaction()


# ===========================================================================
# Test: Zero-Copy Read Behavior
# ===========================================================================

class TestZeroCopyReads:
    """Verify that reads during transactions don't trigger deep copies."""
    
    def test_select_returns_storage_reference(self, db):
        """SELECT during a transaction should return the SAME object as storage (no copy)."""
        storage_users = db.storage._tables['users']
        
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        proxy_users = state['tables']['users']
        assert proxy_users is storage_users, \
            "SELECT should return a reference to storage, not a copy"
        
        db.rollback_transaction()
    
    def test_select_does_not_modify_transaction_modified_tables(self, db):
        """Reading a table via proxy should NOT add it to modified_tables."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        _ = state['tables']['users']
        _ = state['tables']['orders']
        _ = state['tables']['products']
        
        current_txn = db.transactions._transaction_stack[-1]
        assert len(current_txn['modified_tables']) == 0, \
            "Reading tables should not add them to modified_tables"
        
        db.rollback_transaction()
    
    def test_select_query_zero_copy(self, db):
        """A full SELECT query should not trigger any table copies."""
        db.begin_transaction()
        
        result = db.execute("SELECT * FROM users")
        assert len(result) == 3
        
        current_txn = db.transactions._transaction_stack[-1]
        assert len(current_txn['modified_tables']) == 0, \
            "SELECT query should trigger zero table copies"
        assert len(current_txn['modified_indexes']) == 0, \
            "SELECT query should trigger zero index copies"
        
        db.rollback_transaction()
    
    def test_select_with_where_zero_copy(self, db):
        """SELECT with WHERE clause should not trigger copies."""
        db.begin_transaction()
        
        result = db.execute("SELECT * FROM users WHERE name = 'Alice'")
        assert len(result) == 1
        
        current_txn = db.transactions._transaction_stack[-1]
        assert len(current_txn['modified_tables']) == 0
        
        db.rollback_transaction()
    
    def test_select_with_join_zero_copy(self, db):
        """SELECT with JOIN should not trigger copies."""
        db.begin_transaction()
        
        result = db.execute(
            "SELECT users.name, orders.amount FROM users "
            "INNER JOIN orders ON users.id = orders.user_id"
        )
        assert len(result) > 0
        
        current_txn = db.transactions._transaction_stack[-1]
        assert len(current_txn['modified_tables']) == 0, \
            "JOIN query should trigger zero table copies"
        
        db.rollback_transaction()
    
    def test_multiple_selects_zero_copy(self, db):
        """Multiple SELECTs across different tables should still trigger zero copies."""
        db.begin_transaction()
        
        db.execute("SELECT * FROM users")
        db.execute("SELECT * FROM orders")
        db.execute("SELECT * FROM products")
        db.execute("SELECT * FROM users WHERE id = 1")
        db.execute("SELECT * FROM orders WHERE amount > 50")
        
        current_txn = db.transactions._transaction_stack[-1]
        assert len(current_txn['modified_tables']) == 0
        assert len(current_txn['modified_indexes']) == 0
        
        db.rollback_transaction()
    
    def test_index_read_returns_storage_reference(self, db):
        """Index reads via proxy should return storage references."""
        db.execute("CREATE INDEX idx_name ON users (name)")
        
        storage_idx = db.storage._indexes.get('users', {}).get('name')
        assert storage_idx is not None
        
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        proxy_idx = state['indexes']['users']['name']
        assert proxy_idx is storage_idx, \
            "Index read should return storage reference, not a copy"
        
        db.rollback_transaction()


# ===========================================================================
# Test: Per-Table Copy-On-Write
# ===========================================================================

class TestPerTableCopyOnWrite:
    """Verify that writes only copy the specific table being modified."""
    
    def test_insert_copies_only_target_table(self, db):
        """INSERT should copy only the table being inserted into."""
        db.begin_transaction()
        
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        current_txn = db.transactions._transaction_stack[-1]
        assert 'users' in current_txn['modified_tables'], \
            "INSERT should copy the target table"
        assert 'orders' not in current_txn['modified_tables'], \
            "INSERT should NOT copy unrelated tables"
        assert 'products' not in current_txn['modified_tables'], \
            "INSERT should NOT copy unrelated tables"
        
        db.rollback_transaction()
    
    def test_update_copies_only_target_table(self, db):
        """UPDATE should copy only the table being updated."""
        db.begin_transaction()
        
        db.execute("UPDATE users SET name = 'Alicia' WHERE id = 1")
        
        current_txn = db.transactions._transaction_stack[-1]
        assert 'users' in current_txn['modified_tables']
        assert 'orders' not in current_txn['modified_tables']
        assert 'products' not in current_txn['modified_tables']
        
        db.rollback_transaction()
    
    def test_delete_copies_only_target_table(self, db):
        """DELETE should copy only the table being deleted from."""
        db.begin_transaction()
        
        db.execute("DELETE FROM orders WHERE id = 100")
        
        current_txn = db.transactions._transaction_stack[-1]
        assert 'orders' in current_txn['modified_tables']
        assert 'users' not in current_txn['modified_tables']
        assert 'products' not in current_txn['modified_tables']
        
        db.rollback_transaction()
    
    def test_modifying_two_tables_copies_only_those_two(self, db):
        """Writing to two tables should copy exactly those two tables."""
        db.begin_transaction()
        
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        db.execute("INSERT INTO orders (id, user_id, amount) VALUES (103, 4, 75.00)")
        
        current_txn = db.transactions._transaction_stack[-1]
        assert 'users' in current_txn['modified_tables']
        assert 'orders' in current_txn['modified_tables']
        assert 'products' not in current_txn['modified_tables'], \
            "Untouched table should never be copied"
        
        db.rollback_transaction()
    
    def test_second_write_to_same_table_reuses_copy(self, db):
        """Second mutation to the same table should reuse the first copy."""
        db.begin_transaction()
        
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        current_txn = db.transactions._transaction_stack[-1]
        first_copy = current_txn['modified_tables']['users']
        
        db.execute("INSERT INTO users (id, name, email) VALUES (5, 'Eve', 'eve@test.com')")
        
        second_copy = current_txn['modified_tables']['users']
        assert first_copy is second_copy, \
            "Second write to same table should reuse the existing copy"
        
        # Both inserts should be visible
        assert len(second_copy['rows']) == 5  # 3 original + 2 new
        
        db.rollback_transaction()
    
    def test_write_creates_independent_copy(self, db):
        """The writable copy must be independent from storage."""
        storage_users_rows = db.storage._tables['users']['rows']
        original_count = len(storage_users_rows)
        
        db.begin_transaction()
        
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        assert len(storage_users_rows) == original_count, \
            "Writes during transaction must not affect storage"
        
        db.rollback_transaction()
    
    def test_indexes_not_copied_for_unindexed_table(self, db):
        """Index copy-on-write should NOT happen for tables without indexes."""
        db.begin_transaction()
        
        # products has no indexes
        db.execute("INSERT INTO products (name, price) VALUES ('Doohickey', 5.99)")
        
        current_txn = db.transactions._transaction_stack[-1]
        # products shouldn't have any index copies since it has no indexes
        if 'products' in current_txn['modified_indexes']:
            assert current_txn['modified_indexes']['products'] == {}
        
        db.rollback_transaction()


# ===========================================================================
# Test: Commit and Rollback with Lazy CoW
# ===========================================================================

class TestCommitRollbackWithLazyCoW:
    """Verify commit/rollback behavior with lazy copy-on-write."""
    
    def test_commit_applies_only_modified_tables(self, db):
        """Commit should apply only modified table data to storage."""
        original_orders = copy.deepcopy(db.storage._tables['orders']['rows'])
        
        db.begin_transaction()
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        db.commit_transaction()
        
        # Users should be updated
        assert len(db.storage._tables['users']['rows']) == 4
        # Orders should be unchanged
        assert db.storage._tables['orders']['rows'] == original_orders
    
    def test_rollback_discards_modifications(self, db):
        """Rollback should discard all modifications, preserving original data."""
        original_users = copy.deepcopy(db.storage._tables['users']['rows'])
        
        db.begin_transaction()
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        db.execute("DELETE FROM orders WHERE id = 100")
        db.rollback_transaction()
        
        assert db.storage._tables['users']['rows'] == original_users
        assert len(db.storage._tables['orders']['rows']) == 3
    
    def test_rollback_does_not_affect_storage_references(self, db):
        """After rollback, storage references should be identical objects."""
        storage_users_before = db.storage._tables['users']
        storage_orders_before = db.storage._tables['orders']
        
        db.begin_transaction()
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        db.rollback_transaction()
        
        assert db.storage._tables['users'] is storage_users_before
        assert db.storage._tables['orders'] is storage_orders_before
    
    def test_select_after_insert_in_transaction_sees_new_data(self, db):
        """SELECT within same transaction should see uncommitted inserts."""
        db.begin_transaction()
        
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        result = db.execute("SELECT * FROM users WHERE name = 'Diana'")
        
        assert len(result) == 1
        assert result[0]['name'] == 'Diana'
        assert result[0]['email'] == 'diana@test.com'
        
        db.rollback_transaction()
    
    def test_select_after_update_in_transaction_sees_changes(self, db):
        """SELECT within same transaction should see uncommitted updates."""
        db.begin_transaction()
        
        db.execute("UPDATE users SET name = 'Alicia' WHERE id = 1")
        result = db.execute("SELECT * FROM users WHERE id = 1")
        
        assert len(result) == 1
        assert result[0]['name'] == 'Alicia'
        
        db.rollback_transaction()
    
    def test_select_after_delete_in_transaction_sees_deletion(self, db):
        """SELECT within same transaction should not see deleted rows."""
        db.begin_transaction()
        
        db.execute("DELETE FROM users WHERE id = 1")
        result = db.execute("SELECT * FROM users")
        
        assert len(result) == 2
        ids = [r['id'] for r in result]
        assert 1 not in ids
        
        db.rollback_transaction()
    
    def test_select_unmodified_table_after_write_to_other(self, db):
        """Selecting from an unmodified table should still work correctly."""
        db.begin_transaction()
        
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        result = db.execute("SELECT * FROM orders")
        assert len(result) == 3
        
        db.rollback_transaction()


# ===========================================================================
# Test: Nested Transactions with Lazy CoW
# ===========================================================================

class TestNestedTransactionsLazyCoW:
    """Verify nested transactions work correctly with lazy copy-on-write."""
    
    def test_nested_transaction_sees_parent_modifications(self, db):
        """Inner transaction should see outer transaction's uncommitted changes."""
        db.begin_transaction()  # Outer
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        db.begin_transaction()  # Inner
        result = db.execute("SELECT * FROM users WHERE name = 'Diana'")
        assert len(result) == 1
        
        db.rollback_transaction()  # Rollback inner
        db.rollback_transaction()  # Rollback outer
    
    def test_nested_transaction_inner_copies_independently(self, db):
        """Inner transaction should create its own copy of a table."""
        db.begin_transaction()  # Outer
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        outer_txn = db.transactions._transaction_stack[-1]
        outer_users = outer_txn['modified_tables']['users']
        
        db.begin_transaction()  # Inner
        db.execute("INSERT INTO users (id, name, email) VALUES (5, 'Eve', 'eve@test.com')")
        
        inner_txn = db.transactions._transaction_stack[-1]
        inner_users = inner_txn['modified_tables']['users']
        
        # Inner should have its own copy with both new rows
        assert inner_users is not outer_users
        assert len(inner_users['rows']) == 5  # 3 + Diana + Eve
        assert len(outer_users['rows']) == 4  # 3 + Diana only
        
        db.rollback_transaction()  # Rollback inner
        
        # After inner rollback, outer should still have only Diana
        result = db.execute("SELECT * FROM users")
        assert len(result) == 4
        
        db.rollback_transaction()  # Rollback outer
    
    def test_nested_inner_rollback_preserves_outer(self, db):
        """Rolling back inner transaction should preserve outer's changes."""
        db.begin_transaction()  # Outer
        db.execute("UPDATE users SET name = 'Alicia' WHERE id = 1")
        
        db.begin_transaction()  # Inner
        db.execute("DELETE FROM users WHERE id = 2")
        db.rollback_transaction()  # Rollback inner — Bob should survive
        
        result = db.execute("SELECT * FROM users")
        assert len(result) == 3
        names = [r['name'] for r in result]
        assert 'Alicia' in names
        assert 'Bob' in names
        
        db.rollback_transaction()  # Rollback outer
    
    def test_nested_inner_commit_merges_to_outer(self, db):
        """Committing inner transaction should merge changes to outer."""
        db.begin_transaction()  # Outer
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        db.begin_transaction()  # Inner
        db.execute("INSERT INTO users (id, name, email) VALUES (5, 'Eve', 'eve@test.com')")
        db.commit_transaction()  # Commit inner → merges to outer
        
        result = db.execute("SELECT * FROM users")
        assert len(result) == 5
        
        db.rollback_transaction()  # Rollback outer — discards everything
        
        result = db.execute("SELECT * FROM users")
        assert len(result) == 3  # Back to original
    
    def test_nested_unmodified_table_not_copied_in_any_layer(self, db):
        """A table untouched in all layers should never appear in modified_tables."""
        db.begin_transaction()  # Outer
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        db.begin_transaction()  # Inner
        db.execute("INSERT INTO orders (id, user_id, amount) VALUES (103, 4, 75.00)")
        
        outer_txn = db.transactions._transaction_stack[0]
        inner_txn = db.transactions._transaction_stack[1]
        
        assert 'products' not in outer_txn['modified_tables']
        assert 'products' not in inner_txn['modified_tables']
        
        db.rollback_transaction()
        db.rollback_transaction()


# ===========================================================================
# Test: DDL with Lazy CoW
# ===========================================================================

class TestDDLWithLazyCoW:
    """Verify CREATE/DROP TABLE operations work with lazy proxies."""
    
    def test_create_table_in_transaction(self, db):
        """CREATE TABLE in transaction should add to modified_tables."""
        db.begin_transaction()
        
        db.execute("CREATE TABLE logs (id INT PRIMARY KEY, msg TEXT)")
        
        current_txn = db.transactions._transaction_stack[-1]
        assert 'logs' in current_txn['modified_tables']
        
        state = db.transactions._get_current_state()
        assert 'logs' in state['tables']
        
        db.rollback_transaction()
        
        state = db.transactions._get_current_state()
        assert 'logs' not in state['tables']
    
    def test_drop_table_in_transaction(self, db):
        """DROP TABLE in transaction should mark as deleted."""
        db.begin_transaction()
        
        db.execute("DROP TABLE products")
        
        state = db.transactions._get_current_state()
        assert 'products' not in state['tables']
        
        # Storage should still have it
        assert 'products' in db.storage._tables
        
        db.rollback_transaction()
        
        state = db.transactions._get_current_state()
        assert 'products' in state['tables']
    
    def test_drop_table_commit_removes_from_storage(self, db):
        """DROP TABLE + COMMIT should remove from storage."""
        db.begin_transaction()
        db.execute("DROP TABLE products")
        db.commit_transaction()
        
        assert 'products' not in db.storage._tables
    
    def test_create_table_and_insert_in_transaction(self, db):
        """CREATE TABLE then INSERT in same transaction should work."""
        db.begin_transaction()
        
        db.execute("CREATE TABLE logs (id INT PRIMARY KEY, msg TEXT)")
        db.execute("INSERT INTO logs (id, msg) VALUES (1, 'hello')")
        
        result = db.execute("SELECT * FROM logs")
        assert len(result) == 1
        assert result[0]['msg'] == 'hello'
        
        db.commit_transaction()
        
        result = db.execute("SELECT * FROM logs")
        assert len(result) == 1


# ===========================================================================
# Test: Index Operations with Lazy CoW
# ===========================================================================

class TestIndexOperationsLazyCoW:
    """Verify index create/drop/use work with lazy proxies."""
    
    def test_create_index_in_transaction(self, db):
        """CREATE INDEX in transaction should work through lazy proxy."""
        db.begin_transaction()
        
        db.execute("CREATE INDEX idx_name ON users (name)")
        
        state = db.transactions._get_current_state()
        assert 'users' in state['indexes']
        assert 'name' in state['indexes']['users']
        
        db.rollback_transaction()
    
    def test_create_index_rollback_removes_new_index(self, db):
        """Rolling back CREATE INDEX should remove the newly created index column."""
        # First check what indexes exist before transaction
        indexes_before = set()
        if 'users' in db.storage._indexes:
            indexes_before = set(db.storage._indexes['users'].keys())
        
        db.begin_transaction()
        db.execute("CREATE INDEX idx_name ON users (name)")
        db.rollback_transaction()
        
        # After rollback, 'name' should not appear as a new index
        indexes_after = set()
        if 'users' in db.storage._indexes:
            indexes_after = set(db.storage._indexes['users'].keys())
        
        assert indexes_after == indexes_before, \
            "Rollback should restore indexes to pre-transaction state"
    
    def test_drop_index_in_transaction(self, db):
        """DROP INDEX in transaction should mark index as deleted."""
        # Create index outside transaction
        db.execute("CREATE INDEX idx_name ON users (name)")
        assert 'name' in db.storage._indexes.get('users', {})
        
        db.begin_transaction()
        db.drop_index("idx_name")
        
        # Should not be visible via proxy
        state = db.transactions._get_current_state()
        if 'users' in state.get('indexes', {}):
            assert 'name' not in state['indexes']['users']
        
        # But storage should still have it
        assert 'name' in db.storage._indexes.get('users', {})
        
        db.rollback_transaction()
        
        # After rollback, index should be back
        assert 'name' in db.storage._indexes.get('users', {})
    
    def test_index_used_for_select_during_transaction(self, db):
        """Index lookup should work through lazy proxy during transactions."""
        db.execute("CREATE INDEX idx_name ON users (name)")
        
        db.begin_transaction()
        
        result = db.execute("SELECT * FROM users WHERE name = 'Alice'")
        assert len(result) == 1
        assert result[0]['name'] == 'Alice'
        
        db.rollback_transaction()
    
    def test_index_updated_after_insert_in_transaction(self, db):
        """Indexes should be updated when inserting during a transaction."""
        db.execute("CREATE INDEX idx_name ON users (name)")
        
        db.begin_transaction()
        
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        result = db.execute("SELECT * FROM users WHERE name = 'Diana'")
        assert len(result) == 1
        
        db.rollback_transaction()


# ===========================================================================
# Test: Constraint Validation Through Lazy Proxies
# ===========================================================================

class TestConstraintsThroughLazyProxy:
    """Verify constraints work correctly when reading through lazy proxies."""
    
    def test_unique_constraint_in_transaction(self, db):
        """UNIQUE constraint should still be enforced during transactions."""
        db.begin_transaction()
        
        with pytest.raises(IntegrityError):
            db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'alice@test.com')")
        
        db.rollback_transaction()
    
    def test_primary_key_constraint_in_transaction(self, db):
        """PRIMARY KEY constraint should still be enforced during transactions."""
        db.begin_transaction()
        
        with pytest.raises(IntegrityError):
            db.execute("INSERT INTO users (id, name, email) VALUES (1, 'Duplicate', 'dup@test.com')")
        
        db.rollback_transaction()
    
    def test_not_null_constraint_in_transaction(self, db):
        """NOT NULL constraint should still be enforced during transactions."""
        db.begin_transaction()
        
        with pytest.raises(InvalidSQLStatementError):
            db.execute("INSERT INTO users (id, name, email) VALUES (4, NULL, 'test@test.com')")
        
        db.rollback_transaction()
    
    def test_unique_constraint_across_txn_inserts(self, db):
        """UNIQUE should catch duplicates between uncommitted inserts in same txn."""
        db.begin_transaction()
        
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        with pytest.raises(IntegrityError):
            db.execute("INSERT INTO users (id, name, email) VALUES (5, 'Eve', 'diana@test.com')")
        
        db.rollback_transaction()
    
    def test_primary_key_across_txn_inserts(self, db):
        """PRIMARY KEY should catch duplicates between uncommitted inserts."""
        db.begin_transaction()
        
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        with pytest.raises(IntegrityError):
            db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Eve', 'eve@test.com')")
        
        db.rollback_transaction()


# ===========================================================================
# Test: Transaction Stack Depth and Cleanup
# ===========================================================================

class TestTransactionStackCleanup:
    """Verify transaction stack is properly maintained."""
    
    def test_begin_increases_depth(self, small_db):
        small_db.begin_transaction()
        assert len(small_db.transactions._transaction_stack) == 1
        
        small_db.begin_transaction()
        assert len(small_db.transactions._transaction_stack) == 2
        
        small_db.rollback_transaction()
        small_db.rollback_transaction()
    
    def test_commit_decreases_depth(self, small_db):
        small_db.begin_transaction()
        small_db.begin_transaction()
        assert len(small_db.transactions._transaction_stack) == 2
        
        small_db.commit_transaction()
        assert len(small_db.transactions._transaction_stack) == 1
        
        small_db.commit_transaction()
        assert len(small_db.transactions._transaction_stack) == 0
    
    def test_rollback_decreases_depth(self, small_db):
        small_db.begin_transaction()
        small_db.begin_transaction()
        
        small_db.rollback_transaction()
        assert len(small_db.transactions._transaction_stack) == 1
        
        small_db.rollback_transaction()
        assert len(small_db.transactions._transaction_stack) == 0
    
    def test_empty_transaction_commit_noop(self, small_db):
        """Committing a transaction with no changes should be a no-op."""
        original_data = copy.deepcopy(small_db.storage._tables['items']['rows'])
        
        small_db.begin_transaction()
        small_db.commit_transaction()
        
        assert small_db.storage._tables['items']['rows'] == original_data
    
    def test_no_transaction_errors(self, small_db):
        """Commit/rollback without transaction should raise."""
        with pytest.raises(InvalidSQLStatementError):
            small_db.commit_transaction()
        
        with pytest.raises(InvalidSQLStatementError):
            small_db.rollback_transaction()


# ===========================================================================
# Test: End-to-End Correctness
# ===========================================================================

class TestEndToEndCorrectness:
    """Full workflows verifying data integrity with lazy CoW."""
    
    def test_interleaved_reads_and_writes(self, db):
        """Mix of reads and writes across tables should all be correct."""
        db.begin_transaction()
        
        # Read orders (should be zero-copy)
        result = db.execute("SELECT * FROM orders")
        assert len(result) == 3
        
        # Write to users
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        
        # Read products (should still be zero-copy)
        result = db.execute("SELECT * FROM products")
        assert len(result) == 2
        
        # Write to orders
        db.execute("DELETE FROM orders WHERE id = 100")
        
        # Read users — should see new insert
        result = db.execute("SELECT * FROM users")
        assert len(result) == 4
        
        # Read orders — should see delete
        result = db.execute("SELECT * FROM orders")
        assert len(result) == 2
        
        # Only users and orders should be in modified_tables
        current_txn = db.transactions._transaction_stack[-1]
        assert 'users' in current_txn['modified_tables']
        assert 'orders' in current_txn['modified_tables']
        assert 'products' not in current_txn['modified_tables']
        
        db.commit_transaction()
        
        # Verify final state
        assert len(db.execute("SELECT * FROM users")) == 4
        assert len(db.execute("SELECT * FROM orders")) == 2
        assert len(db.execute("SELECT * FROM products")) == 2
    
    def test_large_read_only_transaction_no_overhead(self, db):
        """A transaction with many SELECTs should have zero copy overhead."""
        db.begin_transaction()
        
        for _ in range(100):
            db.execute("SELECT * FROM users")
            db.execute("SELECT * FROM orders")
            db.execute("SELECT * FROM products")
        
        current_txn = db.transactions._transaction_stack[-1]
        assert len(current_txn['modified_tables']) == 0
        assert len(current_txn['modified_indexes']) == 0
        
        db.rollback_transaction()
    
    def test_commit_then_new_transaction_sees_committed_data(self, db):
        """After commit, a new transaction should see committed changes."""
        db.begin_transaction()
        db.execute("INSERT INTO users (id, name, email) VALUES (4, 'Diana', 'diana@test.com')")
        db.commit_transaction()
        
        db.begin_transaction()
        result = db.execute("SELECT * FROM users WHERE name = 'Diana'")
        assert len(result) == 1
        db.rollback_transaction()
    
    def test_update_with_index_rebuild_in_transaction(self, db):
        """UPDATE that triggers index rebuild should work in transaction."""
        db.execute("CREATE INDEX idx_name ON users (name)")
        
        db.begin_transaction()
        
        db.execute("UPDATE users SET name = 'Alicia' WHERE id = 1")
        
        result = db.execute("SELECT * FROM users WHERE name = 'Alicia'")
        assert len(result) == 1
        
        result = db.execute("SELECT * FROM users WHERE name = 'Alice'")
        assert len(result) == 0
        
        db.commit_transaction()


# ===========================================================================
# Test: Write-Protection Guards
# ===========================================================================

class TestWriteProtectionGuards:
    """Verify that lazy proxies block accidental direct writes."""
    
    def test_tables_proxy_blocks_setitem(self, db):
        """LazyTablesDict should raise RuntimeError on __setitem__."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        with pytest.raises(RuntimeError, match="Cannot write to LazyTablesDict"):
            state['tables']['new_table'] = {'columns': [], 'rows': []}
        
        db.rollback_transaction()
    
    def test_tables_proxy_blocks_delitem(self, db):
        """LazyTablesDict should raise RuntimeError on __delitem__."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        with pytest.raises(RuntimeError, match="Cannot delete from LazyTablesDict"):
            del state['tables']['users']
        
        db.rollback_transaction()
    
    def test_tables_proxy_blocks_pop(self, db):
        """LazyTablesDict should raise RuntimeError on pop()."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        with pytest.raises(RuntimeError, match="Cannot pop from LazyTablesDict"):
            state['tables'].pop('users')
        
        db.rollback_transaction()
    
    def test_indexes_proxy_blocks_setitem(self, db):
        """LazyIndexesDict should raise RuntimeError on __setitem__."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        with pytest.raises(RuntimeError, match="Cannot write to LazyIndexesDict"):
            state['indexes']['users'] = {'name': {}}
        
        db.rollback_transaction()
    
    def test_indexes_proxy_blocks_delitem(self, db):
        """LazyIndexesDict should raise RuntimeError on __delitem__."""
        db.execute("CREATE INDEX idx_name ON users (name)")
        
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        with pytest.raises(RuntimeError, match="Cannot delete from LazyIndexesDict"):
            del state['indexes']['users']
        
        db.rollback_transaction()
    
    def test_indexes_proxy_blocks_pop(self, db):
        """LazyIndexesDict should raise RuntimeError on pop()."""
        db.execute("CREATE INDEX idx_name ON users (name)")
        
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        with pytest.raises(RuntimeError, match="Cannot pop from LazyIndexesDict"):
            state['indexes'].pop('users')
        
        db.rollback_transaction()
    
    def test_error_message_includes_table_name(self, db):
        """Error message should include the table name for debugging."""
        db.begin_transaction()
        state = db.transactions._get_current_state()
        
        with pytest.raises(RuntimeError, match="my_table"):
            state['tables']['my_table'] = {}
        
        db.rollback_transaction()
    
    def test_proper_channels_still_work(self, db):
        """TransactionManager methods should still work despite proxy guards."""
        db.begin_transaction()
        
        # add_table goes through TransactionManager directly — should work
        db.execute("CREATE TABLE logs (id INT, msg TEXT)")
        state = db.transactions._get_current_state()
        assert 'logs' in state['tables']
        
        # remove_table goes through TransactionManager directly — should work
        db.execute("DROP TABLE logs")
        state = db.transactions._get_current_state()
        assert 'logs' not in state['tables']
        
        # get_table_for_write — should work
        writable = db.transactions.get_table_for_write('users')
        assert writable is not None
        assert 'rows' in writable
        
        db.rollback_transaction()
    
    def test_create_primary_key_in_transaction_safe(self, db):
        """create_primary_key should use get_table_for_write, not corrupt storage."""
        original_rows = copy.deepcopy(db.storage._tables['users']['rows'])
        
        db.begin_transaction()
        
        # Create a new table and add PK inside the transaction
        db.execute("CREATE TABLE logs (id INT PRIMARY KEY, msg TEXT)")
        db.execute("INSERT INTO logs (id, msg) VALUES (3, 'third')")
        db.execute("INSERT INTO logs (id, msg) VALUES (1, 'first')")
        
        # PK sort should work without corrupting storage
        result = db.execute("SELECT * FROM logs")
        ids = [r['id'] for r in result]
        assert ids == [1, 3]  # Sorted by PK
        
        db.rollback_transaction()
        
        # Storage users should be completely untouched
        assert db.storage._tables['users']['rows'] == original_rows
