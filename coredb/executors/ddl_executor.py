"""
DDL Executor for CoreDb.

Handles Data Definition Language operations (CREATE TABLE, DROP TABLE, etc.).
"""

import logging
from typing import List

from ..exceptions import InvalidSQLStatementError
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
    
    def create_table(self, table: str, columns: List):
        """
        Creates a new table in the database.

        Args:
            table: The name of the table
            columns: A list of tuples specifying column names, types, primary key status and not null status
                    Example: [("id", int, True, True, False), ("name", str, False, False, False)]
                    Format: (name, type, is_primary_key, is_not_null, is_unique)
        """
        logger.debug(f"Creating table {table} with columns {columns}")

        current_state = self.get_current_state()

        if table in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} already exists")

        # Add the table schema to the current state
        current_state['tables'][table] = {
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

        # Initialize primary keys
        for col, _, isPK, _, _ in columns:
            if isPK:
                self.index_manager.create_primary_key(table, col, current_state)

        # Initialize unique indexes for unique columns
        for col, _, _, _, isUnique in columns:
            if isUnique:
                self.index_manager.create_index(table, col, current_state, f"{table}_{col}_unique_idx")

        logger.debug(f"Table {table} created with schema: {current_state['tables'][table]}")

        self.save_if_not_in_transaction()
    
    def drop_table(self, table: str, _=None):
        """
        Drops the specified table and all its associated data and indexes.

        Args:
            table: The name of the table to drop
        """
        logger.debug(f"Dropping table {table}")

        current_state = self.get_current_state()

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # Remove the table and its associated indexes
        del current_state['tables'][table]
        if table in current_state['indexes']:
            del current_state['indexes'][table]
        
        # Remove primary key if exists
        if table in current_state.get('primary_keys', {}):
            del current_state['primary_keys'][table]

        self.save_if_not_in_transaction()
