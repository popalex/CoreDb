"""
Base Executor for CoreDb.

Provides common functionality for all SQL executors.
"""

import logging
from abc import ABC

logger = logging.getLogger(__name__)


class BaseExecutor(ABC):
    """
    Abstract base class for SQL executors.
    Provides common utilities for transaction-aware operations.
    """
    
    def __init__(self, storage_engine, transaction_manager):
        """
        Initialize base executor.
        
        Args:
            storage_engine: StorageEngine instance
            transaction_manager: TransactionManager instance
        """
        self.storage = storage_engine
        self.transactions = transaction_manager
    
    def get_current_state(self) -> dict:
        """
        Get the current working state (transaction or storage).
        
        During transactions, tables/indexes are lazy proxies that return
        read-only references. Use get_table_for_write() for mutations.
        
        Returns:
            Dictionary containing current tables, indexes, index_names, and primary_keys
        """
        return self.transactions.get_current_state()
    
    def get_table_for_write(self, table_name: str) -> dict:
        """
        Get a table deep-copied for mutation (INSERT/UPDATE/DELETE).
        
        During transactions, this triggers a copy-on-write for the specific table.
        Outside transactions, returns the storage table directly.
        
        Args:
            table_name: Name of the table
            
        Returns:
            Table data dict that is safe to mutate
        """
        return self.transactions.get_table_for_write(table_name)
    
    def get_indexes_for_write(self, table_name: str) -> dict:
        """
        Get indexes for a table, deep-copied for mutation.
        
        Args:
            table_name: Name of the table
            
        Returns:
            Indexes dict for the table, safe to mutate
        """
        return self.transactions.get_indexes_for_write(table_name)
    
    def save_if_not_in_transaction(self):
        """
        Save to storage if not currently in a transaction.
        """
        if not self.transactions.is_in_transaction():
            self.storage.save()
