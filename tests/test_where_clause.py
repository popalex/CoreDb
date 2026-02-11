"""
Comprehensive tests for WHERE clause functionality.

Tests all comparison operators and logical operators through actual database queries.
"""

import os
import pytest

from coredb.database import Database
from coredb.exceptions import InvalidSQLStatementError, WhereClauseError

DB_NAME = 'test_where.db'


@pytest.fixture
def db():
    """Create a clean database for each test."""
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
    db = Database(DB_NAME, enable_backups=False)
    yield db
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)


class TestComparisonOperators:
    """Test all comparison operators: =, <, >, <=, >=, !=, <>, LIKE, IN, BETWEEN"""
    
    def test_equals_operator(self, db):
        """Test = operator"""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'a'), (2, 'b'), (3, 'c')")
        
        result = db.execute("SELECT * FROM test WHERE id = 2")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'value': 'b'}
    
    def test_not_equals_operator(self, db):
        """Test != operator"""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'a'), (2, 'b'), (3, 'c')")
        
        result = db.execute("SELECT * FROM test WHERE id != 2")
        assert len(result) == 2
        assert (2, 'b') not in result
    
    def test_not_equals_alternative_operator(self, db):
        """Test <> operator (alternative for !=)"""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'a'), (2, 'b'), (3, 'c')")
        
        result = db.execute("SELECT * FROM test WHERE id <> 2")
        assert len(result) == 2
        assert (2, 'b') not in result
    
    def test_less_than_operator(self, db):
        """Test < operator"""
        db.execute("CREATE TABLE test (id int, score int)")
        db.execute("INSERT INTO test VALUES (1, 50), (2, 75), (3, 90)")
        
        result = db.execute("SELECT * FROM test WHERE score < 80")
        assert len(result) == 2
        assert all(row['score'] < 80 for row in result)
    
    def test_greater_than_operator(self, db):
        """Test > operator"""
        db.execute("CREATE TABLE test (id int, score int)")
        db.execute("INSERT INTO test VALUES (1, 50), (2, 75), (3, 90)")
        
        result = db.execute("SELECT * FROM test WHERE score > 60")
        assert len(result) == 2
        assert all(row['score'] > 60 for row in result)
    
    def test_less_than_or_equal_operator(self, db):
        """Test <= operator"""
        db.execute("CREATE TABLE test (id int, score int)")
        db.execute("INSERT INTO test VALUES (1, 50), (2, 75), (3, 90)")
        
        result = db.execute("SELECT * FROM test WHERE score <= 75")
        assert len(result) == 2
        assert all(row['score'] <= 75 for row in result)
    
    def test_greater_than_or_equal_operator(self, db):
        """Test >= operator"""
        db.execute("CREATE TABLE test (id int, score int)")
        db.execute("INSERT INTO test VALUES (1, 50), (2, 75), (3, 90)")
        
        result = db.execute("SELECT * FROM test WHERE score >= 75")
        assert len(result) == 2
        assert all(row['score'] >= 75 for row in result)
    
    def test_like_operator_with_percent(self, db):
        """Test LIKE operator with % wildcard"""
        db.execute("CREATE TABLE test (id int, name str)")
        db.execute("INSERT INTO test VALUES (1, 'John Doe'), (2, 'Jane Smith'), (3, 'John Smith')")
        
        result = db.execute("SELECT * FROM test WHERE name LIKE 'John%'")
        assert len(result) == 2
        assert all(row['name'].startswith('John') for row in result)
    
    def test_like_operator_with_underscore(self, db):
        """Test LIKE operator with _ wildcard"""
        db.execute("CREATE TABLE test (id int, code str)")
        db.execute("INSERT INTO test VALUES (1, 'A1'), (2, 'A2'), (3, 'B1')")
        
        result = db.execute("SELECT * FROM test WHERE code LIKE 'A_'")
        assert len(result) == 2
        assert all(row['code'].startswith('A') and len(row['code']) == 2 for row in result)
    
    def test_like_operator_case_insensitive(self, db):
        """Test LIKE operator is case-insensitive"""
        db.execute("CREATE TABLE test (id int, name str)")
        db.execute("INSERT INTO test VALUES (1, 'JOHN'), (2, 'john'), (3, 'Jane')")
        
        result = db.execute("SELECT * FROM test WHERE name LIKE 'john'")
        assert len(result) == 2
    
    def test_in_operator_with_integers(self, db):
        """Test IN operator with integers"""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'a'), (2, 'b'), (3, 'c'), (4, 'd')")
        
        result = db.execute("SELECT * FROM test WHERE id IN (1, 3, 5)")
        assert len(result) == 2
        assert (1, 'a') in result
        assert (3, 'c') in result
    
    def test_in_operator_with_strings(self, db):
        """Test IN operator with strings"""
        db.execute("CREATE TABLE test (id int, status str)")
        db.execute("INSERT INTO test VALUES (1, 'active'), (2, 'pending'), (3, 'inactive')")
        
        result = db.execute("SELECT * FROM test WHERE status IN ('active', 'pending')")
        assert len(result) == 2
        assert all(row['status'] in ('active', 'pending') for row in result)
    
    def test_between_operator_with_integers(self, db):
        """Test BETWEEN operator with integers"""
        db.execute("CREATE TABLE test (id int, score int)")
        db.execute("INSERT INTO test VALUES (1, 50), (2, 75), (3, 90), (4, 100)")
        
        result = db.execute("SELECT * FROM test WHERE score BETWEEN 60 AND 90")
        assert len(result) == 2
        assert all(60 <= row['score'] <= 90 for row in result)
    
    def test_between_operator_with_floats(self, db):
        """Test BETWEEN operator with floats"""
        db.execute("CREATE TABLE test (id int, price float)")
        db.execute("INSERT INTO test VALUES (1, 9.99), (2, 19.99), (3, 29.99)")
        
        result = db.execute("SELECT * FROM test WHERE price BETWEEN 15.0 AND 25.0")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'price': 19.99}


