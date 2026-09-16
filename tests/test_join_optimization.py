"""
Tests for Join Optimization: hash join, sort-merge join, and index-nested-loop join.

Covers:
- Strategy selection by the query planner
- Correctness of each join algorithm (INNER, LEFT, RIGHT)
- EXPLAIN output for each strategy
- Edge cases (empty tables, NULLs, duplicate keys)
- Threshold behavior for strategy switching
"""

import pytest
import os
from coredb.database import Database
from coredb.exceptions import InvalidSQLStatementError
from coredb.query_plan import JoinPlan
from coredb.sql_parser import SQLParser


# ===== Fixtures =====

@pytest.fixture
def db_path(tmp_path):
    """Create a temporary database path."""
    return str(tmp_path / "test_join_opt.db")


@pytest.fixture
def db(db_path):
    """Create a clean database for each test."""
    db = Database(db_path)
    yield db
    if os.path.exists(db_path):
        os.remove(db_path)


@pytest.fixture
def small_tables_db(db):
    """Database with small tables (< 100 rows) and no indexes on join columns."""
    db.execute("CREATE TABLE users (id int, name str)")
    db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    
    user_values = ", ".join(f"({i}, 'User{i}')" for i in range(1, 11))
    order_values = ", ".join(
        f"({i}, {(i % 10) + 1}, {i * 100})" for i in range(1, 16)
    )
    db.execute(f"INSERT INTO users VALUES {user_values}")
    db.execute(f"INSERT INTO orders VALUES {order_values}")
    
    return db


@pytest.fixture
def indexed_db(db):
    """Database with indexes on join columns."""
    db.execute("CREATE TABLE users (id int, name str)")
    db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    db.execute("CREATE INDEX idx_users_id ON users (id)")
    db.execute("CREATE INDEX idx_orders_user_id ON orders (user_id)")
    
    user_values = ", ".join(f"({i}, 'User{i}')" for i in range(1, 11))
    order_values = ", ".join(
        f"({i}, {(i % 10) + 1}, {i * 100})" for i in range(1, 16)
    )
    db.execute(f"INSERT INTO users VALUES {user_values}")
    db.execute(f"INSERT INTO orders VALUES {order_values}")
    
    return db


@pytest.fixture
def medium_tables_db(db):
    """Database with medium-sized tables (>= 100 rows) for hash join threshold."""
    db.execute("CREATE TABLE users (id int, name str)")
    db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    
    # Batch insert users (120 rows)
    user_values = ", ".join(f"({i}, 'User{i}')" for i in range(1, 121))
    db.execute(f"INSERT INTO users VALUES {user_values}")
    
    # Batch insert orders (150 rows)
    order_values = ", ".join(f"({i}, {(i % 120) + 1}, {i * 10})" for i in range(1, 151))
    db.execute(f"INSERT INTO orders VALUES {order_values}")
    
    return db


@pytest.fixture
def large_tables_db(db):
    """Database with large tables (>= 500 rows) for sort-merge join threshold."""
    db.execute("CREATE TABLE users (id int, name str)")
    db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    
    # Batch insert users (600 rows)
    user_values = ", ".join(f"({i}, 'User{i}')" for i in range(1, 601))
    db.execute(f"INSERT INTO users VALUES {user_values}")
    
    # Batch insert orders (700 rows)
    order_values = ", ".join(f"({i}, {(i % 600) + 1}, {i * 10})" for i in range(1, 701))
    db.execute(f"INSERT INTO orders VALUES {order_values}")
    
    return db


# ===== Test Category 1: Strategy Selection =====

def test_nested_loop_for_small_no_index(small_tables_db):
    """Small tables without indexes should use nested loop."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    schema_state = small_tables_db.transactions.get_current_state()
    plan = small_tables_db.query_planner.plan(query, schema_state)
    
    assert plan.join_plan.strategy == 'nested_loop'


def test_index_nested_loop_with_right_index(db):
    """Index on right table's join column should use index nested loop."""
    db.execute("CREATE TABLE users (id int, name str)")
    db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    db.execute("CREATE INDEX idx_orders_uid ON orders (user_id)")
    db.execute("INSERT INTO users VALUES (1, 'Alice')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100)")
    
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    schema_state = db.transactions.get_current_state()
    plan = db.query_planner.plan(query, schema_state)
    
    assert plan.join_plan.strategy == 'index_nested_loop'
    assert plan.join_plan.index_side == 'right'
    assert plan.join_plan.index_name == 'idx_orders_uid'


