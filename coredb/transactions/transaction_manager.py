"""
Transaction Manager for CoreDb.

Handles transaction lifecycle with copy-on-write optimization for isolation.
Uses delta tracking to minimize memory overhead during transactions.
"""

import copy
import logging
from typing import Optional

from ..exceptions import InvalidSQLStatementError
from ..result import TransactionResult

logger = logging.getLogger(__name__)


class TransactionManager:
    """
    Manages database transactions with nested transaction support.
    Uses copy-on-write optimization: only copies data when modified (delta tracking).
    
    This avoids the massive overhead of full deep-copy on BEGIN TRANSACTION.
    Each transaction tracks:
    - modified_tables: Tables that have been modified (lazy deep copy)
    - modified_indexes: Indexes that have been modified (lazy deep copy)
    - parent_state: Reference to parent state (no copy until modification)
    """
    
    def __init__(self, storage_engine):
        """
        Initialize transaction manager.
        
        Args:
            storage_engine: StorageEngine instance
        """
        self.storage = storage_engine
        self.transaction_stack = []  # Stack for nested transactions
    
    def begin_transaction(self) -> TransactionResult:
        """
        Start a new transaction with copy-on-write optimization.
        No data is copied until it's modified.
        
        Returns:
            TransactionResult with action='begin', success=True, and current depth
        """
        logger.debug("Starting a new transaction (copy-on-write)")
        
        # Create a transaction layer that references parent state
        # but doesn't copy it yet (copy-on-write)
        transaction_state = {
            'modified_tables': {},      # Tables modified in this transaction
            'modified_indexes': {},     # Indexes modified in this transaction
            'modified_index_names': {}, # Index names modified in this transaction
            'modified_primary_keys': {}, # Primary keys modified in this transaction
            'parent_state': self._get_parent_state()  # Reference to parent (no copy)
        }
        
        self.transaction_stack.append(transaction_state)
        depth = len(self.transaction_stack)
        logger.debug(f"Transaction stack depth: {depth}")
        
        return TransactionResult(action='begin', success=True, transaction_depth=depth)
    
    def _get_parent_state(self) -> dict:
        """
        Get reference to the parent state (no copy).
        
        Returns:
            Parent transaction state or storage state
        """
        if self.transaction_stack:
            # Return the previous transaction in the stack
            return self.transaction_stack[-1]
        else:
            # Return the storage state
            return {
                'tables': self.storage.tables,
                'indexes': self.storage.indexes,
                'index_names': self.storage.index_names,
                'primary_keys': self.storage.primary_keys
            }
    
    def commit_transaction(self) -> TransactionResult:
        """
        Commit the current transaction.
        Merges modifications into parent transaction or storage.
        
        Returns:
            TransactionResult with action='commit', success=True, and depth after commit
        
        Raises:
            InvalidSQLStatementError: If no transaction is in progress
        """
        if not self.transaction_stack:
            raise InvalidSQLStatementError("No transaction in progress")

        current_state = self.transaction_stack.pop()
        
        if len(self.transaction_stack) == 0:
            # Outermost transaction - apply changes to storage and save
            self._apply_modifications_to_storage(current_state)
            self.storage.save()
            logger.debug("Outermost transaction committed and saved to disk")
        else:
            # Nested transaction - merge modifications into parent
            parent_state = self.transaction_stack[-1]
            self._merge_modifications(current_state, parent_state)
            logger.debug("Nested transaction committed and merged into parent")
        
        depth = len(self.transaction_stack)
        return TransactionResult(action='commit', success=True, transaction_depth=depth)
    
    def _apply_modifications_to_storage(self, txn_state: dict):
        """
        Apply transaction modifications to storage.
        
        Args:
            txn_state: Transaction state with modifications
        """
        # Apply modified tables
        for table_name, table_data in txn_state.get('modified_tables', {}).items():
            if table_data.get('__deleted__', False):
                # Table was deleted - remove from storage
                self.storage.tables.pop(table_name, None)
            else:
                # Table was added or modified
                self.storage.tables[table_name] = table_data
        
        # Apply modified indexes
        for table_name, table_indexes in txn_state.get('modified_indexes', {}).items():
            if not table_indexes:
                # Empty dict means indexes were deleted
                self.storage.indexes.pop(table_name, None)
            else:
                if table_name not in self.storage.indexes:
                    self.storage.indexes[table_name] = {}
                for column_name, index_data in table_indexes.items():
                    self.storage.indexes[table_name][column_name] = index_data
        
        # Apply modified index names
        for index_name, index_info in txn_state.get('modified_index_names', {}).items():
            if index_info is None:
                # Index was dropped
                self.storage.index_names.pop(index_name, None)
            else:
                self.storage.index_names[index_name] = index_info
        
        # Apply modified primary keys
        for table_name, pk_column in txn_state.get('modified_primary_keys', {}).items():
            if pk_column is None:
                # Primary key was removed (table dropped)
                self.storage.primary_keys.pop(table_name, None)
            else:
                self.storage.primary_keys[table_name] = pk_column
    
    def _merge_modifications(self, child_state: dict, parent_state: dict):
        """
        Merge child transaction modifications into parent transaction.
        
        Args:
            child_state: Child transaction state
            parent_state: Parent transaction state
        """
        # Merge modified tables (deep copy to parent's modified set)
        for table_name, table_data in child_state.get('modified_tables', {}).items():
            parent_state['modified_tables'][table_name] = copy.deepcopy(table_data)
        
        # Merge modified indexes
        for table_name, table_indexes in child_state.get('modified_indexes', {}).items():
            if not table_indexes:
                # Empty dict means indexes were deleted
                parent_state['modified_indexes'][table_name] = {}
            else:
                if table_name not in parent_state['modified_indexes']:
                    parent_state['modified_indexes'][table_name] = {}
                for column_name, index_data in table_indexes.items():
                    parent_state['modified_indexes'][table_name][column_name] = copy.deepcopy(index_data)
        
        # Merge modified index names
        for index_name, index_info in child_state.get('modified_index_names', {}).items():
            parent_state['modified_index_names'][index_name] = index_info
        
        # Merge modified primary keys
        for table_name, pk_column in child_state.get('modified_primary_keys', {}).items():
            parent_state['modified_primary_keys'][table_name] = pk_column
    
    def rollback_transaction(self) -> TransactionResult:
        """
        Rollback the current transaction.
        Discards all changes made in the current transaction level.
        
        Returns:
            TransactionResult with action='rollback', success=True, and depth after rollback
        
        Raises:
            InvalidSQLStatementError: If no transaction is in progress
        """
        if not self.transaction_stack:
            raise InvalidSQLStatementError("No transaction in progress")
        
        # Simply discard the topmost transaction state (and all its modifications)
        self.transaction_stack.pop()
        depth = len(self.transaction_stack)
        logger.debug(f"Transaction rolled back, stack depth: {depth}")
        
        return TransactionResult(action='rollback', success=True, transaction_depth=depth)
    
    def get_current_state(self) -> dict:
        """
        Get the current working state (transaction or storage).
        
        For transactions: Returns a proxy state that will trigger copy-on-write
        when modifications are made.
        
        For non-transactions: Returns storage state directly.
        
        Returns:
            Dictionary containing current tables, indexes, index_names, and primary_keys
        """
        if self.transaction_stack:
            # Return a state proxy that uses copy-on-write
            return self._create_state_proxy()
        else:
            # Not in transaction - return storage state directly
            return self.storage.get_state()
    
    def _create_state_proxy(self) -> dict:
        """
        Create a state proxy that provides a merged view WITHOUT copying.
        Copy-on-write happens only when data is actually modified.
        
        Returns:
            State dictionary with merged view (references, not copies)
        """
        current_txn = self.transaction_stack[-1]
        
        # Create a complete merged view of tables (using references)
        tables_proxy = {}
        indexes_proxy = {}
        index_names_proxy = {}
        primary_keys_proxy = {}
        
        # Build merged view of all tables (from storage + all transaction layers)
        all_table_names = set(self.storage.tables.keys())
        for txn in self.transaction_stack:
            all_table_names.update(txn.get('modified_tables', {}).keys())
        
        for table_name in all_table_names:
            # Get the most recent version of this table (returns reference, not copy)
            table_data = self._get_table_reference_from_stack(table_name)
            # Skip deleted tables (marked with __deleted__)
            if table_data is not None and not table_data.get('__deleted__', False):
                tables_proxy[table_name] = table_data
        
        # Build merged view of indexes (using references)
        all_index_tables = set()
        if self.storage.indexes:
            all_index_tables.update(self.storage.indexes.keys())
        for txn in self.transaction_stack:
            all_index_tables.update(txn.get('modified_indexes', {}).keys())
        
        for table_name in all_index_tables:
            table_indexes = self._get_index_reference_from_stack(table_name)
            if table_indexes:
                indexes_proxy[table_name] = table_indexes
        
        # Build merged view of index names
        if self.storage.index_names:
            index_names_proxy.update(self.storage.index_names)
        for txn in self.transaction_stack:
            for idx_name, idx_info in txn.get('modified_index_names', {}).items():
                if idx_info is None:
                    index_names_proxy.pop(idx_name, None)
                else:
                    index_names_proxy[idx_name] = idx_info
        
        # Build merged view of primary keys
        if self.storage.primary_keys:
            primary_keys_proxy.update(self.storage.primary_keys)
        for txn in self.transaction_stack:
            for table_name, pk_col in txn.get('modified_primary_keys', {}).items():
                if pk_col is None:
                    primary_keys_proxy.pop(table_name, None)
                else:
                    primary_keys_proxy[table_name] = pk_col
        
        return {
            'tables': tables_proxy,
            'indexes': indexes_proxy,
            'index_names': index_names_proxy,
            'primary_keys': primary_keys_proxy
        }
    
    def _get_table_reference_from_stack(self, table_name: str):
        """
        Get a reference to the most recent version of a table.
        
        For transactions: Returns a copy (copy-on-first-access) to prevent
        accidental modification of parent transaction or storage.
        
        For non-transactions: Returns direct storage reference.
        
        Args:
            table_name: Name of the table
            
        Returns:
            Table data (copy for transactions, reference otherwise)
        """
        if not self.transaction_stack:
            # No transaction - return storage reference directly
            return self.storage.tables.get(table_name)
        
        current_txn = self.transaction_stack[-1]
        
        # Check if already copied/modified in current transaction
        if table_name in current_txn['modified_tables']:
            return current_txn['modified_tables'][table_name]
        
        # Not yet accessed in this transaction - need to copy on first access
        # Search backwards through transaction stack for most recent version
        source_table = None
        for i in range(len(self.transaction_stack) - 2, -1, -1):
            txn = self.transaction_stack[i]
            if table_name in txn.get('modified_tables', {}):
                source_table = txn['modified_tables'][table_name]
                break
        
        # If not found in any parent transaction, get from storage
        if source_table is None:
            source_table = self.storage.tables.get(table_name)
        
        if source_table is None:
            return None
        
        # Copy on first access to prevent modifying parent/storage
        table_copy = copy.deepcopy(source_table)
        current_txn['modified_tables'][table_name] = table_copy
        logger.debug(f"Copy-on-first-access: Copied table '{table_name}' (transaction access)")
        return table_copy
    
    def _get_index_reference_from_stack(self, table_name: str) -> dict:
        """
        Get a reference to the most recent version of indexes for a table.
        
        For transactions: Returns a copy (copy-on-first-access).
        For non-transactions: Returns direct storage reference.
        
        Args:
            table_name: Name of the table
            
        Returns:
            Dictionary of indexes for the table
        """
        if not self.transaction_stack:
            # No transaction - return storage reference directly
            if table_name in self.storage.indexes:
                return self.storage.indexes[table_name]
            return {}
        
        current_txn = self.transaction_stack[-1]
        
        # Check if already copied/modified in current transaction
        if table_name in current_txn.get('modified_indexes', {}):
            return current_txn['modified_indexes'][table_name]
        
        # Not yet accessed - copy on first access
        source_indexes = None
        for i in range(len(self.transaction_stack) - 2, -1, -1):
            txn = self.transaction_stack[i]
            if table_name in txn.get('modified_indexes', {}):
                source_indexes = txn['modified_indexes'][table_name]
                break
        
        # If not found in any parent transaction, get from storage
        if source_indexes is None and table_name in self.storage.indexes:
            source_indexes = self.storage.indexes[table_name]
        
        if source_indexes:
            # Copy on first access
            indexes_copy = copy.deepcopy(source_indexes)
            current_txn['modified_indexes'][table_name] = indexes_copy
            logger.debug(f"Copy-on-first-access: Copied indexes for '{table_name}'")
            return indexes_copy
        
        return {}
    
    def is_in_transaction(self) -> bool:
        """
        Check if currently in a transaction.
        
        Returns:
            True if in transaction, False otherwise
        """
        return len(self.transaction_stack) > 0
    
    # Helper methods for DDL operations (CREATE/DROP TABLE)
    
    def add_table(self, table_name: str, table_schema: dict):
        """
        Add a new table to the current state (handles transactions).
        
        Args:
            table_name: Name of the table
            table_schema: Table schema dictionary
        """
        if self.transaction_stack:
            current_txn = self.transaction_stack[-1]
            current_txn['modified_tables'][table_name] = table_schema
        else:
            self.storage.tables[table_name] = table_schema
    
    def remove_table(self, table_name: str):
        """
        Remove a table from the current state (handles transactions).
        
        Args:
            table_name: Name of the table
        """
        if self.transaction_stack:
            current_txn = self.transaction_stack[-1]
            # Mark table as deleted by adding it to modified_tables with None
            # Or better: we can use a special marker or just not include it
            # For simplicity, let's add an empty dict that signals deletion
            # Actually, let's just ensure it's not in the view
            # We need to track deletions explicitly
            
            # Add a deletion marker
            current_txn['modified_tables'][table_name] = {'__deleted__': True}
        else:
            if table_name in self.storage.tables:
                del self.storage.tables[table_name]
    
    def add_index_to_table(self, table_name: str, column_name: str, index_data: dict):
        """
        Add an index to a table (handles transactions).
        
        Args:
            table_name: Name of the table
            column_name: Name of the column
            index_data: Index data dictionary
        """
        if self.transaction_stack:
            current_txn = self.transaction_stack[-1]
            if table_name not in current_txn['modified_indexes']:
                current_txn['modified_indexes'][table_name] = {}
            current_txn['modified_indexes'][table_name][column_name] = index_data
        else:
            if table_name not in self.storage.indexes:
                self.storage.indexes[table_name] = {}
            self.storage.indexes[table_name][column_name] = index_data
    
    def add_index_name(self, index_name: str, table_name: str, column_name: str):
        """
        Register an index name (handles transactions).
        
        Args:
            index_name: Name of the index
            table_name: Name of the table
            column_name: Name of the column
        """
        if self.transaction_stack:
            current_txn = self.transaction_stack[-1]
            current_txn['modified_index_names'][index_name] = (table_name, column_name)
        else:
            self.storage.index_names[index_name] = (table_name, column_name)
    
    def add_primary_key(self, table_name: str, column_name: str):
        """
        Set a primary key for a table (handles transactions).
        
        Args:
            table_name: Name of the table
            column_name: Name of the primary key column
        """
        if self.transaction_stack:
            current_txn = self.transaction_stack[-1]
            current_txn['modified_primary_keys'][table_name] = column_name
        else:
            self.storage.primary_keys[table_name] = column_name

