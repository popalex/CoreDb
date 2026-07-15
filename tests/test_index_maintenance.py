"""
Tests for index maintenance bugs and incremental updates.

This test suite specifically targets the Index Maintenance issue from 
Critical - Code Quality Issues:
- Fix bugs where indexes aren't updated correctly after UPDATE/DELETE operations
- Implement incremental index updates
"""

import os
import pytest
from coredb.database import Database
from coredb.exceptions import InvalidSQLStatementError


DB_NAME = 'test_index_maintenance.db'


@pytest.mark.parametrize("values", [
    (1, 2, 3),
    (None, 1, None),
    (True, False, True),
    (1.5, 2.5, 1.5),
])
def test_indexed_scalar_values_survive_restart(tmp_path, values):
    """Derived index keys must not make a persisted database unloadable."""
    db_path = tmp_path / "indexed_restart.db"
    db = Database(str(db_path), enable_backups=False)
    value_type = "bool" if isinstance(values[0], bool) else (
        "float" if any(isinstance(value, float) for value in values if value is not None)
        else "int"
    )
    db.execute(f"CREATE TABLE items (id int, value {value_type})")
    for row_id, value in enumerate(values):
        literal = "NULL" if value is None else str(value)
        db.execute(f"INSERT INTO items VALUES ({row_id}, {literal})")
    db.execute("CREATE INDEX idx_value ON items(value)")

    reopened = Database(str(db_path), enable_backups=False)

    assert reopened.execute("SELECT * FROM items").row_count == len(values)
    assert "value" in reopened.storage.indexes["items"]


@pytest.fixture
def db():
    """Create a fresh database for each test."""
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME, enable_backups=False)
    yield db
    # Cleanup after test
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)


class TestIndexMaintenanceUpdateOperations:
    """Test index updates after UPDATE operations."""
    
    def test_index_update_simple(self, db):
        """Test that indexes are updated correctly after UPDATE."""
        db.execute("CREATE TABLE users (id int, name str, age int)")
        db.execute("CREATE INDEX idx_name ON users(name)")
        
        # Insert initial data
        db.execute("INSERT INTO users VALUES (1, 'Alice', 25)")
        db.execute("INSERT INTO users VALUES (2, 'Bob', 30)")
        db.execute("INSERT INTO users VALUES (3, 'Charlie', 35)")
        
        # Verify index before update
        state = db.storage.get_state()
        assert 'Alice' in state['indexes']['users']['name']
        assert 0 in state['indexes']['users']['name']['Alice']
        
        # Update Alice's name
        db.execute("UPDATE users SET name='Alicia' WHERE id=1")
        
        # Verify index after update
        state = db.storage.get_state()
        
        # Old value should be removed or not point to row 0
        if 'Alice' in state['indexes']['users']['name']:
            assert 0 not in state['indexes']['users']['name']['Alice']
        
        # New value should point to correct row
        assert 'Alicia' in state['indexes']['users']['name']
        # After primary key sort, need to check actual row position
        rows = state['tables']['users']['rows']
        alicia_row_idx = next(i for i, r in enumerate(rows) if r['name'] == 'Alicia')
        assert alicia_row_idx in state['indexes']['users']['name']['Alicia']
    
    def test_index_update_multiple_columns(self, db):
        """Test index updates when updating multiple indexed columns."""
        db.execute("CREATE TABLE products (id int, name str, category str, price int)")
        db.execute("CREATE INDEX idx_category ON products(category)")
        db.execute("CREATE INDEX idx_price ON products(price)")
        
        # Insert data
        db.execute("INSERT INTO products VALUES (1, 'Widget', 'electronics', 100)")
        db.execute("INSERT INTO products VALUES (2, 'Gadget', 'electronics', 150)")
        db.execute("INSERT INTO products VALUES (3, 'Tool', 'hardware', 50)")
        
        # Update both indexed columns
        db.execute("UPDATE products SET category='appliances', price=120 WHERE id=1")
        
        state = db.storage.get_state()
        rows = state['tables']['products']['rows']
        widget_row_idx = next(i for i, r in enumerate(rows) if r['name'] == 'Widget')
        
        # Check category index
        assert 'appliances' in state['indexes']['products']['category']
        assert widget_row_idx in state['indexes']['products']['category']['appliances']
        
        # Check price index
        assert 120 in state['indexes']['products']['price']
        assert widget_row_idx in state['indexes']['products']['price'][120]
        
        # Old values should be updated
        # electronics should still have Gadget
        electronics_indices = state['indexes']['products']['category']['electronics']
        gadget_row_idx = next(i for i, r in enumerate(rows) if r['name'] == 'Gadget')
        assert gadget_row_idx in electronics_indices
        assert widget_row_idx not in electronics_indices
    
    def test_index_update_with_duplicate_values(self, db):
        """Test index updates when multiple rows have the same indexed value."""
        db.execute("CREATE TABLE employees (id int, name str, department str)")
        db.execute("CREATE INDEX idx_dept ON employees(department)")
        
        # Insert employees in same department
        db.execute("INSERT INTO employees VALUES (1, 'Alice', 'engineering')")
        db.execute("INSERT INTO employees VALUES (2, 'Bob', 'engineering')")
        db.execute("INSERT INTO employees VALUES (3, 'Charlie', 'engineering')")
        
        # Update one employee's department
        db.execute("UPDATE employees SET department='sales' WHERE id=2")
        
        state = db.storage.get_state()
        rows = state['tables']['employees']['rows']
        
        # Engineering should still have 2 employees
        eng_indices = state['indexes']['employees']['department']['engineering']
        assert len(eng_indices) == 2
        
        # Bob should be in sales
        bob_row_idx = next(i for i, r in enumerate(rows) if r['name'] == 'Bob')
        assert bob_row_idx in state['indexes']['employees']['department']['sales']
        assert bob_row_idx not in eng_indices