def test_index_nested_loop_with_left_index(db):
    """Index on left table's join column should use index nested loop."""
    db.execute("CREATE TABLE users (id int, name str)")
    db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    db.execute("CREATE INDEX idx_users_id ON users (id)")
    db.execute("INSERT INTO users VALUES (1, 'Alice')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100)")
    
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    schema_state = db.transactions.get_current_state()
    plan = db.query_planner.plan(query, schema_state)
    
    assert plan.join_plan.strategy == 'index_nested_loop'
    assert plan.join_plan.index_side == 'left'
    assert plan.join_plan.index_name == 'idx_users_id'


def test_index_nested_loop_prefers_right_index(indexed_db):
    """When both sides have indexes, prefer index on right (inner) table."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    schema_state = indexed_db.transactions.get_current_state()
    plan = indexed_db.query_planner.plan(query, schema_state)
    
    assert plan.join_plan.strategy == 'index_nested_loop'
    assert plan.join_plan.index_side == 'right'


def test_hash_join_for_medium_tables(medium_tables_db):
    """Medium tables without indexes should use hash join."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    schema_state = medium_tables_db.transactions.get_current_state()
    plan = medium_tables_db.query_planner.plan(query, schema_state)
    
    assert plan.join_plan.strategy == 'hash_join'
    assert plan.join_plan.build_side in ('left', 'right')


def test_sort_merge_for_large_tables(large_tables_db):
    """Large tables without indexes should use sort-merge join."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    schema_state = large_tables_db.transactions.get_current_state()
    plan = large_tables_db.query_planner.plan(query, schema_state)
    
    assert plan.join_plan.strategy == 'sort_merge_join'


def test_index_trumps_sort_merge_for_large_tables(db):
    """Index nested loop should be preferred even for large tables if index exists."""
    db.execute("CREATE TABLE users (id int, name str)")
    db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    db.execute("CREATE INDEX idx_orders_uid ON orders (user_id)")
    
    user_values = ", ".join(f"({i}, 'User{i}')" for i in range(1, 601))
    order_values = ", ".join(
        f"({i}, {(i % 600) + 1}, {i * 10})" for i in range(1, 701)
    )
    db.execute(f"INSERT INTO users VALUES {user_values}")
    db.execute(f"INSERT INTO orders VALUES {order_values}")
    
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    schema_state = db.transactions.get_current_state()
    plan = db.query_planner.plan(query, schema_state)
    
    assert plan.join_plan.strategy == 'index_nested_loop'


def test_nested_loop_for_cross_join(small_tables_db):
    """CROSS JOIN always uses nested loop."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users CROSS JOIN orders")
    
    schema_state = small_tables_db.transactions.get_current_state()
    plan = small_tables_db.query_planner.plan(query, schema_state)
    
    assert plan.join_plan.strategy == 'nested_loop'


