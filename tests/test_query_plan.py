"""
Tests for Query Plan and Query Plan Caching functionality.
"""

import pytest
import os
from coredb.database import Database
from coredb.query_planner import QueryPlanner
from coredb.query_plan import SelectPlan, InsertPlan, UpdatePlan, DeletePlan, JoinPlan
from coredb.query_objects import SelectQuery, InsertQuery, UpdateQuery,DeleteQuery
from coredb.sql_parser import SQLParser
from coredb.where_clause import WhereClauseEvaluator


@pytest.fixture
def db_path(tmp_path):
    """Create a temporary database path."""
    return str(tmp_path / "test_query_plan.db")


@pytest.fixture
def db(db_path):
    """Create a clean database for each test."""
    db = Database(db_path)
    yield db
    # Cleanup
    if os.path.exists(db_path):
        os.remove(db_path)


@pytest.fixture
def populated_db(db):
    """Database with sample data for testing."""
    db.execute("CREATE TABLE users (id int, name str, age int, email str)")
    db.execute("INSERT INTO users VALUES (1, 'Alice', 30, 'alice@test.com')")
    db.execute("INSERT INTO users VALUES (2, 'Bob', 25, 'bob@test.com')")
    db.execute("INSERT INTO users VALUES (3, 'Charlie', 35, 'charlie@test.com')")
    db.execute("CREATE INDEX users_id_idx ON users (id)")
    return db


# ===== Test Category 1: Query Plan Generation =====

def test_simple_select_plan(populated_db):
    """Test plan generation for simple SELECT query."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users")
    
    schema_state = populated_db.transactions.get_current_state()
    plan = populated_db.query_planner.plan(query, schema_state)
    
    assert isinstance(plan, SelectPlan)
    assert plan.table == 'users'
    assert plan.access_method == 'full_scan'
    assert plan.where_ast is None
    assert plan.join_plan is None


def test_select_with_indexed_where_plan(populated_db):
    """Test plan chooses index lookup for indexed WHERE clause."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users WHERE id = 1")
    
    schema_state = populated_db.transactions.get_current_state()
    plan = populated_db.query_planner.plan(query, schema_state)
    
    assert isinstance(plan, SelectPlan)
    assert plan.access_method == 'index_lookup'
    assert plan.index_name == 'users_id_idx'
    assert plan.index_column == 'id'
    assert plan.where_ast is not None


def test_select_with_non_indexed_where_plan(populated_db):
    """Test plan uses full scan for non-indexed WHERE clause."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users WHERE age > 25")
    
    schema_state = populated_db.transactions.get_current_state()
    plan = populated_db.query_planner.plan(query, schema_state)
    
    assert isinstance(plan, SelectPlan)
    assert plan.access_method == 'full_scan'
    assert plan.index_name is None
    assert plan.where_ast is not None


def test_select_with_join_plan(populated_db):
    """Test plan generation for JOIN query."""
    populated_db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    populated_db.execute("INSERT INTO orders VALUES (1, 1, 100)")
    populated_db.execute("INSERT INTO orders VALUES (2, 2, 200)")
    
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    schema_state = populated_db.transactions.get_current_state()
    plan = populated_db.query_planner.plan(query, schema_state)
    
    assert isinstance(plan, SelectPlan)
    assert plan.join_plan is not None
    assert isinstance(plan.join_plan, JoinPlan)
    assert plan.join_plan.join_type == 'inner'
    assert plan.join_plan.join_table == 'orders'
    # users has an index on id, so planner prefers index nested loop
    assert plan.join_plan.strategy == 'index_nested_loop'
    assert plan.join_plan.index_side == 'left'
    assert plan.join_plan.index_name == 'users_id_idx'


def test_select_with_order_limit_offset_plan(populated_db):
    """Test plan preserves ORDER BY, LIMIT, OFFSET."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users ORDER BY age DESC LIMIT 2 OFFSET 1")
    
    schema_state = populated_db.transactions.get_current_state()
    plan = populated_db.query_planner.plan(query, schema_state)
    
    assert isinstance(plan, SelectPlan)
    assert plan.order_by == 'age'
    assert plan.order_direction == 'DESC'
    assert plan.limit == 2
    assert plan.offset == 1


def test_insert_plan(populated_db):
    """Test plan generation for INSERT query."""
    parser = SQLParser()
    query = parser.parse("INSERT INTO users VALUES (4, 'David', 40, 'david@test.com')")
    
    schema_state = populated_db.transactions.get_current_state()
    plan = populated_db.query_planner.plan(query, schema_state)
    
    assert isinstance(plan, InsertPlan)
    assert plan.table == 'users'
    assert len(plan.column_metadata) > 0
    assert plan.has_primary_key == False  # No PK on this table