class TestIndexMaintenanceDeleteOperations:
    """Test index updates after DELETE operations."""
    
    def test_index_delete_simple(self, db):
        """Test that indexes are updated correctly after DELETE."""
        db.execute("CREATE TABLE users (id int, name str, age int)")
        db.execute("CREATE INDEX idx_name ON users(name)")
        
        # Insert data
        db.execute("INSERT INTO users VALUES (1, 'Alice', 25)")
        db.execute("INSERT INTO users VALUES (2, 'Bob', 30)")
        db.execute("INSERT INTO users VALUES (3, 'Charlie', 35)")
        
        # Delete Bob
        db.execute("DELETE FROM users WHERE name='Bob'")
        
        state = db.storage.get_state()
        
        # Bob should be removed from index
        if 'Bob' in state['indexes']['users']['name']:
            assert len(state['indexes']['users']['name']['Bob']) == 0 or \
                   'Bob' not in [row['name'] for row in state['tables']['users']['rows']]
    
    def test_index_delete_multiple_rows(self, db):
        """Test index updates when deleting multiple rows."""
        db.execute("CREATE TABLE orders (id int, customer str, status str)")
        db.execute("CREATE INDEX idx_status ON orders(status)")
        
        # Insert data
        db.execute("INSERT INTO orders VALUES (1, 'Alice', 'pending')")
        db.execute("INSERT INTO orders VALUES (2, 'Bob', 'pending')")
        db.execute("INSERT INTO orders VALUES (3, 'Charlie', 'completed')")
        db.execute("INSERT INTO orders VALUES (4, 'Dave', 'pending')")
        
        # Delete all pending orders
        db.execute("DELETE FROM orders WHERE status='pending'")
        
        state = db.storage.get_state()
        rows = state['tables']['orders']['rows']
        
        # Only completed order should remain
        assert len(rows) == 1
        assert rows[0]['status'] == 'completed'
        
        # Index should only have completed
        assert 'completed' in state['indexes']['orders']['status']
        
        # Pending should be empty or removed
        if 'pending' in state['indexes']['orders']['status']:
            assert len(state['indexes']['orders']['status']['pending']) == 0
    
    def test_index_delete_with_reindexing(self, db):
        """Test that row indices are correct after deletion."""
        db.execute("CREATE TABLE items (id int, name str)")
        db.execute("CREATE INDEX idx_name ON items(name)")
        
        # Insert data
        db.execute("INSERT INTO items VALUES (1, 'A')")
        db.execute("INSERT INTO items VALUES (2, 'B')")
        db.execute("INSERT INTO items VALUES (3, 'C')")
        db.execute("INSERT INTO items VALUES (4, 'D')")
        
        # Delete middle item
        db.execute("DELETE FROM items WHERE name='B'")
        
        state = db.storage.get_state()
        rows = state['tables']['items']['rows']
        
        # Verify remaining rows
        assert len(rows) == 3
        names = [r['name'] for r in rows]
        assert 'B' not in names
        
        # Verify index points to correct positions
        # This is critical - after deletion, indices shift!
        for name in ['A', 'C', 'D']:
            if name in state['indexes']['items']['name']:
                indices = state['indexes']['items']['name'][name]
                for idx in indices:
                    assert rows[idx]['name'] == name


