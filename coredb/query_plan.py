"""
Query Plan objects for CoreDb.

This module defines query plan classes that capture pre-computed execution strategies,
allowing for plan reuse and caching.
"""

from typing import Dict, List, Optional, Any
import re


class QueryPlan:
    """Base class for all query plans."""
    pass


class JoinPlan:
    """
    Execution plan for a JOIN operation.
    
    Attributes:
        join_type: Type of join (INNER, LEFT, RIGHT, CROSS)
        join_table: Name of table to join with
        strategy: Join algorithm (nested_loop, hash_join, sort_merge_join, index_nested_loop)
        join_column_left: Column from left table in join condition
        join_column_right: Column from right table in join condition
        build_side: Which side to use as build table for hash join (left or right)
        index_side: Which side has the index for index_nested_loop ('left' or 'right')
        index_name: Name of the index used for index_nested_loop
        estimated_rows: Estimated result row count
    """
    
    # Valid join strategies
    STRATEGIES = ('nested_loop', 'hash_join', 'sort_merge_join', 'index_nested_loop')
    
    def __init__(self, join_type: str, join_table: str, strategy: str,
                 join_column_left: Optional[str] = None,
                 join_column_right: Optional[str] = None,
                 build_side: str = 'right',
                 index_side: Optional[str] = None,
                 index_name: Optional[str] = None,
                 estimated_rows: Optional[int] = None):
        self.join_type = join_type
        self.join_table = join_table
        self.strategy = strategy
        self.join_column_left = join_column_left
        self.join_column_right = join_column_right
        self.build_side = build_side
        self.index_side = index_side
        self.index_name = index_name
        self.estimated_rows = estimated_rows
    
    def __repr__(self):
        return (f"JoinPlan(type={self.join_type}, table={self.join_table}, "
                f"strategy={self.strategy}, left_col={self.join_column_left}, "
                f"right_col={self.join_column_right}, build={self.build_side})")


class SelectPlan(QueryPlan):
    """
    Execution plan for a SELECT query.
    
    Attributes:
        table: Primary table to select from
        columns: List of column names to select
        access_method: How to access rows (full_scan, index_lookup, index_range_scan)
        index_name: Name of index to use (if applicable)
        index_column: Column on which index is defined
        where_ast: Pre-parsed WHERE clause expression tree
        where_clause_raw: Raw WHERE clause string (for cache key)
        join_plan: JOIN execution plan (if applicable)
        order_by: Column to sort by
        order_direction: Sort direction (ASC or DESC)
        limit: Maximum number of rows to return
        offset: Number of rows to skip
        like_patterns: Pre-compiled LIKE regex patterns
    """
    
    def __init__(self, table: str, columns: List[str],
                 access_method: str = 'full_scan',
                 index_name: Optional[str] = None,
                 index_column: Optional[str] = None,
                 where_ast: Optional[Dict] = None,
                 where_clause_raw: Optional[str] = None,
                 join_plan: Optional[JoinPlan] = None,
                 order_by: Optional[str] = None,
                 order_direction: str = 'ASC',
                 limit: Optional[int] = None,
                 offset: Optional[int] = None,
                 like_patterns: Optional[Dict[str, Any]] = None):
        self.table = table
        self.columns = columns
        self.access_method = access_method
        self.index_name = index_name
        self.index_column = index_column
        self.where_ast = where_ast
        self.where_clause_raw = where_clause_raw
        self.join_plan = join_plan
        self.order_by = order_by
        self.order_direction = order_direction
        self.limit = limit
        self.offset = offset
        self.like_patterns = like_patterns or {}
    
    def __repr__(self):
        return (f"SelectPlan(table={self.table}, cols={len(self.columns)}, "
                f"access={self.access_method}, index={self.index_name}, "
                f"has_where={self.where_ast is not None}, "
                f"has_join={self.join_plan is not None})")


class InsertPlan(QueryPlan):
    """
    Execution plan for an INSERT query.
    
    Attributes:
        table: Table to insert into
        columns: Column names
        column_metadata: Pre-fetched column type and constraint information
        has_primary_key: Whether table has a primary key
        unique_columns: Columns with unique constraints
    """
    
    def __init__(self, table: str, columns: List[str],
                 column_metadata: List[Dict],
                 has_primary_key: bool = False,
                 unique_columns: Optional[List[str]] = None):
        self.table = table
        self.columns = columns
        self.column_metadata = column_metadata
        self.has_primary_key = has_primary_key
        self.unique_columns = unique_columns or []
    
    def __repr__(self):
        return (f"InsertPlan(table={self.table}, cols={len(self.columns)}, "
                f"has_pk={self.has_primary_key}, unique_cols={len(self.unique_columns)})")


class UpdatePlan(QueryPlan):
    """
    Execution plan for an UPDATE query.
    
    Attributes:
        table: Table to update
        set_columns: Columns being updated (values are intentionally omitted)
        where_ast: Pre-parsed WHERE clause expression tree
        where_clause_raw: Raw WHERE clause string
        column_metadata: Pre-fetched column type information
        affected_indexes: List of index names that need updating
        like_patterns: Pre-compiled LIKE regex patterns for WHERE clause
    """
    
    def __init__(self, table: str, set_columns: Dict[str, Any],
                 where_ast: Optional[Dict] = None,
                 where_clause_raw: Optional[str] = None,
                 column_metadata: Optional[List[Dict]] = None,
                 affected_indexes: Optional[List[str]] = None,
                 like_patterns: Optional[Dict[str, Any]] = None):
        self.table = table
        self.set_columns = set_columns
        self.where_ast = where_ast
        self.where_clause_raw = where_clause_raw
        self.column_metadata = column_metadata or []
        self.affected_indexes = affected_indexes or []
        self.like_patterns = like_patterns or {}
    
    def __repr__(self):
        return (f"UpdatePlan(table={self.table}, set_cols={len(self.set_columns)}, "
                f"has_where={self.where_ast is not None}, "
                f"affected_indexes={len(self.affected_indexes)})")


class DeletePlan(QueryPlan):
    """
    Execution plan for a DELETE query.
    
    Attributes:
        table: Table to delete from
        where_ast: Pre-parsed WHERE clause expression tree
        where_clause_raw: Raw WHERE clause string
        affected_indexes: List of index names that need rebuilding
        like_patterns: Pre-compiled LIKE regex patterns for WHERE clause
    """
    
    def __init__(self, table: str,
                 where_ast: Optional[Dict] = None,
                 where_clause_raw: Optional[str] = None,
                 affected_indexes: Optional[List[str]] = None,
                 like_patterns: Optional[Dict[str, Any]] = None):
        self.table = table
        self.where_ast = where_ast
        self.where_clause_raw = where_clause_raw
        self.affected_indexes = affected_indexes or []
        self.like_patterns = like_patterns or {}
    
    def __repr__(self):
        return (f"DeletePlan(table={self.table}, has_where={self.where_ast is not None}, "
                f"affected_indexes={len(self.affected_indexes)})")