class TestLogicalOperators:
    """Test logical operators: AND, OR, NOT"""
    
    def test_and_operator(self, db):
        """Test AND operator"""
        db.execute("CREATE TABLE test (id int, age int, status str)")
        db.execute("INSERT INTO test VALUES (1, 25, 'active'), (2, 30, 'inactive'), (3, 35, 'active')")
        
        result = db.execute("SELECT * FROM test WHERE age > 28 AND status = 'active'")
        assert len(result) == 1
        assert result[0] == {'id': 3, 'age': 35, 'status': 'active'}
    
    def test_or_operator(self, db):
        """Test OR operator"""
        db.execute("CREATE TABLE test (id int, age int, status str)")
        db.execute("INSERT INTO test VALUES (1, 25, 'active'), (2, 30, 'inactive'), (3, 35, 'active')")
        
        result = db.execute("SELECT * FROM test WHERE age < 28 OR status = 'inactive'")
        assert len(result) == 2
        assert (1, 25, 'active') in result
        assert (2, 30, 'inactive') in result
    
    def test_not_operator(self, db):
        """Test NOT operator"""
        db.execute("CREATE TABLE test (id int, status str)")
        db.execute("INSERT INTO test VALUES (1, 'active'), (2, 'inactive'), (3, 'active')")
        
        result = db.execute("SELECT * FROM test WHERE NOT status = 'active'")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'status': 'inactive'}
    
    def test_complex_and_or_combination(self, db):
        """Test combination of AND and OR operators"""
        db.execute("CREATE TABLE test (id int, age int, status str, score int)")
        db.execute("INSERT INTO test VALUES (1, 25, 'active', 80)")
        db.execute("INSERT INTO test VALUES (2, 30, 'inactive', 90)")
        db.execute("INSERT INTO test VALUES (3, 35, 'active', 70)")
        db.execute("INSERT INTO test VALUES (4, 40, 'active', 95)")
        
        # (age > 30 AND status = 'active') OR score > 85
        result = db.execute("SELECT * FROM test WHERE age > 30 AND status = 'active' OR score > 85")
        assert len(result) == 3  # id 2 (score 90), id 3 (age 35, active), id 4 (both conditions)
    
    def test_parentheses_for_precedence(self, db):
        """Test parentheses to control operator precedence"""
        db.execute("CREATE TABLE test (id int, age int, status str, score int)")
        db.execute("INSERT INTO test VALUES (1, 25, 'active', 80)")
        db.execute("INSERT INTO test VALUES (2, 30, 'inactive', 90)")
        db.execute("INSERT INTO test VALUES (3, 35, 'active', 70)")
        db.execute("INSERT INTO test VALUES (4, 40, 'active', 95)")
        
        # age > 30 AND (status = 'active' OR score > 85)
        result = db.execute("SELECT * FROM test WHERE age > 30 AND (status = 'active' OR score > 85)")
        assert len(result) == 2  # id 3 (age 35, active), id 4 (age 40, active)
    
    def test_multiple_and_conditions(self, db):
        """Test multiple AND conditions"""
        db.execute("CREATE TABLE test (id int, age int, status str, score int)")
        db.execute("INSERT INTO test VALUES (1, 25, 'active', 80)")
        db.execute("INSERT INTO test VALUES (2, 30, 'active', 90)")
        db.execute("INSERT INTO test VALUES (3, 35, 'active', 95)")
        
        result = db.execute("SELECT * FROM test WHERE age > 28 AND status = 'active' AND score > 85")
        assert len(result) == 2
        assert (2, 30, 'active', 90) in result
        assert (3, 35, 'active', 95) in result
    
    def test_not_with_and(self, db):
        """Test NOT combined with AND"""
        db.execute("CREATE TABLE test (id int, age int, status str)")
        db.execute("INSERT INTO test VALUES (1, 25, 'active'), (2, 30, 'inactive'), (3, 35, 'active')")
        
        result = db.execute("SELECT * FROM test WHERE NOT status = 'inactive' AND age > 28")
        assert len(result) == 1
        assert result[0] == {'id': 3, 'age': 35, 'status': 'active'}