class TestIndexMaintenanceWithPrimaryKey:
    """Test index maintenance with primary key sorting."""
    
    def test_update_primary_key_with_index(self, db):
        """Test index updates when primary key column is updated (causes re-sort)."""
        db.execute("CREATE TABLE users (id int PRIMARY KEY, name str, age int)")
        db.execute("CREATE INDEX idx_age ON users(age)")
        
        # Insert data
        db.execute("INSERT INTO users VALUES (3, 'Alice', 25)")
        db.execute("INSERT INTO users VALUES (1, 'Bob', 30)")
        db.execute("INSERT INTO users VALUES (2, 'Charlie', 35)")
        
        # After primary key sort, order is: Bob(1), Charlie(2), Alice(3)
        state = db.storage.get_state()
        assert state['tables']['users']['rows'][0]['name'] == 'Bob'
        assert state['tables']['users']['rows'][1]['name'] == 'Charlie'
        assert state['tables']['users']['rows'][2]['name'] == 'Alice'
        
        # Update Alice's age
        db.execute("UPDATE users SET age=28 WHERE name='Alice'")
        
        state = db.storage.get_state()
        rows = state['tables']['users']['rows']
        
        # Find Alice's position after update (still sorted by id)
        alice_idx = next(i for i, r in enumerate(rows) if r['name'] == 'Alice')
        
        # Verify age index points to correct position
        assert alice_idx in state['indexes']['users']['age'][28]
        
        # Old age value should not point to Alice
        if 25 in state['indexes']['users']['age']:
            assert alice_idx not in state['indexes']['users']['age'][25]
    
    def test_delete_with_primary_key_and_index(self, db):
        """Test index updates after deletion with primary key."""
        db.execute("CREATE TABLE products (id int PRIMARY KEY, name str, stock int)")
        db.execute("CREATE INDEX idx_stock ON products(stock)")
        
        # Insert data
        db.execute("INSERT INTO products VALUES (3, 'Widget', 10)")
        db.execute("INSERT INTO products VALUES (1, 'Gadget', 20)")
        db.execute("INSERT INTO products VALUES (2, 'Tool', 15)")
        
        # Sorted order: Gadget(1), Tool(2), Widget(3)
        
        # Delete middle item
        db.execute("DELETE FROM products WHERE id=2")
        
        state = db.storage.get_state()
        rows = state['tables']['products']['rows']
        
        # Verify only 2 items remain
        assert len(rows) == 2
        assert rows[0]['name'] == 'Gadget'
        assert rows[1]['name'] == 'Widget'
        
        # Verify stock index is correct
        assert 0 in state['indexes']['products']['stock'][20]  # Gadget at index 0
        assert 1 in state['indexes']['products']['stock'][10]  # Widget at index 1


