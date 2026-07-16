"""
Query Planner for CoreDb.

This module generates optimized execution plans for SQL queries by:
- Choosing access methods (full scan vs index lookup)
- Selecting join strategies (nested loop vs hash join)
- Pre-parsing WHERE clauses
- Pre-compiling LIKE patterns
- Pre-fetching metadata
"""

import logging
import re
from typing import Dict, List, Optional, Any

from coredb.query_objects import (Query, SelectQuery, InsertQuery, UpdateQuery, DeleteQuery)
from coredb.query_plan import (QueryPlan, SelectPlan, InsertPlan, UpdatePlan, DeletePlan, JoinPlan)
from coredb.sql_ast import PlaceholderExpression
from coredb.sql_predicate_parser import SQLPredicateParser
from coredb.where_clause import WhereClauseEvaluator

logger = logging.getLogger(__name__)


class QueryPlanner:
    """
    Generates optimized execution plans for SQL queries.
    
    The planner makes decisions about:
    - Which indexes to use
    - Which join algorithms to employ
    - Pre-parses WHERE clauses into expression trees
    - Pre-compiles LIKE patterns
    """
    
    # Threshold for choosing hash join over nested loop
    HASH_JOIN_THRESHOLD = 100
    
    # Threshold for choosing sort-merge join (both tables must be at least this large)
    SORT_MERGE_THRESHOLD = 500
    
    def __init__(self, type_system, index_manager):
        """
        Initialize the query planner.
        
        Args:
            type_system: TypeSystem instance for metadata lookups
            index_manager: IndexManager instance for index information
        """
        self.type_system = type_system
        self.index_manager = index_manager
    
    def plan(self, query: Query, schema_state: dict) -> QueryPlan:
        """
        Generate an execution plan for a query.
        
        Args:
            query: Parsed SQL query
            schema_state: Current database schema state
            
        Returns:
            QueryPlan object with execution strategy
        """
        if isinstance(query, SelectQuery):
            return self._plan_select(query, schema_state)
        elif isinstance(query, InsertQuery):
            return self._plan_insert(query, schema_state)
        elif isinstance(query, UpdateQuery):
            return self._plan_update(query, schema_state)
        elif isinstance(query, DeleteQuery):
            return self._plan_delete(query, schema_state)
        else:
            # DDL and transaction commands don't use plans
            raise ValueError(f"Cannot plan query type: {type(query).__name__}")
    
    def _plan_select(self, query: SelectQuery, schema_state: dict) -> SelectPlan:
        """
        Generate execution plan for SELECT query.
        
        Chooses:
        - Access method (full scan vs index)
        - Join strategy
        - Pre-parses WHERE clause
        - Pre-compiles LIKE patterns
        """
        table = query.table
        columns = query.columns
        indexes = schema_state.get('indexes', {})
        
        # Pre-parse WHERE clause if present
        where_ast = None
        like_patterns = {}
        if query.where_clause:
            # Create a temporary evaluator to parse the WHERE clause
            evaluator = WhereClauseEvaluator(
                table=table,
                get_column_metadata_fn=lambda tbl, col: self.type_system.get_column_metadata(tbl, col, schema_state),
                cast_value_fn=self.type_system.cast_value
            )
            where_ast = query.where_ast or SQLPredicateParser().parse(
                query.where_clause,
                allow_placeholders=True,
            )
            like_patterns = evaluator.pre_compile_like_patterns(where_ast)
        
        # Choose access method
        access_method = 'full_scan'
        index_name = None
        index_column = None
        
        if query.where_clause and not query.join_type:
            # Try to find an index to use
            access_method, index_name, index_column = self._choose_access_method(
                table, where_ast, indexes, schema_state
            )
        
        # Plan JOIN if present
        join_plan = None
        if query.join_type:
            join_plan = self._choose_join_strategy(
                left_table=table,
                right_table=query.join_table,
                join_type=query.join_type,
                join_condition=query.join_condition,
                indexes=indexes,
                schema_state=schema_state
            )
        
        return SelectPlan(
            table=table,
            columns=columns,
            access_method=access_method,
            index_name=index_name,
            index_column=index_column,
            where_ast=where_ast,
            where_clause_raw=query.where_clause,
            join_plan=join_plan,
            order_by=query.order_by,
            order_direction=query.order_direction,
            limit=query.limit,
            offset=query.offset,
            like_patterns=like_patterns
        )
    
    def _plan_insert(self, query: InsertQuery, schema_state: dict) -> InsertPlan:
        """
        Generate execution plan for INSERT query.
        
        Pre-fetches:
        - Column metadata (types, constraints)
        - Primary key information
        - Unique constraint columns
        """
        table = query.table
        tables = schema_state.get('tables', {})
        
        if table not in tables:
            # Table doesn't exist, but let executor handle the error
            return InsertPlan(table, query.columns or [], [])
        
        table_info = tables[table]
        all_columns = table_info['columns']
        
        # Pre-fetch column metadata
        column_metadata = []
        for col in all_columns:
            try:
                metadata = self.type_system.get_column_metadata(table, col['name'], schema_state)
                column_metadata.append(metadata)
            except Exception:
                column_metadata.append({'name': col['name'], 'type': col['type']})
        
        # Check for primary key
        primary_keys = schema_state.get('primary_keys', {})
        has_primary_key = table in primary_keys
        
        # Find unique columns
        unique_columns = []
        for col in all_columns:
            if col.get('is_unique') or col.get('is_primary_key'):
                unique_columns.append(col['name'])
        
        return InsertPlan(
            table=table,
            columns=query.columns or [col['name'] for col in all_columns],
            column_metadata=column_metadata,
            has_primary_key=has_primary_key,
            unique_columns=unique_columns
        )
    
    def _plan_update(self, query: UpdateQuery, schema_state: dict) -> UpdatePlan:
        """
        Generate execution plan for UPDATE query.
        
        Pre-parses WHERE clause and identifies affected indexes.
        """
        table = query.table
        
        # Pre-parse WHERE clause if present
        where_ast = None
        like_patterns = {}
        if query.where_clause:
            evaluator = WhereClauseEvaluator(
                table=table,
                get_column_metadata_fn=lambda tbl, col: self.type_system.get_column_metadata(tbl, col, schema_state),
                cast_value_fn=self.type_system.cast_value
            )
            where_ast = SQLPredicateParser().parse(
                query.where_clause,
                allow_placeholders=True,
                placeholder_offset=sum(
                    isinstance(expression, PlaceholderExpression)
                    for expression in query.set_clause.values()
                ),
            )
            like_patterns = evaluator.pre_compile_like_patterns(where_ast)
        
        # Pre-fetch column metadata
        tables = schema_state.get('tables', {})
        column_metadata = []
        if table in tables:
            for col in tables[table]['columns']:
                try:
                    metadata = self.type_system.get_column_metadata(table, col['name'], schema_state)
                    column_metadata.append(metadata)
                except Exception:
                    column_metadata.append({'name': col['name'], 'type': col['type']})
        
        # Identify affected indexes (indexes on columns being updated)
        affected_indexes = []
        index_names = schema_state.get('index_names', {})
        for idx_name, idx_info in index_names.items():
            # idx_info is a tuple (table_name, column_name)
            idx_table, idx_column = idx_info
            if idx_table == table and idx_column in query.set_clause:
                affected_indexes.append(idx_name)
        
        return UpdatePlan(
            table=table,
            # Plans describe assignment structure only; literal and bound
            # values remain exclusively in the executable AST.
            set_columns={column: None for column in query.set_clause},
            where_ast=where_ast,
            where_clause_raw=query.where_clause,
            column_metadata=column_metadata,
            affected_indexes=affected_indexes,
            like_patterns=like_patterns
        )
    
    def _plan_delete(self, query: DeleteQuery, schema_state: dict) -> DeletePlan:
        """
        Generate execution plan for DELETE query.
        
        Pre-parses WHERE clause and identifies affected indexes.
        """
        table = query.table
        
        # Pre-parse WHERE clause if present
        where_ast = None
        like_patterns = {}
        if query.where_clause:
            evaluator = WhereClauseEvaluator(
                table=table,
                get_column_metadata_fn=lambda tbl, col: self.type_system.get_column_metadata(tbl, col, schema_state),
                cast_value_fn=self.type_system.cast_value
            )
            where_ast = query.where_ast or SQLPredicateParser().parse(
                query.where_clause,
                allow_placeholders=True,
            )
            like_patterns = evaluator.pre_compile_like_patterns(where_ast)
        
        # Identify all indexes on this table
        affected_indexes = []
        index_names = schema_state.get('index_names', {})
        for idx_name, idx_info in index_names.items():
            # idx_info is a tuple (table_name, column_name)
            idx_table, idx_column = idx_info
            if idx_table == table:
                affected_indexes.append(idx_name)
        
        return DeletePlan(
            table=table,
            where_ast=where_ast,
            where_clause_raw=query.where_clause,
            affected_indexes=affected_indexes,
            like_patterns=like_patterns
        )
    
    def _find_index_name(self, table: str, column: str, schema_state: dict) -> str:
        """
        Look up the actual index name from schema_state for a given table/column.
        
        Falls back to the conventional name format if not found.
        
        Args:
            table: Table name
            column: Column name
            schema_state: Current database state
            
        Returns:
            Index name string
        """
        index_names = schema_state.get('index_names', {})
        for idx_name, idx_info in index_names.items():
            idx_table, idx_column = idx_info
            if idx_table == table and idx_column == column:
                return idx_name
        # Fallback to conventional naming
        return f"{table}_{column}_idx"
    
    def _choose_access_method(self, table: str, where_ast: Optional[Dict],
                             indexes: Dict, schema_state: dict) -> tuple:
        """
        Choose how to access table rows.
        
        Args:
            table: Table name
            where_ast: Pre-parsed WHERE AST
            indexes: Index data from schema state
            schema_state: Full schema state for index name lookup
        
        Returns:
            (access_method, index_name, index_column) tuple
        """
        if not where_ast or table not in indexes:
            return ('full_scan', None, None)
        
        # Try to find a usable index
        # Currently only supports simple equality: column = value
        if where_ast.get('op') == '=':
            column = where_ast['left']
            if column in indexes[table]:
                index_name = self._find_index_name(table, column, schema_state)
                logger.debug(f"Chose index lookup on {index_name}")
                return ('index_lookup', index_name, column)
        
        # Check for AND with indexed column
        elif where_ast.get('op') == 'AND':
            # Try left side
            left_ast = where_ast['left']
            if left_ast.get('op') == '=' and left_ast['left'] in indexes.get(table, {}):
                column = left_ast['left']
                index_name = self._find_index_name(table, column, schema_state)
                logger.debug(f"Chose index lookup on {index_name} (AND left side)")
                return ('index_lookup', index_name, column)
            
            # Try right side
            right_ast = where_ast['right']
            if right_ast.get('op') == '=' and right_ast['left'] in indexes.get(table, {}):
                column = right_ast['left']
                index_name = self._find_index_name(table, column, schema_state)
                logger.debug(f"Chose index lookup on {index_name} (AND right side)")
                return ('index_lookup', index_name, column)
        
        # No usable index found
        return ('full_scan', None, None)
    
    def _choose_join_strategy(self, left_table: str, right_table: str,
                             join_type: str, join_condition: Optional[str],
                             indexes: Dict, schema_state: Dict) -> JoinPlan:
        """
        Choose the optimal join strategy based on table sizes and available indexes.
        
        Strategy selection priority:
        1. index_nested_loop - if an index exists on the join column of either table
        2. hash_join - for large equi-joins (O(n+m) but needs memory for hash table)
        3. sort_merge_join - for very large equi-joins where both tables are large
        4. nested_loop - fallback for small tables or non-equi-joins
        
        Returns:
            JoinPlan with chosen strategy
        """
        # Parse join condition to extract columns
        join_column_left = None
        join_column_right = None
        
        if join_condition:
            # Parse condition like "table1.col = table2.col"
            match = re.match(r'(\w+)\.(\w+)\s*=\s*(\w+)\.(\w+)', join_condition.strip())
            if match:
                table1, col1, table2, col2 = match.groups()
                if table1 == left_table:
                    join_column_left = col1
                    join_column_right = col2
                else:
                    join_column_left = col2
                    join_column_right = col1
        
        # Determine strategy
        strategy = 'nested_loop'  # Default
        build_side = 'right'
        index_side = None
        index_name = None
        estimated_rows = None
        
        if join_condition and join_column_left and join_column_right:
            # This is an equi-join — consider optimized strategies
            tables = schema_state.get('tables', {})
            left_size = len(tables.get(left_table, {}).get('rows', []))
            right_size = len(tables.get(right_table, {}).get('rows', []))
            estimated_rows = left_size * right_size  # worst case for nested loop
            
            # Priority 1: Check for index-nested-loop join
            # If an index exists on the join column, we can look up matches in O(1) per row
            left_has_index = join_column_left in indexes.get(left_table, {})
            right_has_index = join_column_right in indexes.get(right_table, {})
            
            if right_has_index:
                # Index on the inner (right) table — scan left, probe index on right
                strategy = 'index_nested_loop'
                index_side = 'right'
                index_name = self._find_index_name(right_table, join_column_right, schema_state)
                estimated_rows = left_size  # O(n) with index lookups
                logger.debug(f"Chose index nested loop join (index on right: {index_name}, "
                           f"left={left_size}, right={right_size})")
            elif left_has_index:
                # Index on the outer (left) table — scan right, probe index on left
                strategy = 'index_nested_loop'
                index_side = 'left'
                index_name = self._find_index_name(left_table, join_column_left, schema_state)
                estimated_rows = right_size  # O(m) with index lookups
                logger.debug(f"Chose index nested loop join (index on left: {index_name}, "
                           f"left={left_size}, right={right_size})")
            elif left_size >= self.SORT_MERGE_THRESHOLD and right_size >= self.SORT_MERGE_THRESHOLD:
                # Priority 2: Sort-merge for very large tables (good when both are large)
                strategy = 'sort_merge_join'
                estimated_rows = max(left_size, right_size)  # O(n*log(n) + m*log(m))
                logger.debug(f"Chose sort-merge join (left={left_size}, right={right_size})")
            elif left_size >= self.HASH_JOIN_THRESHOLD or right_size >= self.HASH_JOIN_THRESHOLD:
                # Priority 3: Hash join for moderately large tables
                strategy = 'hash_join'
                build_side = 'left' if left_size < right_size else 'right'
                estimated_rows = max(left_size, right_size)  # O(n + m)
                logger.debug(f"Chose hash join (left={left_size}, right={right_size}, "
                           f"build={build_side})")
            else:
                estimated_rows = left_size * right_size
                logger.debug(f"Chose nested loop join (tables too small for optimized joins)")
        else:
            # Non-equi-join or CROSS JOIN - must use nested loop
            logger.debug(f"Chose nested loop join (non-equi or cross join)")
        
        return JoinPlan(
            join_type=join_type,
            join_table=right_table,
            strategy=strategy,
            join_column_left=join_column_left,
            join_column_right=join_column_right,
            build_side=build_side,
            index_side=index_side,
            index_name=index_name,
            estimated_rows=estimated_rows
        )