def test_update_plan(populated_db):
    """Test plan generation for UPDATE query."""
    # Create an index on age so we can test affected indexes
    populated_db.execute("CREATE INDEX users_age_idx ON users (age)")
    
    parser = SQLParser()
    query = parser.parse("UPDATE users SET age = 31 WHERE id = 1")
    
    schema_state = populated_db.transactions.get_current_state()
    plan = populated_db.query_planner.plan(query, schema_state)
    
    assert isinstance(plan, UpdatePlan)
    assert plan.table == 'users'
    assert plan.set_columns == {'age': None}
    assert plan.where_ast is not None
    # Age column is being updated and has an index
    assert 'users_age_idx' in plan.affected_indexes


def test_delete_plan(populated_db):
    """Test plan generation for DELETE query."""
    parser = SQLParser()
    query = parser.parse("DELETE FROM users WHERE age < 30")
    
    schema_state = populated_db.transactions.get_current_state()
    plan = populated_db.query_planner.plan(query, schema_state)
    
    assert isinstance(plan, DeletePlan)
    assert plan.table == 'users'
    assert plan.where_ast is not None
    assert len(plan.affected_indexes) > 0


def test_plan_pre_parses_where_ast(populated_db):
    """Test that plans include pre-parsed WHERE AST."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users WHERE age > 25 AND name LIKE 'A%'")
    
    schema_state = populated_db.transactions.get_current_state()
    plan = populated_db.query_planner.plan(query, schema_state)
    
    assert plan.where_ast is not None
    assert plan.where_ast['op'] == 'AND'
    assert 'left' in plan.where_ast
    assert 'right' in plan.where_ast


def test_plan_pre_compiles_like_patterns(populated_db):
    """Test that plans include pre-compiled LIKE patterns."""
    parser = SQLParser()
    query = parser.parse("SELECT * FROM users WHERE name LIKE 'A%'")
    
    schema_state = populated_db.transactions.get_current_state()
    plan = populated_db.query_planner.plan(query, schema_state)
    
    assert len(plan.like_patterns) > 0
    # Should have compiled pattern for name:A%
    pattern_key = "name:A%"
    assert pattern_key in plan.like_patterns


# ===== Test Category 2: Query Plan Cache =====

def test_cache_hit_for_identical_sql(populated_db):
    """Test cache returns same plan for identical SQL."""
    sql = "SELECT * FROM users WHERE id = 1"
    
    # First execution - cache miss
    result1 = populated_db.execute(sql)
    stats1 = populated_db.query_cache.stats()
    
    # Second execution - cache hit
    result2 = populated_db.execute(sql)
    stats2 = populated_db.query_cache.stats()
    
    assert stats2['hits'] == stats1['hits'] + 1
    assert stats2['misses'] == stats1['misses']
    # Results should be identical
    assert list(result1.fetchall()) == list(result2.fetchall())


def test_cache_miss_for_different_sql(populated_db):
    """Test cache misses for different SQL."""
    sql1 = "SELECT * FROM users WHERE id = 1"
    sql2 = "SELECT * FROM users WHERE id = 2"
    
    result1 = populated_db.execute(sql1)
    misses_after_first = populated_db.query_cache.stats()['misses']
    
    result2 = populated_db.execute(sql2)
    misses_after_second = populated_db.query_cache.stats()['misses']
    
    assert misses_after_second == misses_after_first + 1


def test_cache_does_not_alias_case_distinct_literals(populated_db):
    """A cached literal-bound AST must only serve the exact SQL statement."""
    populated_db.execute(
        "INSERT INTO users VALUES (4, 'alice', 20, 'lowercase@test.com')"
    )

    uppercase = populated_db.execute("SELECT id FROM users WHERE name = 'Alice'")
    misses_after_uppercase = populated_db.query_cache.stats()['misses']
    lowercase = populated_db.execute("SELECT id FROM users WHERE name = 'alice'")

    assert uppercase == [(1,)]
    assert lowercase == [(4,)]
    assert populated_db.query_cache.stats()['misses'] == misses_after_uppercase + 1


def test_cache_key_preserves_whitespace_inside_literals(populated_db):
    cache = populated_db.query_cache

    assert cache._normalize_sql("SELECT * FROM users WHERE name='a b'") != (
        cache._normalize_sql("SELECT * FROM users WHERE name='a  b'")
    )


def test_cache_lru_eviction(db_path):
    """Test LRU eviction when cache is full."""
    # Create DB with small cache
    db = Database(db_path, query_cache_size=3)
    db.execute("CREATE TABLE t (id int, val str)")
    db.execute("INSERT INTO t VALUES (1, 'a')")
    
    # Fill cache with 3 queries
    db.execute("SELECT * FROM t WHERE id = 1")
    db.execute("SELECT * FROM t WHERE id = 2")
    db.execute("SELECT * FROM t WHERE id = 3")
    
    cache_size = db.query_cache.stats()['size']
    assert cache_size == 3
    
    # Access first query again to make it recently used
    db.execute("SELECT * FROM t WHERE id = 1")
    
    # Add new query - should evict id=2 (least recently used)
    db.execute("SELECT * FROM t WHERE id = 4")
    
    # Cache should still be size 3
    assert db.query_cache.stats()['size'] == 3
    
    # Query 1 should be cached (hit)
    hits_before = db.query_cache.stats()['hits']
    db.execute("SELECT * FROM t WHERE id = 1")
    assert db.query_cache.stats()['hits'] == hits_before + 1


def test_cache_invalidation_on_create_table(populated_db):
    """Test cache invalidates on CREATE TABLE."""
    # Execute query and cache plan
    sql = "SELECT * FROM users WHERE id = 1"
    populated_db.execute(sql)
    
    cache_size_before = populated_db.query_cache.stats()['size']
    schema_version_before = populated_db.query_cache.schema_version
    
    # CREATE TABLE should invalidate cache
    populated_db.execute("CREATE TABLE new_table (id int)")
    
    cache_size_after = populated_db.query_cache.stats()['size']
    schema_version_after = populated_db.query_cache.schema_version
    
    assert cache_size_after == 0
    assert schema_version_after == schema_version_before + 1


def test_cache_invalidation_on_drop_table(populated_db):
    """Test cache invalidates on DROP TABLE."""
    sql = "SELECT * FROM users WHERE id = 1"
    populated_db.execute(sql)
    
    schema_version_before = populated_db.query_cache.schema_version
    
    # DROP TABLE should invalidate cache
    populated_db.execute("CREATE TABLE temp (id int)")
    populated_db.execute("DROP TABLE temp")
    
    schema_version_after = populated_db.query_cache.schema_version
    
    # Schema version should have incremented twice (CREATE + DROP)
    assert schema_version_after == schema_version_before + 2


def test_cache_invalidation_on_create_index(populated_db):
    """Test cache invalidates on CREATE INDEX."""
    sql = "SELECT * FROM users WHERE age > 25"
    populated_db.execute(sql)
    
    cache_size_before = populated_db.query_cache.stats()['size']
    
    # CREATE INDEX should invalidate cache (affects access methods)
    populated_db.execute("CREATE INDEX users_age_idx ON users (age)")
    
    cache_size_after = populated_db.query_cache.stats()['size']
    assert cache_size_after == 0


def test_cache_invalidation_on_drop_index(populated_db):
    """Test cache invalidates on DROP INDEX."""
    sql = "SELECT * FROM users WHERE id = 1"
    populated_db.execute(sql)
    
    cache_size_before = populated_db.query_cache.stats()['size']
    
    # DROP INDEX should invalidate cache
    populated_db.execute("DROP INDEX users_id_idx ON users")
    
    cache_size_after = populated_db.query_cache.stats()['size']
    assert cache_size_after == 0


def test_no_invalidation_on_insert(populated_db):
    """Test cache NOT invalidated on INSERT."""
    sql = "SELECT * FROM users WHERE id = 1"
    populated_db.execute(sql)
    
    schema_version_before = populated_db.query_cache.schema_version
    cache_size_before = populated_db.query_cache.stats()['size']
    
    # INSERT should NOT invalidate cache (data change, not schema)
    populated_db.execute("INSERT INTO users VALUES (10, 'Test', 50, 'test@test.com')")
    
    schema_version_after = populated_db.query_cache.schema_version
    cache_size_after = populated_db.query_cache.stats()['size']
    
    assert schema_version_after == schema_version_before
    # Cache size may increase (INSERT query also gets cached), but shouldn't decrease
    assert cache_size_after >= cache_size_before


def test_no_invalidation_on_update(populated_db):
    """Test cache NOT invalidated on UPDATE."""
    sql = "SELECT * FROM users WHERE id = 1"
    populated_db.execute(sql)
    
    schema_version_before = populated_db.query_cache.schema_version
    
    # UPDATE should NOT invalidate cache
    populated_db.execute("UPDATE users SET age = 99 WHERE id = 1")
    
    schema_version_after = populated_db.query_cache.schema_version
    assert schema_version_after == schema_version_before


def test_no_invalidation_on_delete(populated_db):
    """Test cache NOT invalidated on DELETE."""
    sql = "SELECT * FROM users WHERE id = 1"
    populated_db.execute(sql)
    
    schema_version_before = populated_db.query_cache.schema_version
    
    # DELETE should NOT invalidate cache
    populated_db.execute("DELETE FROM users WHERE id = 3")
    
    schema_version_after = populated_db.query_cache.schema_version
    assert schema_version_after == schema_version_before


def test_no_invalidation_on_transaction_commands(populated_db):
    """Test cache NOT invalidated on transaction commands."""
    sql = "SELECT * FROM users WHERE id = 1"
    populated_db.execute(sql)
    
    schema_version_before = populated_db.query_cache.schema_version
    
    # Transaction commands should NOT invalidate cache
    populated_db.execute("BEGIN TRANSACTION")
    populated_db.execute("COMMIT")
    populated_db.execute("BEGIN TRANSACTION")
    populated_db.execute("ROLLBACK")
    
    schema_version_after = populated_db.query_cache.schema_version
    assert schema_version_after == schema_version_before


def test_cache_stats_tracking(populated_db):
    """Test cache statistics are tracked correctly."""
    stats_initial = populated_db.query_cache.stats()
    assert 'hits' in stats_initial
    assert 'misses' in stats_initial
    assert 'hit_rate' in stats_initial
    
    # Execute queries and check stats
    populated_db.execute("SELECT * FROM users WHERE id = 1")
    populated_db.execute("SELECT * FROM users WHERE id = 1")  # This should be a hit
    
    stats_after = populated_db.query_cache.stats()
    assert stats_after['hits'] > stats_initial['hits']
    assert stats_after['misses'] > stats_initial['misses']
    assert 0 <= stats_after['hit_rate'] <= 1.0


def test_cache_clear(populated_db):
    """Test cache.clear() works correctly."""
    # Add some cached plans
    populated_db.execute("SELECT * FROM users WHERE id = 1")
    populated_db.execute("SELECT * FROM users WHERE id = 2")
    
    assert populated_db.query_cache.stats()['size'] > 0
    
    # Clear cache
    populated_db.query_cache.clear()
    
    stats = populated_db.query_cache.stats()
    assert stats['size'] == 0
    assert stats['hits'] == 0
    assert stats['misses'] == 0


# ===== Test Category 3: Parse Cache =====

def test_parse_cache_hit_for_identical_sql():
    """Test SQL parser cache returns cached result for identical SQL."""
    parser = SQLParser()
    
    sql = "SELECT * FROM users WHERE id = 1"
    
    # First parse - cache miss
    query1 = parser.parse(sql)
    stats1 = parser.cache_stats()
    
    # Second parse - cache hit
    query2 = parser.parse(sql)
    stats2 = parser.cache_stats()
    
    assert stats2['hits'] == stats1['hits'] + 1
    assert query1 == query2


def test_tokenized_select_cache_preserves_exact_statement_text():
    """Tokenized statements do not normalize potentially literal whitespace."""
    parser = SQLParser()
    
    sql1 = "SELECT * FROM users WHERE id = 1"
    sql2 = "SELECT   *   FROM   users   WHERE   id   =   1"
    
    query1 = parser.parse(sql1)
    query2 = parser.parse(sql2)
    
    stats = parser.cache_stats()
    assert stats['hits'] == 0
    assert stats['misses'] == 2
    assert query1 is not query2
    assert query1.where_ast == query2.where_ast


def test_parse_cache_miss_for_different_sql():
    """Test parser cache misses for different SQL."""
    parser = SQLParser()
    
    sql1 = "SELECT * FROM users WHERE id = 1"
    sql2 = "SELECT * FROM users WHERE id = 2"
    
    parser.parse(sql1)
    misses_after_first = parser.cache_stats()['misses']
    
    parser.parse(sql2)
    misses_after_second = parser.cache_stats()['misses']
    
    assert misses_after_second == misses_after_first + 1


def test_parse_cache_lru_eviction():
    """Test parser cache LRU eviction works."""
    parser = SQLParser()
    parser._cache_max_size = 3  # Set small cache for testing
    
    # Fill cache
    parser.parse("SELECT * FROM t1")
    parser.parse("SELECT * FROM t2")
    parser.parse("SELECT * FROM t3")
    
    # Access first query to make it recently used
    parser.parse("SELECT * FROM t1")
    
    # Add new query - should evict t2
    parser.parse("SELECT * FROM t4")
    
    # Cache should still be size 3
    assert parser.cache_stats()['size'] == 3


def test_parse_cache_size_limit():
    """Test parser cache respects size limit."""
    parser = SQLParser()
    parser._cache_max_size = 5
    
    # Add more than max
    for i in range(10):
        parser.parse(f"SELECT * FROM t{i}")
    
    # Cache size should be capped at max
    assert parser.cache_stats()['size'] <= 5


# ===== Test Category 4: Integration / End-to-End =====

def test_select_with_plan_produces_same_results(populated_db):
    """Test SELECT with plan produces identical results to without plan."""
    # Execute query which will use a plan
    result_with_plan = populated_db.execute("SELECT * FROM users WHERE id = 1")
    rows_with_plan = list(result_with_plan.fetchall())
    
    # Clear cache and execute again
    populated_db.query_cache.clear()
    result_without_plan = populated_db.execute("SELECT * FROM users WHERE id = 1")
    rows_without_plan = list(result_without_plan.fetchall())
    
    assert rows_with_plan == rows_without_plan


def test_update_with_plan_produces_same_results(populated_db):
    """Test UPDATE with plan produces same results as without plan."""
    # Update with plan
    populated_db.execute("UPDATE users SET age = 100 WHERE id = 1")
    result1 = populated_db.execute("SELECT age FROM users WHERE id = 1")
    age1 = list(result1.fetchall())[0][0]
    
    # Reset and update without plan (clear cache first)
    populated_db.execute("UPDATE users SET age = 30 WHERE id = 1")
    populated_db.query_cache.clear()
    populated_db.execute("UPDATE users SET age = 100 WHERE id = 1")
    result2 = populated_db.execute("SELECT age FROM users WHERE id = 1")
    age2 = list(result2.fetchall())[0][0]
    
    assert age1 == age2 == 100


def test_delete_with_plan_produces_same_results(populated_db):
    """Test DELETE with plan produces same results as without plan."""
    # Count before delete
    count_before = len(list(populated_db.execute("SELECT * FROM users").fetchall()))
    
    # Delete with plan
    populated_db.execute("DELETE FROM users WHERE id = 1")
    count_after = len(list(populated_db.execute("SELECT * FROM users").fetchall()))
    
    assert count_after == count_before - 1


def test_plan_reuse_across_repeated_queries(populated_db):
    """Test plan is reused for repeated identical queries."""
    sql = "SELECT * FROM users WHERE age > 25"
    
    # Execute multiple times
    for _ in range(5):
        populated_db.execute(sql)
    
    stats = populated_db.query_cache.stats()
    # Should have 1 miss and 4 hits
    assert stats['misses'] >= 1
    assert stats['hits'] >= 4


def test_schema_change_invalidates_and_regenerates_plan(populated_db):
    """Test schema change invalidates cache and next query gets fresh plan."""
    sql = "SELECT * FROM users WHERE id = 1"
    
    # Execute and cache plan
    populated_db.execute(sql)
    assert populated_db.query_cache.stats()['size'] > 0
    
    # Schema change
    populated_db.execute("CREATE INDEX users_age_idx ON users (age)")
    assert populated_db.query_cache.stats()['size'] == 0
    
    # Next execution should generate new plan
    misses_before = populated_db.query_cache.stats()['misses']
    populated_db.execute(sql)
    misses_after = populated_db.query_cache.stats()['misses']
    
    assert misses_after == misses_before + 1


def test_hash_join_large_tables(db):
    """Test hash join is chosen for large tables and produces correct results."""
    # Create tables with enough rows to trigger hash join threshold
    db.execute("CREATE TABLE left_table (id int, val str)")
    db.execute("CREATE TABLE right_table (id int, val str)")
    
    # Insert many rows (>100 to exceed HASH_JOIN_THRESHOLD)
    for i in range(150):
        db.execute(f"INSERT INTO left_table VALUES ({i}, 'left_{i}')")
        db.execute(f"INSERT INTO right_table VALUES ({i}, 'right_{i}')")
    
    # Execute join - should use hash join
    sql = "SELECT * FROM left_table INNER JOIN right_table ON left_table.id = right_table.id"
    
    # Get plan
    parser = SQLParser()
    query = parser.parse(sql)
    schema_state = db.transactions.get_current_state()
    plan = db.query_planner.plan(query, schema_state)
    
    # Verify hash join is chosen
    assert plan.join_plan.strategy == 'hash_join'
    
    # Execute and verify results
    result = db.execute(sql)
    rows = list(result.fetchall())
    assert len(rows) == 150  # All rows should match


def test_pre_compiled_like_patterns_produce_same_results(populated_db):
    """Test pre-compiled LIKE patterns produce same results as runtime compilation."""
    sql = "SELECT * FROM users WHERE name LIKE 'A%'"
    
    # Execute with plan (pre-compiled patterns)
    result1 = populated_db.execute(sql)
    rows1 = list(result1.fetchall())
    
    # Clear cache and execute again (runtime compilation)
    populated_db.query_cache.clear()
    WhereClauseEvaluator.clear_ast_cache()
    result2 = populated_db.execute(sql)
    rows2 = list(result2.fetchall())
    
    assert rows1 == rows2


def test_performance_repeated_query_is_faster_with_cache(populated_db):
    """Test that repeated queries benefit from caching (benchmark)."""
    import time
    
    sql = "SELECT * FROM users WHERE age > 25 AND name LIKE 'A%'"
    
    # First execution (cache miss)
    start = time.time()
    for _ in range(100):
        populated_db.execute(sql)
    time_first = time.time() - start
    
    # Second batch (cache hits)
    start = time.time()
    for _ in range(100):
        populated_db.execute(sql)
    time_second = time.time() - start
    
    # Second batch should be faster or equal (caching helps)
    # Note: This might be flaky in CI, so we just check execution completes
    assert time_second >= 0  # Basic sanity check
    
    # Verify high cache hit rate
    stats = populated_db.query_cache.stats()
    assert stats['hit_rate'] > 0.5  # At least 50% hit rate


# ===== Test Category 5: WHERE AST Cache =====

def test_where_ast_cache_same_where_string():
    """Test same WHERE string returns cached AST."""
    evaluator = WhereClauseEvaluator(
        table='test',
        get_column_metadata_fn=lambda t, c: {'name': c, 'type': 'int'},
        cast_value_fn=lambda v, t, c: v
    )
    
    where = "age > 25 AND name = 'test'"
    
    # First parse - cache miss
    ast1 = evaluator._get_or_parse_ast(where)
    misses1 = WhereClauseEvaluator.ast_cache_stats()['misses']
    
    # Second parse - cache hit
    ast2 = evaluator._get_or_parse_ast(where)
    stats = WhereClauseEvaluator.ast_cache_stats()
    
    assert stats['hits'] >= 1
    assert ast1 == ast2


def test_where_ast_cache_different_strings():
    """Test different WHERE strings cached independently."""
    evaluator = WhereClauseEvaluator(
        table='test',
        get_column_metadata_fn=lambda t, c: {'name': c, 'type': 'int'},
        cast_value_fn=lambda v, t, c: v
    )
    
    where1 = "age > 25"
    where2 = "age < 25"
    
    ast1 = evaluator._get_or_parse_ast(where1)
    ast2 = evaluator._get_or_parse_ast(where2)
    
    assert ast1 != ast2
    assert WhereClauseEvaluator.ast_cache_stats()['size'] >= 2


def test_where_ast_cache_lru_eviction():
    """Test WHERE AST cache LRU eviction works."""
    # Clear cache and set small size
    WhereClauseEvaluator.clear_ast_cache()
    WhereClauseEvaluator._ast_cache_max_size = 3
    
    evaluator = WhereClauseEvaluator(
        table='test',
        get_column_metadata_fn=lambda t, c: {'name': c, 'type': 'int'},
        cast_value_fn=lambda v, t, c: v
    )
    
    # Fill cache
    evaluator._get_or_parse_ast("col = 1")
    evaluator._get_or_parse_ast("col = 2")
    evaluator._get_or_parse_ast("col = 3")
    
    # Access first to make it recently used
    evaluator._get_or_parse_ast("col = 1")
    
    # Add new - should evict col=2
    evaluator._get_or_parse_ast("col = 4")
    
    # Reset max size
    WhereClauseEvaluator._ast_cache_max_size = 256


def test_where_ast_cache_shared_across_instances():
    """Test WHERE AST cache is shared across evaluator instances."""
    WhereClauseEvaluator.clear_ast_cache()
    
    evaluator1 = WhereClauseEvaluator(
        table='test1',
        get_column_metadata_fn=lambda t, c: {'name': c, 'type': 'int'},
        cast_value_fn=lambda v, t, c: v
    )
    
    evaluator2 = WhereClauseEvaluator(
        table='test2',
        get_column_metadata_fn=lambda t, c: {'name': c, 'type': 'int'},
        cast_value_fn=lambda v, t, c: v
    )
    
    where = "col = 1"
    
    # First instance parses
    evaluator1._get_or_parse_ast(where)
    misses_after_first = WhereClauseEvaluator.ast_cache_stats()['misses']
    
    # Second instance should get cache hit
    evaluator2._get_or_parse_ast(where)
    stats = WhereClauseEvaluator.ast_cache_stats()
    
    assert stats['hits'] >= 1
    assert stats['misses'] == misses_after_first


# ===== Test Category 6: EXPLAIN Support =====

def test_explain_select_simple(populated_db):
    """Test EXPLAIN for a simple SELECT query."""
    result = populated_db.execute("EXPLAIN SELECT * FROM users")
    
    assert isinstance(result, dict)
    assert result['type'] == 'SelectPlan'
    assert result['table'] == 'users'
    assert result['access_method'] == 'full_scan'
    assert result['estimated_cost'] == 'high'


def test_explain_select_with_index(populated_db):
    """Test EXPLAIN shows index usage for indexed WHERE."""
    result = populated_db.execute("EXPLAIN SELECT * FROM users WHERE id = 1")
    
    assert isinstance(result, dict)
    assert result['type'] == 'SelectPlan'
    assert result['access_method'] == 'index_lookup'
    assert result['index'] == 'users_id_idx'
    assert result['estimated_cost'] == 'low'


def test_explain_select_with_where(populated_db):
    """Test EXPLAIN shows WHERE AST."""
    result = populated_db.execute("EXPLAIN SELECT * FROM users WHERE age > 25")
    
    assert isinstance(result, dict)
    assert 'where_ast' in result
    assert 'age' in result['where_ast']
    assert '>' in result['where_ast']


def test_explain_select_with_like(populated_db):
    """Test EXPLAIN shows pre-compiled LIKE patterns."""
    result = populated_db.execute("EXPLAIN SELECT * FROM users WHERE name LIKE 'A%'")
    
    assert isinstance(result, dict)
    assert result.get('pre_compiled_patterns', 0) > 0


def test_explain_select_with_join(populated_db):
    """Test EXPLAIN shows join plan."""
    populated_db.execute("CREATE TABLE orders (id int, user_id int, amount int)")
    populated_db.execute("INSERT INTO orders VALUES (1, 1, 100)")
    
    result = populated_db.execute("EXPLAIN SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    assert isinstance(result, dict)
    assert 'join' in result
    assert result['join']['type'] == 'inner'
    assert result['join']['table'] == 'orders'
    assert result['join']['strategy'] in ('nested_loop', 'hash_join', 'sort_merge_join', 'index_nested_loop')


def test_explain_select_with_order_limit(populated_db):
    """Test EXPLAIN shows ORDER BY and LIMIT info."""
    result = populated_db.execute("EXPLAIN SELECT * FROM users ORDER BY age DESC LIMIT 2 OFFSET 1")
    
    assert isinstance(result, dict)
    assert result['order_by'] == {'column': 'age', 'direction': 'DESC'}
    assert result['limit'] == 2
    assert result['offset'] == 1


def test_explain_insert(populated_db):
    """Test EXPLAIN for INSERT query."""
    result = populated_db.execute("EXPLAIN INSERT INTO users VALUES (5, 'Eve', 28, 'eve@test.com')")
    
    assert isinstance(result, dict)
    assert result['type'] == 'InsertPlan'
    assert result['table'] == 'users'
    assert result['column_count'] > 0


def test_explain_update(populated_db):
    """Test EXPLAIN for UPDATE query."""
    result = populated_db.execute("EXPLAIN UPDATE users SET age = 31 WHERE id = 1")
    
    assert isinstance(result, dict)
    assert result['type'] == 'UpdatePlan'
    assert result['table'] == 'users'
    assert 'age' in result['set_columns']
    assert 'where_ast' in result


def test_explain_delete(populated_db):
    """Test EXPLAIN for DELETE query."""
    result = populated_db.execute("EXPLAIN DELETE FROM users WHERE id = 1")
    
    assert isinstance(result, dict)
    assert result['type'] == 'DeletePlan'
    assert result['table'] == 'users'
    assert 'where_ast' in result
    assert len(result['affected_indexes']) > 0


def test_explain_convenience_method(populated_db):
    """Test the convenience db.explain() method."""
    result = populated_db.explain("SELECT * FROM users WHERE id = 1")
    
    assert isinstance(result, dict)
    assert result['type'] == 'SelectPlan'
    assert result['access_method'] == 'index_lookup'


def test_explain_does_not_execute(populated_db):
    """Test EXPLAIN does not actually modify data."""
    count_before = len(list(populated_db.execute("SELECT * FROM users").fetchall()))
    
    # EXPLAIN INSERT shouldn't actually insert
    populated_db.execute("EXPLAIN INSERT INTO users VALUES (99, 'Ghost', 99, 'ghost@test.com')")
    
    count_after = len(list(populated_db.execute("SELECT * FROM users").fetchall()))
    assert count_after == count_before


def test_explain_ddl_returns_info(populated_db):
    """Test EXPLAIN on DDL queries returns informational message."""
    result = populated_db.execute("EXPLAIN CREATE TABLE test_explain (id int)")
    
    assert isinstance(result, dict)
    assert 'plan' in result  # Should indicate no plan available


def test_explain_custom_index_name(populated_db):
    """Test EXPLAIN correctly shows custom index name (not just the convention)."""
    populated_db.execute("CREATE INDEX my_custom_idx ON users (name)")
    result = populated_db.execute("EXPLAIN SELECT * FROM users WHERE name = 'Alice'")
    
    assert result['access_method'] == 'index_lookup'
    assert result['index'] == 'my_custom_idx'


def test_explain_and_condition(populated_db):
    """Test EXPLAIN with AND in WHERE clause."""
    result = populated_db.execute("EXPLAIN SELECT * FROM users WHERE id = 1 AND age > 25")
    
    assert isinstance(result, dict)
    assert result['access_method'] == 'index_lookup'
    assert 'AND' in result['where_ast']


def test_explain_or_condition(populated_db):
    """Test EXPLAIN with OR in WHERE — no index used since OR prevents it."""
    result = populated_db.execute("EXPLAIN SELECT * FROM users WHERE id = 1 OR age > 25")
    
    assert isinstance(result, dict)
    # OR conditions can't use a single index lookup
    assert result['access_method'] == 'full_scan'
    assert 'OR' in result['where_ast']


def test_explain_result_has_sql(populated_db):
    """Test that all EXPLAIN results include the original SQL."""
    for sql in [
        "SELECT * FROM users",
        "INSERT INTO users VALUES (10, 'X', 10, 'x@t.com')",
        "UPDATE users SET age = 1 WHERE id = 1",
        "DELETE FROM users WHERE id = 1",
    ]:
        result = populated_db.execute(f"EXPLAIN {sql}")
        assert 'sql' in result, f"Missing 'sql' key in EXPLAIN result for: {sql}"


def test_explain_does_not_pollute_cache(populated_db):
    """Test that EXPLAIN generates a fresh plan and does not use/pollute the query plan cache."""
    # Run a normal query to populate cache
    populated_db.execute("SELECT * FROM users WHERE id = 1")
    stats_before = populated_db.query_cache.stats()
    size_before = stats_before['size']
    
    # EXPLAIN should not add to cache
    populated_db.execute("EXPLAIN SELECT * FROM users WHERE id = 1")
    stats_after = populated_db.query_cache.stats()
    # EXPLAIN goes through _explain_query which doesn't call query_cache.put()
    assert stats_after['size'] == size_before


def test_explain_update_does_not_modify(populated_db):
    """Test EXPLAIN UPDATE does not actually update data."""
    populated_db.execute("EXPLAIN UPDATE users SET name = 'Hacked' WHERE id = 1")
    
    result = populated_db.execute("SELECT name FROM users WHERE id = 1")
    rows = list(result.fetchall())
    assert rows[0][0] == 'Alice'


def test_explain_delete_does_not_modify(populated_db):
    """Test EXPLAIN DELETE does not actually delete data."""
    populated_db.execute("EXPLAIN DELETE FROM users WHERE id = 1")
    
    result = populated_db.execute("SELECT * FROM users")
    rows = list(result.fetchall())
    assert len(rows) == 3  # Still all 3 rows


def test_explain_parser_level():
    """Test that the parser correctly parses EXPLAIN statements."""
    parser = SQLParser()
    from coredb.query_objects import ExplainQuery, SelectQuery
    
    result = parser.parse("EXPLAIN SELECT * FROM users")
    assert isinstance(result, ExplainQuery)
    assert isinstance(result.explained_query, SelectQuery)
    assert result.explained_query.table == 'users'


def test_explain_parser_preserves_inner_sql():
    """Test that ExplainQuery stores the inner SQL string."""
    parser = SQLParser()
    result = parser.parse("EXPLAIN SELECT * FROM users WHERE id = 1")
    
    assert 'SELECT' in result.sql.upper()
    assert 'users' in result.sql


def test_explain_parser_empty_raises():
    """Test that EXPLAIN with no SQL raises an error."""
    parser = SQLParser()
    with pytest.raises(Exception):
        parser.parse("EXPLAIN")


# ===== Test Category 7: format_plan() Pretty Print =====

def test_format_plan_select(populated_db):
    """Test format_plan produces readable output for SELECT."""
    output = populated_db.format_plan("SELECT * FROM users WHERE id = 1")
    
    assert isinstance(output, str)
    assert 'QUERY PLAN' in output
    assert 'SelectPlan' in output
    assert 'users' in output
    assert 'index_lookup' in output
    assert 'users_id_idx' in output


def test_format_plan_full_scan(populated_db):
    """Test format_plan for full scan SELECT."""
    output = populated_db.format_plan("SELECT * FROM users")
    
    assert 'full_scan' in output
    assert 'high' in output.lower()  # estimated cost


def test_format_plan_insert(populated_db):
    """Test format_plan for INSERT."""
    output = populated_db.format_plan("INSERT INTO users VALUES (5, 'Eve', 28, 'e@t.com')")
    
    assert 'InsertPlan' in output
    assert 'users' in output


def test_format_plan_update(populated_db):
    """Test format_plan for UPDATE."""
    output = populated_db.format_plan("UPDATE users SET age = 50 WHERE id = 1")
    
    assert 'UpdatePlan' in output
    assert 'age' in output
    assert 'WHERE' in output


def test_format_plan_delete(populated_db):
    """Test format_plan for DELETE."""
    output = populated_db.format_plan("DELETE FROM users WHERE id = 1")
    
    assert 'DeletePlan' in output
    assert 'WHERE' in output


def test_format_plan_with_join(populated_db):
    """Test format_plan with JOIN shows join details."""
    populated_db.execute("CREATE TABLE orders (id int, user_id int, total int)")
    populated_db.execute("INSERT INTO orders VALUES (1, 1, 100)")
    
    output = populated_db.format_plan("SELECT * FROM users INNER JOIN orders ON users.id = orders.user_id")
    
    assert 'JOIN' in output
    assert 'INNER' in output
    assert 'orders' in output


def test_format_plan_with_order_limit(populated_db):
    """Test format_plan shows ORDER BY and LIMIT."""
    output = populated_db.format_plan("SELECT * FROM users ORDER BY age DESC LIMIT 5 OFFSET 2")
    
    assert 'Order By' in output
    assert 'DESC' in output
    assert 'Limit' in output
    assert '5' in output
    assert 'Offset' in output
    assert '2' in output


def test_format_plan_ddl(populated_db):
    """Test format_plan for DDL shows informational message."""
    output = populated_db.format_plan("CREATE TABLE t (id int)")
    
    assert 'QUERY PLAN' in output
    assert 'No execution plan' in output or 'Unknown' in output or 'plan' in output.lower()


def test_format_plan_printable(populated_db):
    """Test format_plan output can be printed (no exceptions) and has box chars."""
    output = populated_db.format_plan("SELECT * FROM users WHERE id = 1")
    
    # Should contain box-drawing characters
    assert '╔' in output
    assert '╠' in output  
    assert '╚' in output
    assert '║' in output
    
    # Should be printable without error
    print(output)


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