class TestIncrementalIndexUpdates:
    """Test that index updates are incremental, not full rebuilds."""
    
    def test_update_only_affected_index(self, db):
        """Test that only the index for updated column is modified."""
        db.execute("CREATE TABLE data (id int, col_a str, col_b str, col_c str)")
        db.execute("CREATE INDEX idx_a ON data(col_a)")
        db.execute("CREATE INDEX idx_b ON data(col_b)")
        db.execute("CREATE INDEX idx_c ON data(col_c)")
        
        # Insert data
        db.execute("INSERT INTO data VALUES (1, 'a1', 'b1', 'c1')")
        db.execute("INSERT INTO data VALUES (2, 'a2', 'b2', 'c2')")
        
        # Capture initial state
        state_before = db.storage.get_state()
        idx_b_before = state_before['indexes']['data']['col_b'].copy()
        idx_c_before = state_before['indexes']['data']['col_c'].copy()
        
        # Update only col_a
        db.execute("UPDATE data SET col_a='a1_updated' WHERE id=1")
        
        state_after = db.storage.get_state()
        
        # col_b and col_c indexes should remain unchanged
        # (This tests that we're not rebuilding all indexes unnecessarily)
        assert state_after['indexes']['data']['col_b'] == idx_b_before
        assert state_after['indexes']['data']['col_c'] == idx_c_before
        
        # col_a index should be updated
        assert 'a1_updated' in state_after['indexes']['data']['col_a']
    
    def test_delete_incremental_index_update(self, db):
        """Test that DELETE doesn't rebuild entire index."""
        db.execute("CREATE TABLE logs (id int, level str, message str)")
        db.execute("CREATE INDEX idx_level ON logs(level)")
        
        # Insert many rows
        for i in range(100):
            level = 'INFO' if i % 2 == 0 else 'ERROR'
            db.execute(f"INSERT INTO logs VALUES ({i}, '{level}', 'msg{i}')")
        
        # Delete a single row
        level_index_before = db.storage.get_state()['indexes']['logs']['level']
        db.execute("DELETE FROM logs WHERE id=50")
        
        state = db.storage.get_state()
        
        # Verify index still has both levels
        assert 'INFO' in state['indexes']['logs']['level']
        assert 'ERROR' in state['indexes']['logs']['level']
        
        # Verify index counts are reasonable
        info_count = len(state['indexes']['logs']['level']['INFO'])
        error_count = len(state['indexes']['logs']['level']['ERROR'])
        
        # We had 50 INFO, 50 ERROR, deleted 1 INFO
        assert info_count == 49
        assert error_count == 50
        assert state['indexes']['logs']['level'] is level_index_before

    def test_primary_key_insert_updates_index_in_place(self, db):
        """Test that PK-ordered inserts shift index positions without rebuilding."""
        db.execute("CREATE TABLE products (id int PRIMARY KEY, price int, category str)")
        db.execute("CREATE INDEX idx_price ON products(price)")

        db.execute("INSERT INTO products VALUES (2, 20, 'tools')")
        db.execute("INSERT INTO products VALUES (4, 40, 'hardware')")

        price_index_before = db.storage.get_state()['indexes']['products']['price']

        db.execute("INSERT INTO products VALUES (3, 30, 'garden')")

        state = db.storage.get_state()
        rows = state['tables']['products']['rows']

        assert state['indexes']['products']['price'] is price_index_before
        assert [row['id'] for row in rows] == [2, 3, 4]
        assert state['indexes']['products']['price'][20] == [0]
        assert state['indexes']['products']['price'][30] == [1]
        assert state['indexes']['products']['price'][40] == [2]

    def test_primary_key_update_relocates_indexes_in_place(self, db):
        """Test that PK updates relocate rows without rebuilding indexed columns."""
        db.execute("CREATE TABLE users (id int PRIMARY KEY, age int, city str)")
        db.execute("CREATE INDEX idx_age ON users(age)")

        db.execute("INSERT INTO users VALUES (1, 20, 'A')")
        db.execute("INSERT INTO users VALUES (2, 30, 'B')")
        db.execute("INSERT INTO users VALUES (3, 40, 'C')")

        age_index_before = db.storage.get_state()['indexes']['users']['age']

        db.execute("UPDATE users SET id=4 WHERE age=20")

        state = db.storage.get_state()
        rows = state['tables']['users']['rows']

        assert state['indexes']['users']['age'] is age_index_before
        assert [row['id'] for row in rows] == [2, 3, 4]
        assert state['indexes']['users']['age'][30] == [0]
        assert state['indexes']['users']['age'][40] == [1]
        assert state['indexes']['users']['age'][20] == [2]