class TestComplexQueries:
    """Test complex WHERE clauses with multiple features"""
    
    def test_where_with_joins(self, db):
        """Test WHERE clause in JOIN queries"""
        db.execute("CREATE TABLE users (id int, name str, age int)")
        db.execute("CREATE TABLE orders (id int, user_id int, amount float)")
        
        db.execute("INSERT INTO users VALUES (1, 'Alice', 30), (2, 'Bob', 25)")
        db.execute("INSERT INTO orders VALUES (101, 1, 99.99), (102, 2, 149.99)")
        
        result = db.execute(
            "SELECT users.name, orders.amount FROM users "
            "INNER JOIN orders ON users.id = orders.user_id "
            "WHERE orders.amount > 75.0 AND users.age >= 30"
        )
        # Should get Alice with amount 99.99 (> 75.0 and age >= 30)
        assert len(result) == 1
        assert result[0] == {'users.name': 'Alice', 'orders.amount': 99.99}
    
    def test_where_with_order_by(self, db):
        """Test WHERE clause with ORDER BY"""
        db.execute("CREATE TABLE test (id int, score int)")
        db.execute("INSERT INTO test VALUES (1, 75), (2, 90), (3, 85), (4, 60)")
        
        result = db.execute("SELECT * FROM test WHERE score >= 70 ORDER BY score DESC")
        assert len(result) == 3
        assert result[0] == {'id': 2, 'score': 90}
        assert result[1] == {'id': 3, 'score': 85}
        assert result[2] == {'id': 1, 'score': 75}
    
    def test_where_with_limit_offset(self, db):
        """Test WHERE clause with LIMIT and OFFSET"""
        db.execute("CREATE TABLE test (id int, category str)")
        db.execute("INSERT INTO test VALUES (1, 'A'), (2, 'A'), (3, 'A'), (4, 'B'), (5, 'A')")
        
        result = db.execute("SELECT * FROM test WHERE category = 'A' LIMIT 2 OFFSET 1")
        assert len(result) == 2
        # Should skip the first 'A' and get the next 2
    
    def test_update_with_complex_where(self, db):
        """Test UPDATE with complex WHERE clause"""
        db.execute("CREATE TABLE test (id int, age int, status str, score int)")
        db.execute("INSERT INTO test VALUES (1, 25, 'active', 80)")
        db.execute("INSERT INTO test VALUES (2, 30, 'active', 90)")
        db.execute("INSERT INTO test VALUES (3, 35, 'inactive', 70)")
        
        db.execute("UPDATE test SET status = 'premium' WHERE age > 28 AND score >= 85")
        
        result = db.execute("SELECT * FROM test WHERE status = 'premium'")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'age': 30, 'status': 'premium', 'score': 90}
    
    def test_delete_with_complex_where(self, db):
        """Test DELETE with complex WHERE clause"""
        db.execute("CREATE TABLE test (id int, age int, status str)")
        db.execute("INSERT INTO test VALUES (1, 25, 'active'), (2, 30, 'inactive'), (3, 35, 'active')")
        
        db.execute("DELETE FROM test WHERE status = 'inactive' OR age < 28")
        
        result = db.execute("SELECT * FROM test")
        assert len(result) == 1
        assert result[0] == {'id': 3, 'age': 35, 'status': 'active'}


