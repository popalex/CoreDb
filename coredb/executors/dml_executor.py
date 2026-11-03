"""
DML Executor for CoreDb.

Handles Data Manipulation Language operations (INSERT, UPDATE, DELETE).
Supports query plan execution for optimized performance.
"""

import logging
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from ..config import DEFAULT_DML_MAX_BATCH_SIZE
from ..exceptions import InvalidSQLStatementError
from ..sql_diagnostics import sql_fingerprint
from ..result import InsertResult, UpdateResult, DeleteResult
from .base_executor import BaseExecutor

if TYPE_CHECKING:
    from ..query_plan import InsertPlan, UpdatePlan, DeletePlan

logger = logging.getLogger(__name__)


class DMLExecutor(BaseExecutor):
    """
    Executes DML (Data Manipulation Language) operations.
    """
    
    def __init__(self, storage_engine, transaction_manager, index_manager, 
                 type_system, constraint_validator, where_evaluator_class, 
                 max_batch_size: int = DEFAULT_DML_MAX_BATCH_SIZE, log_values: bool = False):
        """
        Initialize DML executor.
        
        Args:
            storage_engine: StorageEngine instance
            transaction_manager: TransactionManager instance
            index_manager: IndexManager instance
            type_system: TypeSystem instance
            constraint_validator: ConstraintValidator instance
            where_evaluator_class: WhereClauseEvaluator class (not instance)
            max_batch_size: Maximum batch insert size
            log_values: Whether to log values during insert operations
        """
        super().__init__(storage_engine, transaction_manager)
        self.index_manager = index_manager
        self.type_system = type_system
        self.constraint_validator = constraint_validator
        self.where_evaluator_class = where_evaluator_class
        self.max_batch_size = max_batch_size
        self.log_values = log_values

    def _find_primary_key_insert_position(self, rows: List[dict], pk_column: str, pk_value) -> int:
        """Find the insertion point that preserves primary key sort order."""
        for index, row in enumerate(rows):
            if row[pk_column] > pk_value:
                return index
        return len(rows)

    def _relocate_row_for_primary_key(
        self,
        rows: List[dict],
        row: dict,
        old_row_index: int,
        pk_column: str,
    ) -> int:
        """Move an updated row to its new primary-key-sorted position."""
        del rows[old_row_index]
        new_row_index = self._find_primary_key_insert_position(rows, pk_column, row[pk_column])
        rows.insert(new_row_index, row)
        return new_row_index
    
    def insert(self, table: str, columns: List, values: List, 
              plan: Optional['InsertPlan'] = None) -> InsertResult:
        """
        Insert multiple rows into a table (batch insert).
        
        Args:
            table: Table name
            columns: List of column names
            values: List of value lists (each inner list is one row)
            
        Returns:
            InsertResult with rows_affected count
        """
        logger.debug(f"Inserting values into table {table}")

        if self.log_values:
            logger.debug(f"Values: {values}")

        if len(values) > self.max_batch_size:
            raise InvalidSQLStatementError(
                f"Batch insert exceeds the maximum limit of {self.max_batch_size} rows"
            )

        with self.transactions.statement_transaction():
            for value in values:
                self._insert_row(table, columns, value, save=False)
            self.constraint_validator.validate_table(table, self._get_current_state())
        
        return InsertResult(rows_affected=len(values))
    
    def insert_row(self, table: str, columns: List = None, values: Optional[List] = None,
                   save: bool = True):
        """Insert one row atomically."""
        row_values = [] if values is None else values
        if not save:
            # Backward-compatible low-level staging behavior.  Normal SQL and
            # batch paths use the private helper inside statement_transaction.
            return self._insert_row(table, columns, row_values, save=False)
        with self.transactions.statement_transaction():
            self._insert_row(table, columns, row_values, save=False)
            self.constraint_validator.validate_table(table, self._get_current_state())

    def _insert_row(self, table: str, columns: List = None,
                    values: Optional[List] = None, save: bool = True):
        """
        Insert a row into the specified table with proper type casting and constraint validation.
        
        Args:
            table: Table name
            columns: List of column names (if None, uses all columns in order)
            values: List of values to insert
            save: Whether to persist changes to disk
        """
        values = [] if values is None else values
        current_state = self._get_current_state()

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # Read metadata from current state (zero-copy read reference)
        table_meta = current_state['tables'][table]

        # If no columns specified, use all table columns in order
        if columns is None:
            columns = [col['name'] for col in table_meta['columns']]

        # Validate number of columns matches values
        if len(columns) != len(values):
            raise InvalidSQLStatementError(
                f"Column count mismatch: expected {len(columns)} values, got {len(values)}"
            )

        # Get column metadata
        column_metadata = {
            col['name']: col for col in table_meta['columns']
        }
        
        # Check for missing NOT NULL columns
        for col_def in table_meta['columns']:
            if col_def['not_null'] and col_def['name'] not in columns:
                raise InvalidSQLStatementError(
                    f"Column {col_def['name']} has NOT NULL constraint but no value provided"
                )

        # Process and validate each value
        # Persist one complete row shape. Omitted nullable columns are SQL NULL,
        # not an absent implementation detail.
        processed_row = {
            col_def['name']: None for col_def in table_meta['columns']
        }
        for col, val in zip(columns, values):
            if col not in column_metadata:
                raise InvalidSQLStatementError(f"Column {col} does not exist in table {table}")
            
            col_type = column_metadata[col]['type']
            
            # Cast value to correct type
            casted_value = self.type_system.cast_value(val, col_type, col)
            
            # Validate constraints
            self.constraint_validator.validate_constraints(
                table, col, casted_value, current_state, is_insert=True
            )
            
            processed_row[col] = casted_value
        
        # Validate primary key if exists
        if table in current_state.get('primary_keys', {}):
            pk_column = current_state['primary_keys'][table]
            if pk_column in processed_row:
                self.constraint_validator.validate_primary_key(
                    table, pk_column, processed_row[pk_column], current_state
                )

        # --- Copy-on-write: get mutable table for actual mutation ---
        writable_table = self.get_table_for_write(table)
        rows = writable_table['rows']

        has_primary_key = table in current_state.get('primary_keys', {})
        if has_primary_key:
            pk_column = current_state['primary_keys'][table]
            row_index = self._find_primary_key_insert_position(rows, pk_column, processed_row[pk_column])
            rows.insert(row_index, processed_row)
        else:
            rows.append(processed_row)
            row_index = len(rows) - 1

        # Update indexes incrementally after insertion.
        if table in current_state.get('indexes', {}):
            writable_indexes = self.get_indexes_for_write(table)
            if has_primary_key:
                self.index_manager.shift_index_positions_for_insert(writable_indexes, row_index)
            self.index_manager.add_row_to_indexes(processed_row, row_index, writable_indexes)
        
        if save:
            self.save_if_not_in_transaction()
    
    def update(self, table: str, set_clause: Dict, where_clause: Optional[str] = None,
              plan: Optional['UpdatePlan'] = None,
              where_ast: Optional[dict[str, Any]] = None) -> UpdateResult:
        """Update rows atomically."""
        with self.transactions.statement_transaction():
            return self._update(table, set_clause, where_clause, plan, where_ast)

    def _update(self, table: str, set_clause: Dict, where_clause: Optional[str] = None,
                plan: Optional['UpdatePlan'] = None,
                where_ast: Optional[dict[str, Any]] = None) -> UpdateResult:
        """
        Updates rows in the specified table with proper type casting and constraint validation.

        Args:
            table: Table name
            set_clause: Dictionary of columns and their new values
            where_clause: SQL-like WHERE clause for filtering rows (e.g., "id=5")
            
        Returns:
            UpdateResult with rows_affected and rows_matched counts
        """
        logger.debug(
            "Updating columns %s in table %s",
            list(set_clause),
            table,
        )
        if self.log_values:
            logger.debug("Update values: %s", set_clause)
        
        current_state = self._get_current_state()

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # --- Copy-on-write: get mutable table for actual mutation ---
        writable_table = self.get_table_for_write(table)
        rows = writable_table['rows']

        # Get column metadata
        column_metadata = {
            col['name']: col for col in writable_table['columns']
        }

        # Filter rows based on the WHERE clause using WhereClauseEvaluator
        if where_clause:
            evaluator = self.where_evaluator_class(
                table=table,
                get_column_metadata_fn=lambda tbl, col: self.type_system.get_column_metadata(tbl, col, current_state),
                cast_value_fn=self.type_system.cast_value
            )
            # Use pre-parsed AST and compiled patterns from plan if available
            if where_ast is not None:
                target_rows = evaluator.evaluate(
                    where_clause,
                    rows,
                    pre_parsed_ast=where_ast,
                )
            elif plan and plan.where_ast:
                target_rows = evaluator.evaluate(
                    where_clause, rows,
                    pre_parsed_ast=plan.where_ast,
                    compiled_patterns=plan.like_patterns
                )
            else:
                target_rows = evaluator.evaluate(where_clause, rows)
        else:
            # No WHERE clause means update all rows
            target_rows = list(rows)

        target_rows = list(target_rows)

        if not target_rows:
            logger.debug("No rows matched WHERE clause for update")
            return UpdateResult(rows_affected=0, rows_matched=0)

        # Process and validate new values
        processed_updates = {}
        for col, value in set_clause.items():
            if col not in column_metadata:
                raise InvalidSQLStatementError(f"Column {col} does not exist in table {table}")
            
            col_type = column_metadata[col]['type']
            
            # Cast value to correct type
            casted_value = self.type_system.cast_value(value, col_type, col)
            
            processed_updates[col] = casted_value
        
        # Validate constraints for each target row
        for row in target_rows:
            for col, new_value in processed_updates.items():
                # For constraint validation, we need to exclude the current row
                self.constraint_validator.validate_constraints(
                    table, col, new_value, current_state, 
                    is_insert=False, existing_row=row
                )
            
            # Validate primary key if being updated
            if table in current_state.get('primary_keys', {}):
                pk_column = current_state['primary_keys'][table]
                if pk_column in processed_updates:
                    new_pk_value = processed_updates[pk_column]
                    # Only validate if PK is actually changing
                    if row[pk_column] != new_pk_value:
                        self.constraint_validator.validate_primary_key(
                            table, pk_column, new_pk_value, current_state, existing_row=row
                        )
        
        writable_indexes = None
        if table in current_state.get('indexes', {}):
            writable_indexes = self.get_indexes_for_write(table)

        pk_column = current_state.get('primary_keys', {}).get(table)
        pk_updated = pk_column in processed_updates if pk_column else False
        rows_actually_changed = 0

        for row in target_rows:
            row_index = rows.index(row)
            old_values = {col: row.get(col) for col in processed_updates.keys()}
            row_changed = False
            for col, new_value in processed_updates.items():
                if row[col] != new_value:
                    row_changed = True
                row[col] = new_value

            if row_changed:
                rows_actually_changed += 1

            if not row_changed:
                continue

            if writable_indexes is not None:
                for col in processed_updates.keys():
                    if col not in writable_indexes:
                        continue
                    if old_values[col] == row[col]:
                        continue
                    self.index_manager.update_index_incremental(
                        table, col, row_index, old_values[col], row[col], writable_indexes
                    )

            if pk_updated:
                new_row_index = self._relocate_row_for_primary_key(rows, row, row_index, pk_column)
                if writable_indexes is not None:
                    self.index_manager.shift_index_positions_for_relocate(
                        writable_indexes,
                        row_index,
                        new_row_index,
                    )

        self.constraint_validator.validate_table(table, self._get_current_state())
        
        return UpdateResult(rows_affected=rows_actually_changed, rows_matched=len(target_rows))
    
    def delete(self, table: str, where_clause: Optional[str] = None,
              plan: Optional['DeletePlan'] = None,
              where_ast: Optional[dict[str, Any]] = None) -> DeleteResult:
        """Delete rows atomically."""
        with self.transactions.statement_transaction():
            return self._delete(table, where_clause, plan, where_ast)

    def _delete(self, table: str, where_clause: Optional[str] = None,
                plan: Optional['DeletePlan'] = None,
                where_ast: Optional[dict[str, Any]] = None) -> DeleteResult:
        """
        Deletes rows from the specified table.

        Args:
            table: The name of the table
            where_clause: Optional SQL-like row filter. When omitted, all rows
                are deleted.
            
        Returns:
            DeleteResult with rows_affected count
        """
        logger.debug(
            "Deleting rows from table %s [where_fingerprint=%s]",
            table,
            sql_fingerprint(where_clause or ""),
        )

        current_state = self._get_current_state()

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # --- Copy-on-write: get mutable table for actual mutation ---
        writable_table = self.get_table_for_write(table)
        rows = writable_table['rows']

        # Identify rows to delete based on the WHERE clause
        if where_clause:
            evaluator = self.where_evaluator_class(
                table=table,
                get_column_metadata_fn=lambda tbl, col: self.type_system.get_column_metadata(tbl, col, current_state),
                cast_value_fn=self.type_system.cast_value
            )
            # Use pre-parsed AST and compiled patterns from plan if available
            if where_ast is not None:
                rows_to_delete = evaluator.evaluate(
                    where_clause,
                    rows,
                    pre_parsed_ast=where_ast,
                )
            elif plan and plan.where_ast:
                rows_to_delete = evaluator.evaluate(
                    where_clause, rows,
                    pre_parsed_ast=plan.where_ast,
                    compiled_patterns=plan.like_patterns
                )
            else:
                rows_to_delete = evaluator.evaluate(where_clause, rows)
        else:
            rows_to_delete = list(rows)

        if not rows_to_delete:
            logger.debug("No rows matched WHERE clause for delete")
            return DeleteResult(rows_affected=0)

        # Track count before deletion
        rows_deleted = len(rows_to_delete)

        deleted_indices = sorted(rows.index(row) for row in rows_to_delete)

        for row_index in reversed(deleted_indices):
            del rows[row_index]

        if table in current_state.get('indexes', {}):
            writable_indexes = self.get_indexes_for_write(table)
            self.index_manager.shift_index_positions_for_delete(writable_indexes, deleted_indices)

        return DeleteResult(rows_affected=rows_deleted)