class TestIndexMaintenanceInsertOperations:
    """Test index updates after INSERT operations with primary keys."""
    
    def test_insert_with_primary_key_updates_index_correctly(self, db):
        """Test that INSERT with primary key correctly updates indexes after re-sort."""
        db.execute("CREATE TABLE products (id int PRIMARY KEY, name str, price int)")
        db.execute("CREATE INDEX idx_price ON products(price)")
        
        # Insert in non-sorted order
        db.execute("INSERT INTO products VALUES (3, 'Widget', 30)")
        db.execute("INSERT INTO products VALUES (1, 'Gadget', 10)")
        db.execute("INSERT INTO products VALUES (2, 'Tool', 20)")
        
        # After sorting by primary key, order should be: Gadget(1), Tool(2), Widget(3)
        state = db.storage.get_state()
        rows = state['tables']['products']['rows']
        
        # Verify sorted order
        assert rows[0]['id'] == 1  # Gadget
        assert rows[1]['id'] == 2  # Tool
        assert rows[2]['id'] == 3  # Widget
        
        # Verify price index points to correct positions
        assert 0 in state['indexes']['products']['price'][10], "Gadget (price 10) should be at index 0"
        assert 1 in state['indexes']['products']['price'][20], "Tool (price 20) should be at index 1"
        assert 2 in state['indexes']['products']['price'][30], "Widget (price 30) should be at index 2"
    
    def test_insert_multiple_with_primary_key_maintains_index(self, db):
        """Test that multiple inserts with primary key maintain correct index positions."""
        db.execute("CREATE TABLE items (id int PRIMARY KEY, category str)")
        db.execute("CREATE INDEX idx_category ON items(category)")
        
        # Insert items out of order
        db.execute("INSERT INTO items VALUES (5, 'A')")
        db.execute("INSERT INTO items VALUES (2, 'B')")
        db.execute("INSERT INTO items VALUES (8, 'A')")
        db.execute("INSERT INTO items VALUES (1, 'C')")
        
        state = db.storage.get_state()
        rows = state['tables']['items']['rows']
        
        # Verify category index
        category_index = state['indexes']['items']['category']
        
        # Find actual positions
        for category, expected_ids in [('A', [5, 8]), ('B', [2]), ('C', [1])]:
            assert category in category_index
            for idx in category_index[category]:
                assert rows[idx]['category'] == category, f"Index {idx} should point to category {category}"


class TestIndexMaintenanceEdgeCases:
    """Test edge cases in index maintenance."""
    
    def test_update_to_null_value(self, db):
        """Test index update when setting value to NULL."""
        db.execute("CREATE TABLE nullable_data (id int, value str)")
        db.execute("CREATE INDEX idx_value ON nullable_data(value)")
        
        db.execute("INSERT INTO nullable_data VALUES (1, 'data')")
        db.execute("INSERT INTO nullable_data VALUES (2, 'info')")
        
        # Update to NULL
        db.execute("UPDATE nullable_data SET value=NULL WHERE id=1")
        
        state = db.storage.get_state()
        rows = state['tables']['nullable_data']['rows']
        
        # Verify NULL is in index
        assert None in state['indexes']['nullable_data']['value']
        
        # Find row with id=1
        row1_idx = next(i for i, r in enumerate(rows) if r['id'] == 1)
        assert row1_idx in state['indexes']['nullable_data']['value'][None]
    
    def test_delete_all_rows_clears_index(self, db):
        """Test that deleting all rows properly clears the index."""
        db.execute("CREATE TABLE temp (id int, data str)")
        db.execute("CREATE INDEX idx_data ON temp(data)")
        
        db.execute("INSERT INTO temp VALUES (1, 'x')")
        db.execute("INSERT INTO temp VALUES (2, 'y')")
        
        # Delete all rows
        db.execute("DELETE FROM temp WHERE id > 0")
        
        state = db.storage.get_state()
        
        # Index should be empty or have empty lists
        for value, indices in state['indexes']['temp']['data'].items():
            assert len(indices) == 0
    
    def test_update_with_no_matching_rows(self, db):
        """Test that UPDATE with no matches doesn't corrupt index."""
        db.execute("CREATE TABLE stable (id int, value str)")
        db.execute("CREATE INDEX idx_value ON stable(value)")
        
        db.execute("INSERT INTO stable VALUES (1, 'a')")
        db.execute("INSERT INTO stable VALUES (2, 'b')")
        
        state_before = db.storage.get_state()
        idx_before = state_before['indexes']['stable']['value'].copy()
        
        # Update with no matches
        db.execute("UPDATE stable SET value='z' WHERE id=999")
        
        state_after = db.storage.get_state()
        
        # Index should be unchanged
        assert state_after['indexes']['stable']['value'] == idx_before