class TestEdgeCases:
    """Test edge cases and special scenarios"""
    
    def test_null_with_equals(self, db):
        """Test NULL comparisons with = operator"""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'a'), (2, NULL), (3, 'c')")
        
        result = db.execute("SELECT * FROM test WHERE value = NULL")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'value': None}
    
    def test_null_with_not_equals(self, db):
        """Test NULL comparisons with != operator"""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'a'), (2, NULL), (3, 'c')")
        
        result = db.execute("SELECT * FROM test WHERE value != NULL")
        # In SQL, NULL != NULL is false, so we should get non-NULL values
        assert len(result) == 2
        assert all(row['value'] is not None for row in result)
    
    def test_like_with_special_characters(self, db):
        """Test LIKE with regex special characters in pattern"""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'test.com'), (2, 'test@com'), (3, 'testcom')")
        
        result = db.execute("SELECT * FROM test WHERE value LIKE 'test%com'")
        assert len(result) == 3  # All match
    
    def test_in_with_null(self, db):
        """Test IN operator with NULL in list"""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'a'), (2, NULL), (3, 'c')")
        
        result = db.execute("SELECT * FROM test WHERE value IN ('a', NULL)")
        assert len(result) == 2
    
    def test_between_boundary_values(self, db):
        """Test BETWEEN with boundary values (inclusive)"""
        db.execute("CREATE TABLE test (id int, value int)")
        db.execute("INSERT INTO test VALUES (1, 10), (2, 20), (3, 30)")
        
        result = db.execute("SELECT * FROM test WHERE value BETWEEN 10 AND 20")
        assert len(result) == 2
        assert (1, 10) in result
        assert (2, 20) in result
    
    def test_comparison_with_type_coercion(self, db):
        """Test comparison operators with type coercion"""
        db.execute("CREATE TABLE test (id int, score int)")
        db.execute("INSERT INTO test VALUES (1, 50), (2, 75), (3, 100)")
        
        # String value should be coerced to int
        result = db.execute("SELECT * FROM test WHERE score > '60'")
        assert len(result) == 2
    
    def test_empty_result_set(self, db):
        """Test WHERE clause that matches no rows"""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'a'), (2, 'b')")
        
        result = db.execute("SELECT * FROM test WHERE value = 'z'")
        assert len(result) == 0
    
    def test_where_on_empty_table(self, db):
        """Test WHERE clause on empty table"""
        db.execute("CREATE TABLE test (id int, value str)")
        
        result = db.execute("SELECT * FROM test WHERE id = 1")
        assert len(result) == 0


class TestBackwardsCompatibility:
    """Ensure new WHERE clause implementation maintains backwards compatibility"""
    
    def test_simple_equality_still_works(self, db):
        """Test that simple WHERE id=5 still works"""
        db.execute("CREATE TABLE test (id int, value str)")
        db.execute("INSERT INTO test VALUES (1, 'a'), (2, 'b'), (3, 'c')")
        
        result = db.execute("SELECT * FROM test WHERE id=2")
        assert len(result) == 1
        assert result[0] == {'id': 2, 'value': 'b'}
    
    def test_string_equality_with_quotes(self, db):
        """Test WHERE name='John' still works"""
        db.execute("CREATE TABLE test (id int, name str)")
        db.execute("INSERT INTO test VALUES (1, 'John'), (2, 'Jane')")
        
        result = db.execute("SELECT * FROM test WHERE name='John'")
        assert len(result) == 1
        assert result[0] == {'id': 1, 'name': 'John'}
    
    def test_existing_where_tests_still_pass(self, db):
        """Test that existing WHERE clause usage patterns still work"""
        db.execute("CREATE TABLE test (id int, age int, name str)")
        db.execute("INSERT INTO test VALUES (1, 25, 'Alice'), (2, 30, 'Bob')")
        
        # Test from test_where_type_handling.py
        result = db.execute("SELECT * FROM test WHERE id=1")
        assert len(result) == 1
        
        result = db.execute("SELECT * FROM test WHERE age=30")
        assert len(result) == 1
        
        result = db.execute("SELECT * FROM test WHERE name='Alice'")
        assert len(result) == 1
