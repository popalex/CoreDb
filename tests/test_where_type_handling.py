"""
Tests for WHERE clause type-aware filtering.

These tests verify that WHERE clauses properly handle type comparisons
using the centralized type system instead of string-based comparisons.
"""

import os
import pytest

from coredb.database import Database
from coredb.exceptions import InvalidSQLStatementError

DB_NAME = 'test_where_types.db'

@pytest.fixture
def db():
    """Create a clean database for each test."""
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME, enable_backups=False)
    yield db
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)


class TestWhereClauseTypeHandling:
    """Test WHERE clause with proper type handling."""
    
    def test_where_int_comparison_with_string_value(self, db):
        """Test WHERE clause with int column accepts string value."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'first')")
        db.execute("INSERT INTO test VALUES (2, 'second')")
        db.execute("INSERT INTO test VALUES (3, 'third')")
        
        # WHERE clause with string '2' should match int 2
        result = db.execute("SELECT * FROM test WHERE id=2")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'value': 'second'}
        
        # Also test with quoted string
        result = db.execute("SELECT * FROM test WHERE id='2'")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'value': 'second'}
    
    def test_where_float_comparison_with_string_value(self, db):
        """Test WHERE clause with float column accepts string value."""
        db.execute("CREATE TABLE test (id int, price float)")
        db.execute("INSERT INTO test VALUES (1, 9.99)")
        db.execute("INSERT INTO test VALUES (2, 19.99)")
        db.execute("INSERT INTO test VALUES (3, 29.99)")
        
        # WHERE clause with string should match float
        result = db.execute("SELECT * FROM test WHERE price=19.99")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'price': 19.99}
    
    def test_where_string_comparison(self, db):
        """Test WHERE clause with string column."""
        db.execute("CREATE TABLE test (id int, name str)")
        db.execute("INSERT INTO test VALUES (1, 'Alice')")
        db.execute("INSERT INTO test VALUES (2, 'Bob')")
        db.execute("INSERT INTO test VALUES (3, 'Charlie')")
        
        result = db.execute("SELECT * FROM test WHERE name='Bob'")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'name': 'Bob'}
    
    def test_update_with_typed_where(self, db):
        """Test UPDATE with WHERE clause using proper type comparison."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'old')")
        db.execute("INSERT INTO test VALUES (2, 'old')")
        
        # Update using string WHERE value for int column
        db.execute("UPDATE test SET value='new' WHERE id='1'")
        
        result = db.execute("SELECT * FROM test")
        assert (1, 'new') in result
        assert (2, 'old') in result
    
    def test_delete_with_typed_where(self, db):
        """Test DELETE with WHERE clause using proper type comparison."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'first')")
        db.execute("INSERT INTO test VALUES (2, 'second')")
        db.execute("INSERT INTO test VALUES (3, 'third')")
        
        # Delete using string WHERE value for int column
        db.execute("DELETE FROM test WHERE id='2'")
        
        result = db.execute("SELECT * FROM test")
        assert len(result) == 2
        assert (2, 'second') not in result
    
    def test_where_with_null_comparison(self, db):
        """Test WHERE clause with NULL comparison."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'first')")
        db.execute("INSERT INTO test VALUES (2, NULL)")
        db.execute("INSERT INTO test VALUES (3, 'third')")
        
        result = db.execute("SELECT * FROM test WHERE value IS NULL")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'value': None}
    
    def test_where_with_mixed_types_in_batch(self, db):
        """Test WHERE filtering works after batch insert with type coercion."""
        db.execute("CREATE TABLE test (id int, score int)")
        db.execute("INSERT INTO test VALUES ('1', '100'), ('2', '200'), ('3', '300')")
        
        # All values were cast to int during insert, WHERE should work
        result = db.execute("SELECT * FROM test WHERE score=200")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'score': 200}
    
    def test_where_float_precision(self, db):
        """Test WHERE clause handles float precision correctly."""
        db.execute("CREATE TABLE test (id int, value float)")
        db.execute("INSERT INTO test VALUES (1, 0.1)")
        db.execute("INSERT INTO test VALUES (2, 0.2)")
        db.execute("INSERT INTO test VALUES (3, 0.3)")
        
        result = db.execute("SELECT * FROM test WHERE value=0.2")
        assert len(result) == 1
        assert result[0]['id'] == 2
    
    def test_where_type_mismatch_graceful_handling(self, db):
        """Test WHERE clause handles type conversion errors gracefully."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'first')")
        
        # This should not crash - will fall back to string comparison
        result = db.execute("SELECT * FROM test WHERE id='not_a_number'")
        # No match expected since 'not_a_number' can't be cast to int
        assert len(result) == 0
    
    def test_where_with_joins_typed(self, db):
        """Test WHERE clause in JOIN queries with proper typing."""
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
        
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        db.execute("INSERT INTO users VALUES (2, 'Bob')")
        db.execute("INSERT INTO orders VALUES (101, 1, 99.99)")
        db.execute("INSERT INTO orders VALUES (102, 2, 149.99)")
        
        # WHERE with string value for int column
        result = db.execute("SELECT users.name, orders.amount FROM users INNER JOIN orders ON users.id = orders.user_id WHERE users.id='1'")
        assert len(result) == 1
        assert result[0] == {'users.name': 'Alice', 'orders.amount': 99.99}
    
    def test_select_with_order_by_and_typed_where(self, db):
        """Test combining WHERE with ORDER BY using typed comparisons."""
        db.execute("CREATE TABLE test (id int, score int)")
        db.execute("INSERT INTO test VALUES (1, 100)")
        db.execute("INSERT INTO test VALUES (2, 200)")
        db.execute("INSERT INTO test VALUES (3, 150)")
        
        # Using string WHERE value
        result = db.execute("SELECT * FROM test WHERE id='2' ORDER BY score DESC")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'score': 200}
    
    def test_where_limit_offset_with_typed_comparison(self, db):
        """Test WHERE with LIMIT and OFFSET using typed comparisons."""
        db.execute("CREATE TABLE test (category int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'a')")
        db.execute("INSERT INTO test VALUES (1, 'b')")
        db.execute("INSERT INTO test VALUES (1, 'c')")
        db.execute("INSERT INTO test VALUES (2, 'd')")
        
        # WHERE with string for int column
        result = db.execute("SELECT * FROM test WHERE category='1' LIMIT 2")
        assert len(result) == 2
        assert all(row['category'] == 1 for row in result)


class TestWhereClauseEdgeCases:
    """Test edge cases in WHERE clause type handling."""
    
    def test_where_empty_string_vs_null(self, db):
        """Test WHERE clause distinguishes between empty string and NULL."""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, '')")
        db.execute("INSERT INTO test VALUES (2, NULL)")
        db.execute("INSERT INTO test VALUES (3, 'text')")
        
        # Empty string is not NULL
        result = db.execute("SELECT * FROM test WHERE value=''")
        assert len(result) == 1
        assert result[0] == {'id': 1, 'value': ''}
        
        result = db.execute("SELECT * FROM test WHERE value IS NULL")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'value': None}
    
    def test_where_zero_vs_null(self, db):
        """Test WHERE clause distinguishes between 0 and NULL."""
        db.execute("CREATE TABLE test (id int, value int)")
        db.execute("INSERT INTO test VALUES (1, 0)")
        db.execute("INSERT INTO test VALUES (2, NULL)")
        db.execute("INSERT INTO test VALUES (3, 5)")
        
        result = db.execute("SELECT * FROM test WHERE value=0")
        assert len(result) == 1
        assert result[0] == {'id': 1, 'value': 0}
        
        result = db.execute("SELECT * FROM test WHERE value IS NULL")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'value': None}
    
    def test_where_negative_numbers(self, db):
        """Test WHERE clause handles negative numbers correctly."""
        db.execute("CREATE TABLE test (id int, value int)")
        db.execute("INSERT INTO test VALUES (1, -10)")
        db.execute("INSERT INTO test VALUES (2, 0)")
        db.execute("INSERT INTO test VALUES (3, 10)")
        
        result = db.execute("SELECT * FROM test WHERE value=-10")
        assert len(result) == 1
        assert result[0] == {'id': 1, 'value': -10}
    
    def test_where_scientific_notation(self, db):
        """Test WHERE clause handles scientific notation for floats."""
        db.execute("CREATE TABLE test (id int, value float)")
        db.execute("INSERT INTO test VALUES (1, 1e-3)")
        db.execute("INSERT INTO test VALUES (2, 1e3)")
        
        result = db.execute("SELECT * FROM test WHERE value=0.001")
        assert len(result) == 1
        assert result[0] == {'id': 1, 'value': 0.001}