def test_estimated_rows_populated(indexed_db):
    """JoinPlan should have estimated_rows populated."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    schema_state = indexed_db.transactions.get_current_state()
    plan = indexed_db.query_planner.plan(query, schema_state)
    
    assert plan.join_plan.estimated_rows is not None
    assert plan.join_plan.estimated_rows > 0


# ===== Test Category 2: Sort-Merge Join Correctness =====

def test_sort_merge_inner_join(large_tables_db):
    """Sort-merge INNER JOIN produces correct results."""
    result = large_tables_db.execute(
        "SELECT users.id, orders.user_id FROM users "
        "INNER JOIN orders ON users.id = orders.user_id"
    )
    
    # Verify all matched rows exist and values match
    for row in result.rows:
        assert row['users.id'] == row['orders.user_id']
    
    assert result.row_count > 0


def test_sort_merge_left_join(large_tables_db):
    """Sort-merge LEFT JOIN includes unmatched left rows."""
    # Add a user with no orders
    large_tables_db.execute("INSERT INTO users VALUES (9999, 'NoOrders')")
    
    result = large_tables_db.execute(
        "SELECT users.id, users.name, orders.user_id FROM users "
        "LEFT JOIN orders ON users.id = orders.user_id"
    )
    
    # Find the unmatched user
    no_order_rows = [r for r in result.rows if r['users.id'] == 9999]
    assert len(no_order_rows) >= 1
    assert no_order_rows[0]['orders.user_id'] is None


def test_sort_merge_right_join(large_tables_db):
    """Sort-merge RIGHT JOIN includes unmatched right rows."""
    # Add an order for a non-existent user
    large_tables_db.execute("INSERT INTO orders VALUES (9999, 9999, 500)")
    
    result = large_tables_db.execute(
        "SELECT users.id, orders.user_id, orders.amount FROM users "
        "RIGHT JOIN orders ON users.id = orders.user_id"
    )
    
    # Find the unmatched order
    orphan_rows = [r for r in result.rows if r['orders.user_id'] == 9999]
    assert len(orphan_rows) >= 1
    assert orphan_rows[0]['users.id'] is None


def test_sort_merge_handles_duplicates(large_tables_db):
    """Sort-merge correctly handles duplicate join keys (cross-product of groups)."""
    # In large_tables_db, orders user_id wraps around, so some users have multiple orders
    result = large_tables_db.execute(
        "SELECT users.id, orders.id FROM users "
        "INNER JOIN orders ON users.id = orders.user_id"
    )
    
    # user_id 1 should match multiple orders (1, 601 if present)
    user1_rows = [r for r in result.rows if r['users.id'] == 1]
    assert len(user1_rows) >= 1


# ===== Test Category 3: Index Nested Loop Join Correctness =====

def test_index_nl_inner_join(indexed_db):
    """Index nested loop INNER JOIN produces correct results."""
    result = indexed_db.execute(
        "SELECT users.id, orders.user_id, orders.amount FROM users "
        "INNER JOIN orders ON users.id = orders.user_id"
    )
    
    for row in result.rows:
        assert row['users.id'] == row['orders.user_id']
    
    assert result.row_count > 0


def test_index_nl_left_join(indexed_db):
    """Index nested loop LEFT JOIN includes unmatched left rows."""
    # User 10 has user_id 10 orders (from fixture: user_id = (i%10)+1, so no user_id=10 for i%10=9, i.e., i=9: user_id=10)
    # Add a user with no matching orders
    indexed_db.execute("INSERT INTO users VALUES (99, 'NoOrders')")
    
    result = indexed_db.execute(
        "SELECT users.id, users.name, orders.user_id FROM users "
        "LEFT JOIN orders ON users.id = orders.user_id"
    )
    
    no_order_rows = [r for r in result.rows if r['users.id'] == 99]
    assert len(no_order_rows) >= 1
    assert no_order_rows[0]['orders.user_id'] is None


def test_index_nl_right_join(indexed_db):
    """Index nested loop RIGHT JOIN includes unmatched right rows."""
    indexed_db.execute("INSERT INTO orders VALUES (99, 99, 9900)")
    
    result = indexed_db.execute(
        "SELECT users.id, orders.user_id, orders.amount FROM users "
        "RIGHT JOIN orders ON users.id = orders.user_id"
    )
    
    orphan_rows = [r for r in result.rows if r['orders.user_id'] == 99]
    assert len(orphan_rows) >= 1
    assert orphan_rows[0]['users.id'] is None


def test_index_nl_with_left_index_only(db):
    """Index NL with index on left table only."""
    db.execute("CREATE TABLE users (id int, name str)")
    db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    db.execute("CREATE INDEX idx_users_id ON users (id)")
    
    db.execute("INSERT INTO users VALUES (1, 'Alice')")
    db.execute("INSERT INTO users VALUES (2, 'Bob')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100)")
    db.execute("INSERT INTO orders VALUES (2, 1, 200)")
    db.execute("INSERT INTO orders VALUES (3, 2, 300)")
    
    result = db.execute(
        "SELECT users.id, users.name, orders.amount FROM users "
        "INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert result.row_count == 3
    amounts = sorted([r['orders.amount'] for r in result.rows])
    assert amounts == [100, 200, 300]


def test_index_nl_with_right_index_only(db):
    """Index NL with index on right table only."""
    db.execute("CREATE TABLE users (id int, name str)")
    db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    db.execute("CREATE INDEX idx_orders_uid ON orders (user_id)")
    
    db.execute("INSERT INTO users VALUES (1, 'Alice')")
    db.execute("INSERT INTO users VALUES (2, 'Bob')")
    db.execute("INSERT INTO orders VALUES (1, 1, 100)")
    db.execute("INSERT INTO orders VALUES (2, 1, 200)")
    db.execute("INSERT INTO orders VALUES (3, 2, 300)")
    
    result = db.execute(
        "SELECT users.id, users.name, orders.amount FROM users "
        "INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert result.row_count == 3
    amounts = sorted([r['orders.amount'] for r in result.rows])
    assert amounts == [100, 200, 300]


# ===== Test Category 4: Hash Join Correctness (including bug fixes) =====

def test_hash_join_inner_join(medium_tables_db):
    """Hash join INNER JOIN produces correct results."""
    result = medium_tables_db.execute(
        "SELECT users.id, orders.user_id FROM users "
        "INNER JOIN orders ON users.id = orders.user_id"
    )
    
    for row in result.rows:
        assert row['users.id'] == row['orders.user_id']
    
    assert result.row_count > 0


def test_hash_join_left_join(medium_tables_db):
    """Hash join LEFT JOIN includes all left rows."""
    medium_tables_db.execute("INSERT INTO users VALUES (9999, 'NoOrders')")
    
    result = medium_tables_db.execute(
        "SELECT users.id, users.name, orders.user_id FROM users "
        "LEFT JOIN orders ON users.id = orders.user_id"
    )
    
    no_order_rows = [r for r in result.rows if r['users.id'] == 9999]
    assert len(no_order_rows) >= 1
    assert no_order_rows[0]['orders.user_id'] is None


def test_hash_join_right_join(medium_tables_db):
    """Hash join RIGHT JOIN includes all right rows."""
    medium_tables_db.execute("INSERT INTO orders VALUES (9999, 9999, 500)")
    
    result = medium_tables_db.execute(
        "SELECT users.id, orders.user_id, orders.amount FROM users "
        "RIGHT JOIN orders ON users.id = orders.user_id"
    )
    
    orphan_rows = [r for r in result.rows if r['orders.user_id'] == 9999]
    assert len(orphan_rows) >= 1
    assert orphan_rows[0]['users.id'] is None


# ===== Test Category 5: Edge Cases =====

def test_join_with_null_keys(db):
    """Join columns with NULL values should not match."""
    db.execute("CREATE TABLE t1 (id int, val str)")
    db.execute("CREATE TABLE t2 (id int, ref int, val str)")
    db.execute("CREATE INDEX idx_t2_ref ON t2 (ref)")
    
    db.execute("INSERT INTO t1 VALUES (1, 'a')")
    db.execute("INSERT INTO t1 VALUES (NULL, 'null_row')")
    db.execute("INSERT INTO t2 VALUES (1, 1, 'x')")
    db.execute("INSERT INTO t2 VALUES (2, NULL, 'null_ref')")
    
    # INNER JOIN with index — NULLs should not match
    result = db.execute(
        "SELECT t1.id, t2.ref FROM t1 INNER JOIN t2 ON t1.id = t2.ref"
    )
    assert result.row_count == 1
    assert result.rows[0]['t1.id'] == 1


def test_nested_loop_join_does_not_match_null_keys(db):
    """Small-table nested loops must follow the same NULL semantics."""
    db.execute("CREATE TABLE t1 (id int, val str)")
    db.execute("CREATE TABLE t2 (ref int, val str)")
    db.execute("INSERT INTO t1 VALUES (NULL, 'left-null'), (1, 'left-one')")
    db.execute("INSERT INTO t2 VALUES (NULL, 'right-null'), (1, 'right-one')")

    result = db.execute(
        "SELECT t1.val, t2.val FROM t1 INNER JOIN t2 ON t1.id = t2.ref"
    )

    assert result == [('left-one', 'right-one')]


def test_join_wildcard_expands_both_qualified_schemas(db):
    db.execute("CREATE TABLE t1 (id int, name str)")
    db.execute("CREATE TABLE t2 (id int, ref int)")
    db.execute("INSERT INTO t1 VALUES (1, 'left')")
    db.execute("INSERT INTO t2 VALUES (10, 1)")

    result = db.execute("SELECT * FROM t1 JOIN t2 ON t1.id = t2.ref")

    assert result.columns == ['t1.id', 't1.name', 't2.id', 't2.ref']
    assert result == [(1, 'left', 10, 1)]


def test_left_join_with_empty_right_uses_schema_for_nulls(db):
    db.execute("CREATE TABLE t1 (id int, name str)")
    db.execute("CREATE TABLE t2 (id int, ref int)")
    db.execute("INSERT INTO t1 VALUES (1, 'left')")

    result = db.execute(
        "SELECT t1.id, t2.id, t2.ref FROM t1 LEFT JOIN t2 ON t1.id = t2.ref"
    )

    assert result == [(1, None, None)]


def test_right_join_with_empty_left_uses_schema_for_nulls(db):
    db.execute("CREATE TABLE t1 (id int, name str)")
    db.execute("CREATE TABLE t2 (id int, ref int)")
    db.execute("INSERT INTO t2 VALUES (10, 1)")

    result = db.execute(
        "SELECT t1.id, t1.name, t2.id FROM t1 RIGHT JOIN t2 ON t1.id = t2.ref"
    )

    assert result == [(None, None, 10)]


def test_join_rejects_ambiguous_unqualified_projection(db):
    db.execute("CREATE TABLE t1 (id int)")
    db.execute("CREATE TABLE t2 (id int, ref int)")

    with pytest.raises(InvalidSQLStatementError, match="Ambiguous column 'id'"):
        db.execute("SELECT id FROM t1 JOIN t2 ON t1.id = t2.ref")


def test_join_resolves_unique_unqualified_projection(db):
    db.execute("CREATE TABLE t1 (id int, name str)")
    db.execute("CREATE TABLE t2 (ref int, amount int)")
    db.execute("INSERT INTO t1 VALUES (1, 'left')")
    db.execute("INSERT INTO t2 VALUES (1, 50)")

    result = db.execute("SELECT name, amount FROM t1 JOIN t2 ON t1.id = t2.ref")

    assert result.columns == ['t1.name', 't2.amount']
    assert result == [('left', 50)]


def test_join_with_no_matches(db):
    """Join where no rows match should return empty for INNER, all rows for LEFT/RIGHT."""
    db.execute("CREATE TABLE t1 (id int, val str)")
    db.execute("CREATE TABLE t2 (id int, ref int, val str)")
    
    db.execute("INSERT INTO t1 VALUES (1, 'a')")
    db.execute("INSERT INTO t2 VALUES (1, 99, 'x')")
    
    result = db.execute(
        "SELECT t1.id, t2.ref FROM t1 INNER JOIN t2 ON t1.id = t2.ref"
    )
    assert result.row_count == 0


def test_left_join_with_no_matches(db):
    """LEFT JOIN with no matches should return left rows with NULL right columns."""
    db.execute("CREATE TABLE t1 (id int, val str)")
    db.execute("CREATE TABLE t2 (id int, ref int, val str)")
    
    db.execute("INSERT INTO t1 VALUES (1, 'a')")
    db.execute("INSERT INTO t2 VALUES (1, 99, 'x')")
    
    result = db.execute(
        "SELECT t1.id, t2.ref FROM t1 LEFT JOIN t2 ON t1.id = t2.ref"
    )
    assert result.row_count == 1
    assert result.rows[0]['t1.id'] == 1
    assert result.rows[0]['t2.ref'] is None


def test_join_with_duplicate_keys(db):
    """Join with duplicate keys should produce cross-product of matching groups."""
    db.execute("CREATE TABLE t1 (id int, val str)")
    db.execute("CREATE TABLE t2 (id int, ref int, val str)")
    
    db.execute("INSERT INTO t1 VALUES (1, 'a1')")
    db.execute("INSERT INTO t1 VALUES (1, 'a2')")
    db.execute("INSERT INTO t2 VALUES (1, 1, 'x1')")
    db.execute("INSERT INTO t2 VALUES (2, 1, 'x2')")
    
    result = db.execute(
        "SELECT t1.val, t2.val FROM t1 INNER JOIN t2 ON t1.id = t2.ref"
    )
    # 2 left rows * 2 right rows = 4 matched rows
    assert result.row_count == 4


def test_inner_join_returns_all_matches(db):
    """INNER JOIN should return ALL matching pairs, not just the first match."""
    db.execute("CREATE TABLE t1 (id int, name str)")
    db.execute("CREATE TABLE t2 (id int, ref int, label str)")
    
    db.execute("INSERT INTO t1 VALUES (1, 'Alice')")
    db.execute("INSERT INTO t2 VALUES (1, 1, 'order1')")
    db.execute("INSERT INTO t2 VALUES (2, 1, 'order2')")
    db.execute("INSERT INTO t2 VALUES (3, 1, 'order3')")
    
    result = db.execute(
        "SELECT t1.name, t2.label FROM t1 INNER JOIN t2 ON t1.id = t2.ref"
    )
    # Alice should match all 3 orders
    assert result.row_count == 3
    labels = sorted([r['t2.label'] for r in result.rows])
    assert labels == ['order1', 'order2', 'order3']


# ===== Test Category 6: Cross-Algorithm Consistency =====

def test_all_strategies_produce_same_inner_join_results(db):
    """All join strategies should produce identical INNER JOIN results."""
    db.execute("CREATE TABLE t1 (id int, val str)")
    db.execute("CREATE TABLE t2 (id int, ref int, val str)")
    
    # Create data
    for i in range(1, 6):
        db.execute(f"INSERT INTO t1 VALUES ({i}, 'left{i}')")
    for i in range(1, 8):
        db.execute(f"INSERT INTO t2 VALUES ({i}, {(i % 5) + 1}, 'right{i}')")
    
    # Nested loop (default for small tables, no index)
    result_nl = db.execute(
        "SELECT t1.id, t2.ref FROM t1 INNER JOIN t2 ON t1.id = t2.ref"
    )
    
    # Create index for index-nested-loop
    db.execute("CREATE INDEX idx_t2_ref ON t2 (ref)")
    result_inl = db.execute(
        "SELECT t1.id, t2.ref FROM t1 INNER JOIN t2 ON t1.id = t2.ref"
    )
    
    # Compare results (sort to ensure order-independence)
    nl_sorted = sorted(result_nl.fetchall())
    inl_sorted = sorted(result_inl.fetchall())
    assert nl_sorted == inl_sorted


def test_all_strategies_produce_same_left_join_results(db):
    """All join strategies should produce identical LEFT JOIN results."""
    db.execute("CREATE TABLE t1 (id int, val str)")
    db.execute("CREATE TABLE t2 (id int, ref int, val str)")
    
    for i in range(1, 6):
        db.execute(f"INSERT INTO t1 VALUES ({i}, 'left{i}')")
    # Only some t1 rows have matches in t2
    db.execute("INSERT INTO t2 VALUES (1, 1, 'r1')")
    db.execute("INSERT INTO t2 VALUES (2, 3, 'r3')")
    
    # Nested loop
    result_nl = db.execute(
        "SELECT t1.id, t2.ref FROM t1 LEFT JOIN t2 ON t1.id = t2.ref"
    )
    
    # With index
    db.execute("CREATE INDEX idx_t2_ref ON t2 (ref)")
    result_inl = db.execute(
        "SELECT t1.id, t2.ref FROM t1 LEFT JOIN t2 ON t1.id = t2.ref"
    )
    
    nl_sorted = sorted(result_nl.fetchall(), key=lambda r: (r[0] or 0, r[1] or 0))
    inl_sorted = sorted(result_inl.fetchall(), key=lambda r: (r[0] or 0, r[1] or 0))
    assert nl_sorted == inl_sorted


# ===== Test Category 7: EXPLAIN Output =====

def test_explain_index_nested_loop(indexed_db):
    """EXPLAIN shows index nested loop details."""
    result = indexed_db.execute(
        "EXPLAIN SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert 'join' in result
    assert result['join']['strategy'] == 'index_nested_loop'
    assert 'index_name' in result['join']
    assert 'index_side' in result['join']
    assert result['join']['index_side'] in ('left', 'right')


def test_explain_hash_join(medium_tables_db):
    """EXPLAIN shows hash join details with build side."""
    result = medium_tables_db.execute(
        "EXPLAIN SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert 'join' in result
    assert result['join']['strategy'] == 'hash_join'
    assert 'build_side' in result['join']
    assert result['join']['build_side'] in ('left', 'right')


def test_explain_sort_merge_join(large_tables_db):
    """EXPLAIN shows sort-merge join details."""
    result = large_tables_db.execute(
        "EXPLAIN SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert 'join' in result
    assert result['join']['strategy'] == 'sort_merge_join'


def test_explain_nested_loop(small_tables_db):
    """EXPLAIN shows nested loop for small tables without indexes."""
    result = small_tables_db.execute(
        "EXPLAIN SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert 'join' in result
    assert result['join']['strategy'] == 'nested_loop'


def test_explain_estimated_rows(indexed_db):
    """EXPLAIN shows estimated rows for join."""
    result = indexed_db.execute(
        "EXPLAIN SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert 'join' in result
    assert 'estimated_rows' in result['join']
    assert result['join']['estimated_rows'] > 0


def test_explain_join_columns(indexed_db):
    """EXPLAIN shows join columns."""
    result = indexed_db.execute(
        "EXPLAIN SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert result['join']['left_column'] == 'id'
    assert result['join']['right_column'] == 'user_id'


# ===== Test Category 8: Format Plan Output =====

def test_format_plan_index_nested_loop(indexed_db):
    """format_plan shows index nested loop details."""
    output = indexed_db.format_plan(
        "SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert 'JOIN' in output
    assert 'index_nested_loop' in output
    assert 'Index:' in output


def test_format_plan_hash_join(medium_tables_db):
    """format_plan shows hash join details."""
    output = medium_tables_db.format_plan(
        "SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert 'hash_join' in output
    assert 'Build Side:' in output


def test_format_plan_sort_merge(large_tables_db):
    """format_plan shows sort-merge join details."""
    output = large_tables_db.format_plan(
        "SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert 'sort_merge_join' in output
    assert 'Sort both sides' in output


def test_format_plan_estimated_rows(indexed_db):
    """format_plan shows estimated rows."""
    output = indexed_db.format_plan(
        "SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id"
    )
    
    assert 'Estimated Rows:' in output


# ===== Test Category 9: Join Plan Object =====

def test_join_plan_strategies_constant():
    """JoinPlan.STRATEGIES should list all valid strategies."""
    assert 'nested_loop' in JoinPlan.STRATEGIES
    assert 'hash_join' in JoinPlan.STRATEGIES
    assert 'sort_merge_join' in JoinPlan.STRATEGIES
    assert 'index_nested_loop' in JoinPlan.STRATEGIES


def test_join_plan_repr():
    """JoinPlan repr should be informative."""
    plan = JoinPlan(
        join_type='inner', join_table='orders',
        strategy='hash_join', join_column_left='id',
        join_column_right='user_id', build_side='right'
    )
    repr_str = repr(plan)
    assert 'hash_join' in repr_str
    assert 'orders' in repr_str


def test_join_plan_new_fields():
    """JoinPlan should support new index_side, index_name, estimated_rows fields."""
    plan = JoinPlan(
        join_type='inner', join_table='orders',
        strategy='index_nested_loop', join_column_left='id',
        join_column_right='user_id', index_side='right',
        index_name='idx_orders_uid', estimated_rows=100
    )
    assert plan.index_side == 'right'
    assert plan.index_name == 'idx_orders_uid'
    assert plan.estimated_rows == 100


# ===== Test Category 10: Integration with WHERE, ORDER BY, LIMIT =====

def test_join_with_where_clause(indexed_db):
    """Join with WHERE clause filtering works correctly."""
    result = indexed_db.execute(
        "SELECT users.id, users.name, orders.amount FROM users "
        "INNER JOIN orders ON users.id = orders.user_id "
        "WHERE orders.amount > 500"
    )
    
    for row in result.rows:
        assert row['orders.amount'] > 500


def test_join_with_order_by(indexed_db):
    """Join with ORDER BY works correctly."""
    result = indexed_db.execute(
        "SELECT users.id, orders.amount FROM users "
        "INNER JOIN orders ON users.id = orders.user_id "
        "ORDER BY orders.amount DESC"
    )
    
    amounts = [r['orders.amount'] for r in result.rows]
    assert amounts == sorted(amounts, reverse=True)


def test_join_with_limit_offset(indexed_db):
    """Join with LIMIT and OFFSET works correctly."""
    full_result = indexed_db.execute(
        "SELECT users.id, orders.amount FROM users "
        "INNER JOIN orders ON users.id = orders.user_id "
        "ORDER BY orders.amount ASC"
    )
    
    limited_result = indexed_db.execute(
        "SELECT users.id, orders.amount FROM users "
        "INNER JOIN orders ON users.id = orders.user_id "
        "ORDER BY orders.amount ASC LIMIT 3 OFFSET 2"
    )
    
    assert limited_result.row_count == 3
    # Should match rows 2-4 from full result (0-indexed offset 2)
    full_rows = full_result.fetchall()
    limited_rows = limited_result.fetchall()
    assert limited_rows == full_rows[2:5]
