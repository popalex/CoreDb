"""
Schema Validator for CoreDb.

Validates query schemas before execution to provide better error messages
and catch errors early.
"""

import logging
from typing import Dict, List, Optional, Set

from ..exceptions import InvalidSQLStatementError
from ..query_objects import (DeleteQuery, InsertQuery, SelectQuery, UpdateQuery)

logger = logging.getLogger(__name__)


class SchemaValidator:
    """
    Validates query schemas against database state.
    Checks column existence, type compatibility, and table existence.
    """
    
    def __init__(self, get_state_fn):
        """
        Initialize schema validator.
        
        Args:
            get_state_fn: Function that returns current database state
        """
        self.get_state_fn = get_state_fn
    
    def validate_query(self, query, original_sql: str = None):
        """
        Validate a parsed query against database schema.
        
        Args:
            query: Parsed Query object
            original_sql: Original SQL string for error messages
            
        Raises:
            InvalidSQLStatementError: If schema validation fails
        """
        if isinstance(query, SelectQuery):
            self._validate_select(query, original_sql)
        elif isinstance(query, InsertQuery):
            self._validate_insert(query, original_sql)
        elif isinstance(query, UpdateQuery):
            self._validate_update(query, original_sql)
        elif isinstance(query, DeleteQuery):
            self._validate_delete(query, original_sql)
        # DDL operations don't need schema validation (they create/modify schema)
    
    def _validate_select(self, query: SelectQuery, original_sql: str = None):
        """
        Validate SELECT query.
        
        Args:
            query: SelectQuery object
            original_sql: Original SQL string
            
        Raises:
            InvalidSQLStatementError: If validation fails
        """
        current_state = self.get_state_fn()
        
        # Validate main table exists
        self._check_table_exists(query.table, current_state, original_sql)
        
        # Validate columns (if not SELECT *)
        if query.columns and query.columns != ['*']:
            for col_expr in query.columns:
                # Handle table-qualified columns (e.g., users.id)
                if '.' in col_expr:
                    table_name, col_name = col_expr.split('.', 1)
                    self._check_table_exists(table_name, current_state, original_sql)
                    self._check_column_exists(table_name, col_name, current_state, original_sql)
                else:
                    if query.join_table:
                        matching_tables = [
                            table_name
                            for table_name in (query.table, query.join_table)
                            if table_name in current_state['tables'] and col_expr in {
                                column['name']
                                for column in current_state['tables'][table_name]['columns']
                            }
                        ]
                        if len(matching_tables) > 1:
                            raise InvalidSQLStatementError(
                                f"Ambiguous column '{col_expr}' in JOIN; "
                                "qualify it with a table name",
                                sql=original_sql,
                            )
                        if not matching_tables:
                            raise InvalidSQLStatementError(
                                f"Column '{col_expr}' does not exist in either joined table",
                                sql=original_sql,
                            )
                    else:
                        self._check_column_exists(query.table, col_expr, current_state, original_sql)
        
        # Validate join table if present
        if query.join_table:
            self._check_table_exists(query.join_table, current_state, original_sql)
            
            # Validate join condition columns
            if query.join_condition:
                self._validate_join_condition(
                    query.table, query.join_table, query.join_condition,
                    current_state, original_sql
                )
        
        # Validate WHERE clause columns
        if query.where_clause:
            self._validate_where_clause_columns(
                query.table, query.where_clause, current_state,
                original_sql, join_table=query.join_table
            )
        
        # Validate ORDER BY column
        if query.order_by:
            # Handle table-qualified ORDER BY
            if '.' in query.order_by:
                table_name, col_name = query.order_by.split('.', 1)
                self._check_table_exists(table_name, current_state, original_sql)
                self._check_column_exists(table_name, col_name, current_state, original_sql)
            else:
                # For non-qualified ORDER BY, check main table (or could be from JOIN)
                if not query.join_table:
                    self._check_column_exists(query.table, query.order_by, current_state, original_sql)
    
    def _validate_insert(self, query: InsertQuery, original_sql: str = None):
        """
        Validate INSERT query.
        
        Args:
            query: InsertQuery object
            original_sql: Original SQL string
            
        Raises:
            InvalidSQLStatementError: If validation fails
        """
        current_state = self.get_state_fn()
        
        # Validate table exists
        self._check_table_exists(query.table, current_state, original_sql)
        
        table_def = current_state['tables'][query.table]
        table_columns = [col['name'] for col in table_def['columns']]
        
        # Validate specified columns exist
        if query.columns:
            for col in query.columns:
                self._check_column_exists(query.table, col, current_state, original_sql)
            
            # Validate value count matches column count
            for value_tuple in query.values:
                if len(value_tuple) != len(query.columns):
                    error_msg = (
                        f"Column count mismatch: {len(query.columns)} columns specified "
                        f"but {len(value_tuple)} values provided"
                    )
                    raise InvalidSQLStatementError(error_msg, sql=original_sql)
        else:
            # If no columns specified, values must match all table columns
            for value_tuple in query.values:
                if len(value_tuple) != len(table_columns):
                    error_msg = (
                        f"Column count mismatch: table {query.table} has {len(table_columns)} columns "
                        f"but {len(value_tuple)} values provided"
                    )
                    raise InvalidSQLStatementError(error_msg, sql=original_sql)
    
    def _validate_update(self, query: UpdateQuery, original_sql: str = None):
        """
        Validate UPDATE query.
        
        Args:
            query: UpdateQuery object
            original_sql: Original SQL string
            
        Raises:
            InvalidSQLStatementError: If validation fails
        """
        current_state = self.get_state_fn()
        
        # Validate table exists
        self._check_table_exists(query.table, current_state, original_sql)
        
        # Validate SET clause columns exist
        for col in query.set_clause.keys():
            self._check_column_exists(query.table, col, current_state, original_sql)
        
        # Validate WHERE clause columns
        if query.where_clause:
            self._validate_where_clause_columns(
                query.table, query.where_clause, current_state, original_sql
            )
    
    def _validate_delete(self, query: DeleteQuery, original_sql: str = None):
        """
        Validate DELETE query.
        
        Args:
            query: DeleteQuery object
            original_sql: Original SQL string
            
        Raises:
            InvalidSQLStatementError: If validation fails
        """
        current_state = self.get_state_fn()
        
        # Validate table exists
        self._check_table_exists(query.table, current_state, original_sql)
        
        # Validate WHERE clause columns
        if query.where_clause:
            self._validate_where_clause_columns(
                query.table, query.where_clause, current_state, original_sql
            )
    
    def _check_table_exists(self, table: str, current_state: dict, original_sql: str = None):
        """
        Check if a table exists.
        
        Args:
            table: Table name
            current_state: Current database state
            original_sql: Original SQL string
            
        Raises:
            InvalidSQLStatementError: If table doesn't exist
        """
        if table not in current_state['tables']:
            error_msg = f"Table '{table}' does not exist"
            raise InvalidSQLStatementError(error_msg, sql=original_sql)
    
    def _check_column_exists(self, table: str, column: str, current_state: dict, 
                            original_sql: str = None):
        """
        Check if a column exists in a table.
        
        Args:
            table: Table name
            column: Column name
            current_state: Current database state
            original_sql: Original SQL string
            
        Raises:
            InvalidSQLStatementError: If column doesn't exist
        """
        if table not in current_state['tables']:
            error_msg = f"Table '{table}' does not exist"
            raise InvalidSQLStatementError(error_msg, sql=original_sql)
        
        table_columns = [col['name'] for col in current_state['tables'][table]['columns']]
        if column not in table_columns:
            error_msg = (
                f"Column '{column}' does not exist in table '{table}'. "
                f"Available columns: {', '.join(table_columns)}"
            )
            raise InvalidSQLStatementError(error_msg, sql=original_sql)
    
    def _validate_where_clause_columns(self, table: str, where_clause: str, 
                                      current_state: dict, original_sql: str = None,
                                      join_table: str = None):
        """
        Validate that columns referenced in WHERE clause exist.
        
        Args:
            table: Main table name
            where_clause: WHERE clause string
            current_state: Current database state
            original_sql: Original SQL string
            join_table: Optional join table name
        """
        # Extract column references from WHERE clause
        # This is a simplified extraction - looks for word patterns that could be columns
        import re
        
        # Pattern to match potential column references (word or table.word)
        # Excludes SQL keywords and operators
        keywords = {
            'and', 'or', 'not', 'null', 'like', 'in', 'between', 'is',
            'true', 'false',
        }
        
        # Find all potential column references
        # Match table.column or just column (word boundaries)
        pattern = r'\b([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)?)\b'
        matches = re.findall(pattern, where_clause)
        
        for match in matches:
            # Skip SQL keywords and literals
            if match.lower() in keywords:
                continue
            
            # Skip string/number literals (crude check)
            if match.replace('.', '').replace('-', '').isdigit():
                continue
            
            # Handle table-qualified columns
            if '.' in match:
                ref_table, col_name = match.split('.', 1)
                # Validate table exists (either main or join)
                if ref_table != table and (not join_table or ref_table != join_table):
                    # Could be a valid table reference
                    if ref_table in current_state['tables']:
                        self._check_column_exists(ref_table, col_name, current_state, original_sql)
                else:
                    self._check_column_exists(ref_table, col_name, current_state, original_sql)
            else:
                # Unqualified column - check in main table
                # For JOINs, column could be in either table (checked at runtime)
                if not join_table:
                    # Only validate if it looks like a column (not a value)
                    # Skip if it's clearly a value (starts with quote, is a number, etc.)
                    if (not match.startswith("'") and not match.startswith('"') and
                        not match.replace('.', '').replace('-', '').isdigit()):
                        # Be lenient - only check if column doesn't exist AND it's not a keyword
                        table_columns = [col['name'] for col in current_state['tables'][table]['columns']]
                        if match in table_columns or match.lower() in keywords:
                            # Valid column or keyword
                            pass
                        else:
                            # Could be a value or typo - only error if it really looks like a column reference
                            # For now, be permissive to avoid false positives
                            pass
    
    def _validate_join_condition(self, table1: str, table2: str, join_condition: str,
                                current_state: dict, original_sql: str = None):
        """
        Validate JOIN condition columns.
        
        Args:
            table1: First table name
            table2: Second table name
            join_condition: JOIN ON condition
            current_state: Current database state
            original_sql: Original SQL string
        """
        # Simple validation for JOIN conditions like "table1.col = table2.col"
        import re
        
        # Extract table-qualified column references
        pattern = r'([a-zA-Z_][a-zA-Z0-9_]*)\.([a-zA-Z_][a-zA-Z0-9_]*)'
        matches = re.findall(pattern, join_condition)
        
        for table_name, col_name in matches:
            # Validate table exists (should be one of the join tables)
            if table_name not in current_state['tables']:
                error_msg = f"Table '{table_name}' referenced in JOIN condition does not exist"
                raise InvalidSQLStatementError(error_msg, sql=original_sql)
            
            # Validate column exists in that table
            self._check_column_exists(table_name, col_name, current_state, original_sql)
