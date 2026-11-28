"""
DDL Executor for CoreDb.

Handles Data Definition Language operations (CREATE TABLE, DROP TABLE, etc.).
"""

import logging
from typing import List

from ..exceptions import InvalidSQLStatementError
from ..result import CreateTableResult, DropTableResult
from .base_executor import BaseExecutor

logger = logging.getLogger(__name__)


class DDLExecutor(BaseExecutor):
    """
    Executes DDL (Data Definition Language) operations.
    """
    
    def __init__(self, storage_engine, transaction_manager, index_manager):
        """
        Initialize DDL executor.
        
        Args:
            storage_engine: StorageEngine instance
            transaction_manager: TransactionManager instance
            index_manager: IndexManager instance
        """
        super().__init__(storage_engine, transaction_manager)
        self.index_manager = index_manager
    
    def create_table(
        self,
        table: str,
        columns: List,
        if_not_exists: bool = False,
    ) -> CreateTableResult:
        """Create a table atomically."""
        if table in self._get_current_state()['tables']:
            if if_not_exists:
                return CreateTableResult(
                    table_name=table,
                    columns_created=0,
                    created=False,
                )
            raise InvalidSQLStatementError(f"Table {table} already exists")
        with self.transactions.statement_transaction():
            return self._create_table(table, columns)

    def _create_table(self, table: str, columns: List) -> CreateTableResult:
        """
        Creates a new table in the database.

        Args:
            table: The name of the table
            columns: A list of tuples specifying column names, types, primary key status and not null status
                    Example: [("id", int, True, True, False), ("name", str, False, False, False)]
                    Format: (name, type, is_primary_key, is_not_null, is_unique)
                    
        Returns:
            CreateTableResult with table name and column count
        """
        logger.debug(f"Creating table {table} with columns {columns}")

        current_state = self._get_current_state()

        if table in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} already exists")

        # Create table schema
        table_schema = {
            'columns': [
                {
                    'name': name,
                    'type': type.__name__,
                    'primary_key': isPK,
                    'not_null': isNull,
                    'unique': isUnique
                }
                for name, type, isPK, isNull, isUnique in columns
            ],
            'rows': [],
            'primary_keys': []
        }
        
        # Add the table using transaction-aware method
        self.transactions.add_table(table, table_schema)
        
        # Refresh current state to get the new table
        current_state = self._get_current_state()

        # Initialize primary keys
        for col, _, isPK, _, _ in columns:
            if isPK:
                self.index_manager.create_primary_key(table, col, current_state)

        # Initialize unique indexes for unique columns
        for col, _, _, _, isUnique in columns:
            if isUnique:
                self.index_manager.create_index(table, col, current_state, f"{table}_{col}_unique_idx")

        logger.debug(f"Table {table} created")

        return CreateTableResult(table_name=table, columns_created=len(columns))
    
    def drop_table(
        self,
        table: str,
        _=None,
        if_exists: bool = False,
    ) -> DropTableResult:
        """Drop a table atomically."""
        if table not in self._get_current_state()['tables']:
            if if_exists:
                return DropTableResult(table_name=table, dropped=False)
            raise InvalidSQLStatementError(f"Table {table} does not exist")
        with self.transactions.statement_transaction():
            return self._drop_table(table, _)

    def _drop_table(self, table: str, _=None) -> DropTableResult:
        """
        Drops the specified table and all its associated data and indexes.

        Args:
            table: The name of the table to drop
            
        Returns:
            DropTableResult with table name
        """
        logger.debug(f"Dropping table {table}")

        current_state = self._get_current_state()

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # Remove the table using transaction-aware method
        self.transactions.remove_table(table)
        
        # Remove associated indexes and their names
        if table in current_state['indexes']:
            if self.transactions.is_in_transaction():
                current_txn = self.transactions._transaction_stack[-1]
                # Mark indexes as deleted
                current_txn['modified_indexes'][table] = {}
                # Mark associated index names as deleted
                for idx_name, (tbl, _col) in list(current_state.get('index_names', {}).items()):
                    if tbl == table:
                        current_txn['modified_index_names'][idx_name] = None
            else:
                # Remove index names pointing to this table
                for idx_name, (tbl, _col) in list(self.storage._index_names.items()):
                    if tbl == table:
                        del self.storage._index_names[idx_name]
                del self.storage._indexes[table]
        
        # Remove primary key if exists
        if table in current_state.get('primary_keys', {}):
            if self.transactions.is_in_transaction():
                current_txn = self.transactions._transaction_stack[-1]
                current_txn['modified_primary_keys'][table] = None
            else:
                del self.storage._primary_keys[table]

        return DropTableResult(table_name=table)
