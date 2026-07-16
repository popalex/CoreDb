"""
Query Executor for CoreDb.

Handles SELECT queries with support for joins, filtering, ordering, and pagination.
Supports query plan execution for optimized performance.
"""

import logging
import re
from typing import Any, List, Optional, Tuple, TYPE_CHECKING

from ..exceptions import InvalidSQLStatementError, QueryResourceLimitError
from ..sql_diagnostics import sql_fingerprint
from ..result import QueryResult
from .base_executor import BaseExecutor

if TYPE_CHECKING:
    from ..query_plan import SelectPlan

logger = logging.getLogger(__name__)


class QueryExecutor(BaseExecutor):
    """
    Executes SELECT queries with advanced features.
    """
    
    def __init__(
        self,
        storage_engine,
        transaction_manager,
        type_system,
        where_evaluator_class,
        max_join_rows: int = 100000,
    ):
        """
        Initialize query executor.
        
        Args:
            storage_engine: StorageEngine instance
            transaction_manager: TransactionManager instance
            type_system: TypeSystem instance
            where_evaluator_class: WhereClauseEvaluator class (not instance)
        """
        super().__init__(storage_engine, transaction_manager)
        self.type_system = type_system
        self.where_evaluator_class = where_evaluator_class
        if type(max_join_rows) is not int or max_join_rows <= 0:
            raise ValueError("max_join_rows must be a positive integer")
        self.max_join_rows = max_join_rows

    def _ensure_join_capacity(self, actual: int) -> None:
        if actual > self.max_join_rows:
            raise QueryResourceLimitError(
                "intermediate row count",
                self.max_join_rows,
                actual,
            )

    def _append_join_row(
        self,
        joined_rows: List[dict],
        joined_row: dict,
    ) -> None:
        self._ensure_join_capacity(len(joined_rows) + 1)
        joined_rows.append(joined_row)
    
    def select(self, table: str, columns: List, join_type: Optional[str] = None, 
              join_table: Optional[str] = None, join_condition: Optional[str] = None, 
              where: Optional[str] = None, order_by: Optional[str] = None, 
              order_direction: str = 'ASC', limit: Optional[int] = None, 
              offset: Optional[int] = None, plan: Optional['SelectPlan'] = None,
              where_ast: Optional[dict[str, Any]] = None) -> QueryResult:
        """
        Execute a SELECT query with optional joins, filtering, ordering, and pagination.
        
        Args:
            table: Main table name
            columns: List of column names to select
            join_type: Type of join ('inner', 'left', 'right', 'cross', or None)
            join_table: Table to join with
            join_condition: Join condition (e.g., "table1.col1=table2.col2")
            where: WHERE clause for filtering
            order_by: Column to order by
            order_direction: 'ASC' or 'DESC'
            limit: Maximum number of rows to return
            offset: Number of rows to skip
            plan: Optional pre-computed SelectPlan for optimization
            
        Returns:
            QueryResult object containing selected column values
        """
        logger.debug(f"Selecting columns {columns} from table {table} "
                    f"(plan={'provided' if plan else 'none'})")

        current_state = self.get_current_state()

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        if join_table and join_table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Join table {join_table} does not exist")

        # JOIN rows use qualified keys. Expand wildcards from schema so SELECT
        # * is correct even when either side contains no rows.
        if columns is None or (len(columns) == 1 and columns[0] == '*'):
            if join_table:
                columns = [
                    *(f"{table}.{column}" for column in self._schema_columns(current_state, table)),
                    *(f"{join_table}.{column}" for column in self._schema_columns(current_state, join_table)),
                ]
            else:
                columns = self._schema_columns(current_state, table)
        elif join_table:
            columns = [
                self._resolve_join_projection(column, table, join_table, current_state)
                for column in columns
            ]

        result = []

        # Get the rows from the current transaction or the main table
        rows = current_state['tables'][table]['rows']

        if join_table:
            # Use join plan if available
            if plan and plan.join_plan:
                if plan.join_plan.strategy == 'hash_join':
                    joined_rows = self._execute_hash_join(
                        main_table=table,
                        main_rows=rows,
                        join_plan=plan.join_plan,
                        current_state=current_state
                    )
                elif plan.join_plan.strategy == 'sort_merge_join':
                    joined_rows = self._execute_sort_merge_join(
                        main_table=table,
                        main_rows=rows,
                        join_plan=plan.join_plan,
                        current_state=current_state
                    )
                elif plan.join_plan.strategy == 'index_nested_loop':
                    joined_rows = self._execute_index_nested_loop_join(
                        main_table=table,
                        main_rows=rows,
                        join_plan=plan.join_plan,
                        current_state=current_state
                    )
                else:
                    joined_rows = self._execute_join(
                        table, rows, join_table, join_type, join_condition, current_state
                    )
            else:
                joined_rows = self._execute_join(
                    table, rows, join_table, join_type, join_condition, current_state
                )
        else:
            # If no join table, then the joined rows are the same as the main table
            joined_rows = rows

        if (where and not join_table and plan and where_ast is not None
                and plan.access_method == 'index_lookup'):
            indexed_rows = self._rows_for_index_plan(
                table,
                rows,
                current_state,
                plan,
                where_ast,
            )
            if indexed_rows is not None:
                joined_rows = indexed_rows
                logger.debug(
                    "Executed planned index lookup on %s [predicate=%s]",
                    plan.index_name,
                    sql_fingerprint(where),
                )

        # Apply WHERE clause filtering
        if where:
            if where_ast is not None:
                filtered_rows = self._apply_where_filter_with_ast(
                    where, where_ast, joined_rows, table, current_state
                )
            # Use plan if available (has pre-parsed AST and compiled patterns)
            elif plan and plan.where_ast:
                filtered_rows = self._apply_where_filter_with_plan(
                    joined_rows, table, join_table, current_state, plan
                )
            elif not join_table:
                # Try to use index for simple equality conditions (no joins, no plan)
                indexed_rows = self._try_index_lookup(table, where, rows, current_state)
                if indexed_rows is not None:
                    # Index was used successfully
                    filtered_rows = indexed_rows
                    logger.debug(
                        "Used index for WHERE clause [fingerprint=%s]",
                        sql_fingerprint(where),
                    )
                else:
                    # Fall back to full scan
                    filtered_rows = self._apply_where_filter(
                        where, joined_rows, table, join_table, current_state
                    )
            else:
                filtered_rows = self._apply_where_filter(
                    where, joined_rows, table, join_table, current_state
                )
        else:
            filtered_rows = joined_rows

        # Create result tuples with selected columns
        for row in filtered_rows:
            result.append(tuple(row.get(col) for col in columns))

        # Apply ORDER BY if specified
        if order_by:
            result = self._apply_ordering(result, columns, order_by, order_direction)

        # Apply OFFSET and LIMIT
        if offset is not None:
            result = result[offset:]
        if limit is not None:
            result = result[:limit]

        return QueryResult(columns, result)

    @staticmethod
    def _schema_columns(current_state: dict, table: str) -> List[str]:
        """Return column names from schema rather than inferring them from rows."""
        return [column['name'] for column in current_state['tables'][table]['columns']]

    def _resolve_join_projection(
        self,
        column: str,
        main_table: str,
        join_table: str,
        current_state: dict,
    ) -> str:
        """Resolve an unqualified JOIN projection or reject ambiguity."""
        if '.' in column:
            return column

        candidates = [
            table
            for table in (main_table, join_table)
            if column in self._schema_columns(current_state, table)
        ]
        if len(candidates) != 1:
            if candidates:
                raise InvalidSQLStatementError(
                    f"Ambiguous column '{column}' in JOIN; qualify it with a table name"
                )
            raise InvalidSQLStatementError(
                f"Column '{column}' does not exist in either joined table"
            )
        return f"{candidates[0]}.{column}"
    
    def _execute_join(self, main_table: str, main_rows: List, join_table: str, 
                     join_type: str, join_condition: str, current_state: dict) -> List[dict]:
        """
        Execute a JOIN operation between two tables.
        
        Args:
            main_table: Main table name
            main_rows: Rows from main table
            join_table: Table to join with
            join_type: Type of join ('inner', 'left', 'right', 'cross')
            join_condition: Join condition (e.g., "table1.col1=table2.col2")
            current_state: Current database state
            
        Returns:
            List of joined row dictionaries
        """
        if join_table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Join table {join_table} does not exist")
        
        join_rows = current_state['tables'][join_table]['rows']
        joined_rows = []
        main_columns = self._schema_columns(current_state, main_table)
        join_columns = self._schema_columns(current_state, join_table)

        # Special case for cross joins which don't have a join condition
        if join_type == 'cross':
            self._ensure_join_capacity(len(main_rows) * len(join_rows))
            main_table_name = main_table
            join_table_name = join_table
        else:
            main_table_name, main_column = join_condition.split('=')[0].strip().split('.')
            join_table_name, join_column = join_condition.split('=')[1].strip().split('.')

            if main_table_name != main_table or join_table_name != join_table:
                raise InvalidSQLStatementError("Invalid join condition")

        # Handle left and inner joins
        for row in main_rows:
            match_found = False
            for join_row in join_rows:
                main_value = row.get(main_column) if join_type != 'cross' else None
                join_value = join_row.get(join_column) if join_type != 'cross' else None
                if (join_type != 'cross' and main_value is not None and
                        join_value is not None and main_value == join_value):
                    joined_row = {
                        **{f"{main_table_name}.{k}": v for k, v in row.items()},
                        **{f"{join_table_name}.{k}": v for k, v in join_row.items()}
                    }
                    self._append_join_row(joined_rows, joined_row)
                    match_found = True
            
            if join_type == 'left' and not match_found:
                joined_row = {
                    **{f"{main_table_name}.{k}": v for k, v in row.items()},
                    **{f"{join_table_name}.{k}": None for k in join_columns}
                }
                self._append_join_row(joined_rows, joined_row)

        # Handle right joins
        if join_type == 'right':
            for join_row in join_rows:
                match_found = False
                for row in main_rows:
                    main_value = row.get(main_column)
                    join_value = join_row.get(join_column)
                    if (main_value is not None and join_value is not None and
                            main_value == join_value):
                        match_found = True
                        break
                if not match_found:
                    joined_row = {
                        **{f"{main_table_name}.{k}": None for k in main_columns},
                        **{f"{join_table_name}.{k}": v for k, v in join_row.items()}
                    }
                    self._append_join_row(joined_rows, joined_row)
        
        # Handle cross joins
        if join_type == 'cross':
            for row in main_rows:
                for join_row in join_rows:
                    joined_row = {
                        **{f"{main_table_name}.{k}": v for k, v in row.items()},
                        **{f"{join_table_name}.{k}": v for k, v in join_row.items()}
                    }
                    self._append_join_row(joined_rows, joined_row)

        return joined_rows
    
    def _apply_where_filter(self, where: str, rows: List[dict], main_table: str, 
                           join_table: Optional[str], current_state: dict) -> List[dict]:
        """
        Apply WHERE clause filtering to rows.
        
        Args:
            where: WHERE clause string
            rows: Rows to filter
            main_table: Main table name
            join_table: Joined table name (if any)
            current_state: Current database state
            
        Returns:
            Filtered list of rows
        """
        # Determine the table context for WHERE clause evaluation
        where_table = main_table
        if join_table and '.' in where:
            # Extract table name from table-qualified column (e.g., "users.id")
            # But check if dot is before any operator
            first_dot = where.index('.')
            # Look for common operators
            op_positions = []
            for op in ['<=', '>=', '!=', '<>', '=', '<', '>', ' LIKE ', ' IN ', ' BETWEEN ', ' IS ']:
                if op in where:
                    op_positions.append(where.index(op))
            
            if op_positions and first_dot < min(op_positions):
                # Dot is in column name, not value
                where_table = where.split('.')[0].strip()
        
        # Use the WhereClauseEvaluator for robust WHERE clause handling
        evaluator = self.where_evaluator_class(
            table=where_table,
            get_column_metadata_fn=lambda tbl, col: self.type_system.get_column_metadata(tbl, col, current_state),
            cast_value_fn=self.type_system.cast_value
        )
        return evaluator.evaluate(where, rows)
    
    @classmethod
    def _find_index_equality(
        cls,
        where_ast: dict[str, Any],
        column: str,
    ) -> Tuple[bool, Any]:
        """Find the equality selected by the planner without retaining its value."""
        if where_ast.get('op') == '=' and where_ast.get('left') == column:
            return True, where_ast.get('right')
        if where_ast.get('op') == 'AND':
            for side in ('left', 'right'):
                child = where_ast.get(side)
                if isinstance(child, dict):
                    found, value = cls._find_index_equality(child, column)
                    if found:
                        return True, value
        return False, None

    def _lookup_index_rows(
        self,
        table: str,
        column: str,
        lookup_value: Any,
        rows: List[dict],
        current_state: dict,
    ) -> Optional[List[dict]]:
        """Return index candidates, or ``None`` when the index is unusable."""
        table_indexes = current_state.get('indexes', {}).get(table, {})
        index = table_indexes.get(column)
        if not isinstance(index, dict):
            return None

        row_indices = index.get(lookup_value, [])
        if not isinstance(row_indices, list):
            return None
        if any(type(position) is not int for position in row_indices):
            return None
        if row_indices != sorted(set(row_indices)):
            return None
        if any(position < 0 or position >= len(rows) for position in row_indices):
            return None

        candidates = [rows[position] for position in row_indices]
        if any(row.get(column) != lookup_value for row in candidates):
            return None
        return candidates

    def _rows_for_index_plan(
        self,
        table: str,
        rows: List[dict],
        current_state: dict,
        plan: 'SelectPlan',
        where_ast: dict[str, Any],
    ) -> Optional[List[dict]]:
        """Execute a validated equality lookup selected by a ``SelectPlan``."""
        column = plan.index_column
        if not column or not plan.index_name:
            return None

        catalog_entry = current_state.get('index_names', {}).get(plan.index_name)
        if not isinstance(catalog_entry, (list, tuple)):
            return None
        if tuple(catalog_entry) != (table, column):
            return None

        found, lookup_value = self._find_index_equality(where_ast, column)
        if not found:
            return None
        column_meta = self.type_system.get_column_metadata(
            table,
            column,
            current_state,
        )
        lookup_value = self.type_system.cast_value(
            lookup_value,
            column_meta['type'],
            column,
        )
        return self._lookup_index_rows(
            table,
            column,
            lookup_value,
            rows,
            current_state,
        )

    def _try_index_lookup(self, table: str, where: str, rows: List[dict],
                          current_state: dict) -> Optional[List[dict]]:
        """
        Try to use an index for a simple equality condition.
        
        Only works for simple conditions like "column = 'value'" or "column = value".
        Returns None if index cannot be used (complex WHERE, no index, etc.)
        
        Args:
            table: Table name
            where: WHERE clause string
            rows: All rows in the table
            current_state: Current database state
            
        Returns:
            List of matching rows if index was used, None otherwise
        """
        # Only handle simple equality: column = value (no AND/OR)
        where_upper = where.upper()
        if ' AND ' in where_upper or ' OR ' in where_upper or ' NOT ' in where_upper:
            return None
        
        # Match patterns like: column = 'value' or column = value or column='value'
        # Be careful not to match <=, >=, !=, <>
        match = re.match(
            r"^\s*(\w+)\s*=\s*(.+?)\s*$",
            where,
            re.IGNORECASE
        )
        
        if not match:
            return None
        
        column = match.group(1)
        value_str = match.group(2).strip()
        
        # Check if we have an index on this column
        indexes = current_state.get('indexes', {})
        if table not in indexes or column not in indexes[table]:
            return None
        
        # Parse the value (strip quotes if present)
        if (value_str.startswith("'") and value_str.endswith("'")) or \
           (value_str.startswith('"') and value_str.endswith('"')):
            lookup_value = value_str[1:-1]
        else:
            # Try to convert to number if it looks like one
            try:
                if '.' in value_str:
                    lookup_value = float(value_str)
                else:
                    lookup_value = int(value_str)
            except ValueError:
                lookup_value = value_str
        
        # Get column type and cast the lookup value
        column_meta = self.type_system.get_column_metadata(table, column, current_state)
        if column_meta:
            lookup_value = self.type_system.cast_value(lookup_value, column_meta['type'], column)
        
        return self._lookup_index_rows(
            table,
            column,
            lookup_value,
            rows,
            current_state,
        )
    
    def _apply_ordering(self, result: List[Tuple], columns: List[str], 
                       order_by: str, order_direction: str) -> List[Tuple]:
        """
        Apply ORDER BY clause to result set.
        
        Args:
            result: Result tuples
            columns: Column names
            order_by: Column to order by
            order_direction: 'ASC' or 'DESC'
            
        Returns:
            Sorted list of tuples
        """
        # Handle table-qualified column names (e.g., table.column)
        order_column = order_by
        
        # Find the index of the order_by column in the result columns
        try:
            col_index = columns.index(order_column)
        except ValueError:
            raise InvalidSQLStatementError(f"ORDER BY column '{order_column}' not in SELECT columns")
        
        # Sort the result by the specified column
        # Strategy: Separate None and non-None values, sort non-None, then concatenate
        reverse = (order_direction.upper() == 'DESC')
        
        none_rows = [row for row in result if row[col_index] is None]
        non_none_rows = [row for row in result if row[col_index] is not None]
        
        # Sort non-None rows
        non_none_rows.sort(key=lambda row: row[col_index], reverse=reverse)
        
        # NULLs always come first
        return none_rows + non_none_rows
    
    def _apply_where_filter_with_plan(self, rows: List[dict], table: str, 
                                      join_table: Optional[str], current_state: dict,
                                      plan: 'SelectPlan') -> List[dict]:
        """
        Apply WHERE filter using pre-parsed AST and compiled patterns from plan.
        
        Args:
            rows: Rows to filter
            table: Main table name
            join_table: Optional join table name
            current_state: Current database state
            plan: SelectPlan with pre-parsed WHERE AST and compiled LIKE patterns
            
        Returns:
            Filtered rows
        """
        evaluator = self.where_evaluator_class(
            table=table,
            get_column_metadata_fn=lambda tbl, col: self.type_system.get_column_metadata(tbl, col, current_state),
            cast_value_fn=self.type_system.cast_value
        )
        
        # Use pre-parsed AST and compiled patterns from plan
        return evaluator.evaluate(
            plan.where_clause_raw,
            rows,
            pre_parsed_ast=plan.where_ast,
            compiled_patterns=plan.like_patterns
        )

    def _apply_where_filter_with_ast(
        self,
        where: str,
        where_ast: dict[str, Any],
        rows: List[dict],
        table: str,
        current_state: dict,
    ) -> List[dict]:
        """Apply an execution-specific predicate AST instead of a cached plan AST."""
        evaluator = self.where_evaluator_class(
            table=table,
            get_column_metadata_fn=lambda tbl, col: self.type_system.get_column_metadata(
                tbl, col, current_state
            ),
            cast_value_fn=self.type_system.cast_value,
        )
        return evaluator.evaluate(where, rows, pre_parsed_ast=where_ast)
    
    def _execute_hash_join(self, main_table: str, main_rows: List[dict],
                          join_plan, current_state: dict) -> List[dict]:
        """
        Execute a hash join between two tables.
        
        Builds a hash table on one side and probes with the other.
        More efficient than nested loop join for large tables.
        
        Args:
            main_table: Main table name
            main_rows: Rows from main table
            join_plan: JoinPlan with join details
            current_state: Current database state
            
        Returns:
            List of joined row dictionaries
        """
        join_table = join_plan.join_table
        join_type = join_plan.join_type
        left_col = join_plan.join_column_left
        right_col = join_plan.join_column_right
        
        if join_table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Join table {join_table} does not exist")
        
        join_rows = current_state['tables'][join_table]['rows']
        
        # Determine build and probe sides
        if join_plan.build_side == 'left':
            build_rows = main_rows
            build_col = left_col
            probe_rows = join_rows
            probe_col = right_col
            build_table_name = main_table
            probe_table_name = join_table
        else:
            build_rows = join_rows
            build_col = right_col
            probe_rows = main_rows
            probe_col = left_col
            build_table_name = join_table
            probe_table_name = main_table
        
        # Build phase: Create hash table
        hash_table = {}
        for row in build_rows:
            key = row.get(build_col)
            if key is None:
                continue
            if key not in hash_table:
                hash_table[key] = []
            hash_table[key].append(row)
        
        # Probe phase: Find matches
        joined_rows = []
        matched_build_keys = set()
        unmatched_probe_rows = []  # Track unmatched probe rows for LEFT/RIGHT JOIN
        
        for probe_row in probe_rows:
            key = probe_row.get(probe_col)
            matches = [] if key is None else hash_table.get(key, [])
            
            if matches:
                matched_build_keys.add(key)
                for build_row in matches:
                    if join_plan.build_side == 'left':
                        joined_row = {
                            **{f"{main_table}.{k}": v for k, v in build_row.items()},
                            **{f"{join_table}.{k}": v for k, v in probe_row.items()}
                        }
                    else:
                        joined_row = {
                            **{f"{main_table}.{k}": v for k, v in probe_row.items()},
                            **{f"{join_table}.{k}": v for k, v in build_row.items()}
                        }
                    self._append_join_row(joined_rows, joined_row)
            else:
                unmatched_probe_rows.append(probe_row)
        
        # Handle LEFT JOIN unmatched rows
        if join_type == 'left':
            if join_plan.build_side == 'right':
                # Main table is probe side — unmatched probes are unmatched main rows
                right_cols = self._schema_columns(current_state, join_table)
                for probe_row in unmatched_probe_rows:
                    joined_row = {
                        **{f"{main_table}.{k}": v for k, v in probe_row.items()},
                        **{f"{join_table}.{k}": None for k in right_cols}
                    }
                    self._append_join_row(joined_rows, joined_row)
            else:
                # Main table is build side — unmatched builds are unmatched main rows
                right_cols = self._schema_columns(current_state, join_table)
                for build_row in build_rows:
                    key = build_row.get(build_col)
                    if key not in matched_build_keys:
                        joined_row = {
                            **{f"{main_table}.{k}": v for k, v in build_row.items()},
                            **{f"{join_table}.{k}": None for k in right_cols}
                        }
                        self._append_join_row(joined_rows, joined_row)
        
        # Handle RIGHT JOIN unmatched rows
        if join_type == 'right':
            left_cols = self._schema_columns(current_state, main_table)
            if join_plan.build_side == 'right':
                # Join table is build side — unmatched builds are unmatched join rows
                for build_row in build_rows:
                    key = build_row.get(build_col)
                    if key not in matched_build_keys:
                        joined_row = {
                            **{f"{main_table}.{k}": None for k in left_cols},
                            **{f"{join_table}.{k}": v for k, v in build_row.items()}
                        }
                        self._append_join_row(joined_rows, joined_row)
            else:
                # Join table is probe side — unmatched probes are unmatched join rows
                for probe_row in unmatched_probe_rows:
                    joined_row = {
                        **{f"{main_table}.{k}": None for k in left_cols},
                        **{f"{join_table}.{k}": v for k, v in probe_row.items()}
                    }
                    self._append_join_row(joined_rows, joined_row)
        
        logger.debug(f"Hash join completed: {len(joined_rows)} result rows")
        return joined_rows

    def _execute_sort_merge_join(self, main_table: str, main_rows: List[dict],
                                 join_plan, current_state: dict) -> List[dict]:
        """
        Execute a sort-merge join between two tables.
        
        Both sides are sorted by the join key, then merged in a single linear pass.
        Complexity: O(n*log(n) + m*log(m)) for sorting + O(n+m) for merging.
        Best for very large tables where both sides are comparable in size.
        
        Args:
            main_table: Main table name
            main_rows: Rows from main table
            join_plan: JoinPlan with join details
            current_state: Current database state
            
        Returns:
            List of joined row dictionaries
        """
        join_table = join_plan.join_table
        join_type = join_plan.join_type
        left_col = join_plan.join_column_left
        right_col = join_plan.join_column_right
        
        if join_table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Join table {join_table} does not exist")
        
        join_rows = current_state['tables'][join_table]['rows']
        
        # Sort both sides by join key (handle None values by placing them last)
        def sort_key(row, col):
            val = row.get(col)
            # (0, val) for non-None, (1, '') for None — pushes NULLs to end
            return (0, val) if val is not None else (1, '')
        
        left_sorted = sorted(main_rows, key=lambda r: sort_key(r, left_col))
        right_sorted = sorted(join_rows, key=lambda r: sort_key(r, right_col))
        
        joined_rows = []
        left_matched = set()  # Track matched left indices for RIGHT JOIN
        right_matched = set()  # Track matched right indices for LEFT JOIN
        
        # Merge phase
        i = 0
        j = 0
        while i < len(left_sorted) and j < len(right_sorted):
            left_val = left_sorted[i].get(left_col)
            right_val = right_sorted[j].get(right_col)
            
            # Skip None values (NULL != NULL in SQL)
            if left_val is None:
                i += 1
                continue
            if right_val is None:
                j += 1
                continue
            
            if left_val == right_val:
                # Found matching values — collect all rows with this key from both sides
                # Collect all left rows with this key
                left_group_start = i
                while i < len(left_sorted) and left_sorted[i].get(left_col) == left_val:
                    i += 1
                left_group = left_sorted[left_group_start:i]
                
                # Collect all right rows with this key
                right_group_start = j
                while j < len(right_sorted) and right_sorted[j].get(right_col) == right_val:
                    j += 1
                right_group = right_sorted[right_group_start:j]
                
                # Cross-product of matching groups
                for left_row in left_group:
                    left_matched.add(id(left_row))
                    for right_row in right_group:
                        right_matched.add(id(right_row))
                        joined_row = {
                            **{f"{main_table}.{k}": v for k, v in left_row.items()},
                            **{f"{join_table}.{k}": v for k, v in right_row.items()}
                        }
                        self._append_join_row(joined_rows, joined_row)
            elif left_val < right_val:
                i += 1
            else:
                j += 1
        
        # Handle LEFT JOIN: add unmatched left rows with NULL right columns
        if join_type == 'left':
            right_cols = self._schema_columns(current_state, join_table)
            for left_row in left_sorted:
                if id(left_row) not in left_matched:
                    joined_row = {
                        **{f"{main_table}.{k}": v for k, v in left_row.items()},
                        **{f"{join_table}.{k}": None for k in right_cols}
                    }
                    self._append_join_row(joined_rows, joined_row)
        
        # Handle RIGHT JOIN: add unmatched right rows with NULL left columns
        if join_type == 'right':
            left_cols = self._schema_columns(current_state, main_table)
            for right_row in right_sorted:
                if id(right_row) not in right_matched:
                    joined_row = {
                        **{f"{main_table}.{k}": None for k in left_cols},
                        **{f"{join_table}.{k}": v for k, v in right_row.items()}
                    }
                    self._append_join_row(joined_rows, joined_row)
        
        logger.debug(f"Sort-merge join completed: {len(joined_rows)} result rows")
        return joined_rows

    def _execute_index_nested_loop_join(self, main_table: str, main_rows: List[dict],
                                         join_plan, current_state: dict) -> List[dict]:
        """
        Execute an index-nested-loop join between two tables.
        
        Uses an existing index on the join column of one table to look up matching rows
        in O(1) per probe, instead of scanning the entire inner table.
        Complexity: O(n) where n is the size of the outer (non-indexed) table.
        
        Args:
            main_table: Main table name
            main_rows: Rows from main table  
            join_plan: JoinPlan with join details (including index_side and index_name)
            current_state: Current database state
            
        Returns:
            List of joined row dictionaries
        """
        join_table = join_plan.join_table
        join_type = join_plan.join_type
        left_col = join_plan.join_column_left
        right_col = join_plan.join_column_right
        index_side = join_plan.index_side
        
        if join_table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Join table {join_table} does not exist")
        
        join_rows = current_state['tables'][join_table]['rows']
        indexes = current_state.get('indexes', {})
        
        joined_rows = []
        
        if index_side == 'right':
            # Index on right (join) table — scan left, probe index on right
            index_data = indexes.get(join_table, {}).get(right_col, {})
            outer_rows = main_rows
            outer_col = left_col
            inner_rows = join_rows
            outer_table_name = main_table
            inner_table_name = join_table
            matched_outer = set()
            matched_inner_indices = set()
            
            for idx, outer_row in enumerate(outer_rows):
                key = outer_row.get(outer_col)
                if key is None:
                    continue
                
                # Use index to find matching rows
                matching_indices = index_data.get(key, [])
                if matching_indices:
                    matched_outer.add(idx)
                    for inner_idx in matching_indices:
                        if inner_idx < len(inner_rows):
                            matched_inner_indices.add(inner_idx)
                            inner_row = inner_rows[inner_idx]
                            joined_row = {
                                **{f"{main_table}.{k}": v for k, v in outer_row.items()},
                                **{f"{join_table}.{k}": v for k, v in inner_row.items()}
                            }
                            self._append_join_row(joined_rows, joined_row)
            
            # Handle LEFT JOIN: unmatched outer (left) rows
            if join_type == 'left':
                inner_cols = self._schema_columns(current_state, join_table)
                for idx, outer_row in enumerate(outer_rows):
                    if idx not in matched_outer:
                        joined_row = {
                            **{f"{main_table}.{k}": v for k, v in outer_row.items()},
                            **{f"{join_table}.{k}": None for k in inner_cols}
                        }
                        self._append_join_row(joined_rows, joined_row)
            
            # Handle RIGHT JOIN: unmatched inner (right) rows
            if join_type == 'right':
                outer_cols = self._schema_columns(current_state, main_table)
                for idx, inner_row in enumerate(inner_rows):
                    if idx not in matched_inner_indices:
                        joined_row = {
                            **{f"{main_table}.{k}": None for k in outer_cols},
                            **{f"{join_table}.{k}": v for k, v in inner_row.items()}
                        }
                        self._append_join_row(joined_rows, joined_row)
        
        else:
            # Index on left (main) table — scan right, probe index on left
            index_data = indexes.get(main_table, {}).get(left_col, {})
            outer_rows = join_rows  # scan the join table
            outer_col = right_col
            inner_rows = main_rows
            matched_outer = set()
            matched_inner_indices = set()
            
            for idx, outer_row in enumerate(outer_rows):
                key = outer_row.get(outer_col)
                if key is None:
                    continue
                
                # Use index to find matching rows in main table
                matching_indices = index_data.get(key, [])
                if matching_indices:
                    matched_outer.add(idx)
                    for inner_idx in matching_indices:
                        if inner_idx < len(inner_rows):
                            matched_inner_indices.add(inner_idx)
                            inner_row = inner_rows[inner_idx]
                            joined_row = {
                                **{f"{main_table}.{k}": v for k, v in inner_row.items()},
                                **{f"{join_table}.{k}": v for k, v in outer_row.items()}
                            }
                            self._append_join_row(joined_rows, joined_row)
            
            # Handle LEFT JOIN: unmatched left (main/inner) rows
            if join_type == 'left':
                right_cols = self._schema_columns(current_state, join_table)
                for idx, inner_row in enumerate(inner_rows):
                    if idx not in matched_inner_indices:
                        joined_row = {
                            **{f"{main_table}.{k}": v for k, v in inner_row.items()},
                            **{f"{join_table}.{k}": None for k in right_cols}
                        }
                        self._append_join_row(joined_rows, joined_row)
            
            # Handle RIGHT JOIN: unmatched right (join/outer) rows
            if join_type == 'right':
                left_cols = self._schema_columns(current_state, main_table)
                for idx, outer_row in enumerate(outer_rows):
                    if idx not in matched_outer:
                        joined_row = {
                            **{f"{main_table}.{k}": None for k in left_cols},
                            **{f"{join_table}.{k}": v for k, v in outer_row.items()}
                        }
                        self._append_join_row(joined_rows, joined_row)
        
        logger.debug(f"Index nested loop join completed: {len(joined_rows)} result rows "
                    f"(index on {index_side}: {join_plan.index_name})")
        return joined_rows
