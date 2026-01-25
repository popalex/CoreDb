"""
Query Executor for CoreDb.

Handles SELECT queries with support for joins, filtering, ordering, and pagination.
"""

import logging
from typing import List, Optional, Tuple

from ..exceptions import InvalidSQLStatementError
from ..result import QueryResult
from .base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class QueryExecutor(BaseExecutor):
    """
    Executes SELECT queries with advanced features.
    """
    
    def __init__(self, storage_engine, transaction_manager, type_system, where_evaluator_class):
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
    
    def select(self, table: str, columns: List, join_type: Optional[str] = None, 
              join_table: Optional[str] = None, join_condition: Optional[str] = None, 
              where: Optional[str] = None, order_by: Optional[str] = None, 
              order_direction: str = 'ASC', limit: Optional[int] = None, 
              offset: Optional[int] = None) -> QueryResult:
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
            
        Returns:
            QueryResult object containing selected column values
        """
        logger.debug(f"Selecting columns {columns} from table {table}")

        current_state = self.get_current_state()

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # If no columns specified or '*', use all columns
        if columns is None or (len(columns) == 1 and columns[0] == '*'):
            columns = [col['name'] for col in current_state['tables'][table]['columns']]

        result = []

        # Get the rows from the current transaction or the main table
        rows = current_state['tables'][table]['rows']

        if join_table:
            joined_rows = self._execute_join(
                table, rows, join_table, join_type, join_condition, current_state
            )
        else:
            # If no join table, then the joined rows are the same as the main table
            joined_rows = rows

        # Apply WHERE clause filtering
        if where:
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

        # Special case for cross joins which don't have a join condition
        if join_type == 'cross':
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
                if join_type != 'cross' and row[main_column] == join_row[join_column]:
                    joined_row = {
                        **{f"{main_table_name}.{k}": v for k, v in row.items()},
                        **{f"{join_table_name}.{k}": v for k, v in join_row.items()}
                    }
                    joined_rows.append(joined_row)
                    match_found = True
                    if join_type == 'inner':
                        break
            
            if join_type == 'left' and not match_found:
                joined_row = {
                    **{f"{main_table_name}.{k}": v for k, v in row.items()},
                    **{f"{join_table_name}.{k}": None for k in join_rows[0].keys()}
                }
                joined_rows.append(joined_row)

        # Handle right joins
        if join_type == 'right':
            for join_row in join_rows:
                match_found = False
                for row in main_rows:
                    if row[main_column] == join_row[join_column]:
                        match_found = True
                        break
                if not match_found:
                    joined_row = {
                        **{f"{main_table_name}.{k}": None for k in main_rows[0].keys()},
                        **{f"{join_table_name}.{k}": v for k, v in join_row.items()}
                    }
                    joined_rows.append(joined_row)
        
        # Handle cross joins
        if join_type == 'cross':
            for row in main_rows:
                for join_row in join_rows:
                    joined_row = {
                        **{f"{main_table_name}.{k}": v for k, v in row.items()},
                        **{f"{join_table_name}.{k}": v for k, v in join_row.items()}
                    }
                    joined_rows.append(joined_row)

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
            for op in ['<=', '>=', '!=', '<>', '=', '<', '>', ' LIKE ', ' IN ', ' BETWEEN ']:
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
