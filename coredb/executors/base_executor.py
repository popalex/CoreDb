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
        
        Returns:
            Dictionary containing current tables, indexes, index_names, and primary_keys
        """
        return self.transactions.get_current_state()
    
    def save_if_not_in_transaction(self):
        """
        Save to storage if not currently in a transaction.
        """
        if not self.transactions.is_in_transaction():
            self.storage.save()
