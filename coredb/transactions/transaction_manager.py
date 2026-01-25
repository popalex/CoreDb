"""
Transaction Manager for CoreDb.

Handles transaction lifecycle with copy-on-write snapshots for isolation.
"""

import copy
import logging

from ..exceptions import InvalidSQLStatementError

logger = logging.getLogger(__name__)


class TransactionManager:
    """
    Manages database transactions with nested transaction support.
    Uses copy-on-write snapshots for isolation.
    """
    
    def __init__(self, storage_engine):
        """
        Initialize transaction manager.
        
        Args:
            storage_engine: StorageEngine instance
        """
        self.storage = storage_engine
        self.transaction_stack = []  # Stack for nested transactions
    
    def begin_transaction(self):
        """
        Start a new transaction.
        Creates a snapshot of the current state.
        """
        logger.debug("Starting a new transaction")
        
        # Save the current database state to a new transaction layer
        if self.transaction_stack:
            # Nested transaction - copy from parent transaction
            parent_state = self.transaction_stack[-1]
            transaction_state = {
                'tables': copy.deepcopy(parent_state['tables']),
                'indexes': copy.deepcopy(parent_state['indexes']),
                'index_names': copy.deepcopy(parent_state['index_names']),
                'primary_keys': copy.deepcopy(parent_state['primary_keys'])
            }
        else:
            # First transaction - copy from main storage
            transaction_state = {
                'tables': copy.deepcopy(self.storage.tables),
                'indexes': copy.deepcopy(self.storage.indexes),
                'index_names': copy.deepcopy(self.storage.index_names),
                'primary_keys': copy.deepcopy(self.storage.primary_keys)
            }
        
        self.transaction_stack.append(transaction_state)
        logger.debug(f"Transaction stack depth: {len(self.transaction_stack)}")
    
    def commit_transaction(self):
        """
        Commit the current transaction.
        If nested, merge changes into the parent transaction.
        If outermost, apply changes to storage and save to disk.
        
        Raises:
            InvalidSQLStatementError: If no transaction is in progress
        """
        if not self.transaction_stack:
            raise InvalidSQLStatementError("No transaction in progress")

        if len(self.transaction_stack) == 1:
            # Outermost transaction - apply changes to storage and save
            state = self.transaction_stack.pop()
            self.storage.tables = state['tables']
            self.storage.indexes = state['indexes']
            self.storage.index_names = state['index_names']
            self.storage.primary_keys = state['primary_keys']
            self.storage.save()
            logger.debug("Outermost transaction committed and saved to disk")
        else:
            # Nested transaction - merge into parent
            state = self.transaction_stack.pop()
            parent_state = self.transaction_stack[-1]
            
            # Merge tables
            parent_state['tables'] = copy.deepcopy(state['tables'])
            
            # Merge indexes
            parent_state['indexes'] = copy.deepcopy(state['indexes'])
            
            # Merge index names
            parent_state['index_names'] = copy.deepcopy(state['index_names'])
            
            # Merge primary keys
            parent_state['primary_keys'] = copy.deepcopy(state['primary_keys'])
            
            logger.debug("Nested transaction committed and merged into parent")
    
    def rollback_transaction(self):
        """
        Rollback the current transaction.
        Discards all changes made in the current transaction level.
        
        Raises:
            InvalidSQLStatementError: If no transaction is in progress
        """
        if not self.transaction_stack:
            raise InvalidSQLStatementError("No transaction in progress")
        
        # Simply discard the topmost transaction state
        self.transaction_stack.pop()
        logger.debug(f"Transaction rolled back, stack depth: {len(self.transaction_stack)}")
    
    def get_current_state(self) -> dict:
        """
        Get the current working state (transaction or storage).
        
        Returns:
            Dictionary containing current tables, indexes, index_names, and primary_keys
        """
        if self.transaction_stack:
            return self.transaction_stack[-1]
        else:
            return self.storage.get_state()
    
    def is_in_transaction(self) -> bool:
        """
        Check if currently in a transaction.
        
        Returns:
            True if in transaction, False otherwise
        """
        return len(self.transaction_stack) > 0
