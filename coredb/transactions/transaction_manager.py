"""
Transaction Manager for CoreDb.

Handles transaction lifecycle with True Lazy Copy-On-Write optimization.
Read operations (SELECT) access data through references — zero copy overhead.
Write operations (INSERT/UPDATE/DELETE) deep-copy only the specific table
being modified, and only on first mutation.
"""

import copy
import logging
import os
import threading
from contextlib import contextmanager
from typing import Iterator
from typing import Optional

from ..exceptions import (DatabaseOwnershipError, IndeterminateCommitError,
                          InvalidSQLStatementError)
from ..result import TransactionResult
from .lazy_state import LazyTablesDict, LazyIndexesDict

logger = logging.getLogger(__name__)


class TransactionManager:
    """
    Manages database transactions with nested transaction support.
    
    Uses True Lazy Copy-On-Write:
    - READ operations get zero-copy references (no deep copy at all)
    - WRITE operations deep-copy only the specific table being mutated
    - Untouched tables are never copied, regardless of transaction size
    
    Each transaction tracks:
    - modified_tables: Tables that have been deep-copied for mutation
    - modified_indexes: Indexes that have been deep-copied for mutation
    - parent_state: Reference to parent state (never copied)
    """
    
    def __init__(self, storage_engine):
        """
        Initialize transaction manager.
        
        Args:
            storage_engine: StorageEngine instance
        """
        self.storage = storage_engine
        self._transaction_stack = []  # Stack for nested transactions
        self._owner_pid = os.getpid()
        self._owner_thread_id = threading.get_ident()
        self._operation_depth = 0
        self._has_outer_lease = False

    @property
    def transaction_stack(self) -> list:
        """Return a detached inspection copy of the current savepoint frames."""
        self.assert_usable()
        return copy.deepcopy(self._transaction_stack)

    def assert_owner(self) -> None:
        """Reject use from a thread or process that did not create this manager."""
        current_pid = os.getpid()
        current_thread_id = threading.get_ident()
        if (current_pid != self._owner_pid or
                current_thread_id != self._owner_thread_id):
            raise DatabaseOwnershipError(
                owner_pid=self._owner_pid,
                owner_thread_id=self._owner_thread_id,
                current_pid=current_pid,
                current_thread_id=current_thread_id,
            )
    
    def assert_usable(self) -> None:
        """Check ownership and reject an uncertain storage generation."""
        self.assert_owner()
        self.storage.assert_usable()

    @contextmanager
    def operation(self) -> Iterator[bool]:
        """Keep refresh, validation, execution, and publication under one lease."""
        self.assert_usable()
        if self._transaction_stack or self._operation_depth:
            yield False
            return
        with self.storage._locked():
            refreshed = self.storage.refresh()
            self._operation_depth += 1
            try:
                yield refreshed
            finally:
                self._operation_depth -= 1

    def _release_outer_lease(self) -> None:
        if self._has_outer_lease:
            self._has_outer_lease = False
            self.storage._release_file_lock()

    def abandon(self) -> None:
        """Discard unpublished layers and release their lease during finalization."""
        self._transaction_stack.clear()
        self._release_outer_lease()

    def begin_transaction(self) -> TransactionResult:
        """
        Start a new transaction with True Lazy Copy-On-Write.
        No data is copied at all — copies happen only on first write to each table.
        
        Returns:
            TransactionResult with action='begin', success=True, and current depth
        """
        self.assert_usable()
        logger.debug("Starting a new transaction (true lazy copy-on-write)")
        starting_depth = len(self._transaction_stack)
        if not starting_depth:
            self.storage._acquire_file_lock()
            self._has_outer_lease = True
        try:
            if not starting_depth:
                if not self._operation_depth:
                    self.storage.refresh()
            transaction_state = {
                'modified_tables': {},
                'modified_indexes': {},
                'modified_index_names': {},
                'modified_primary_keys': {},
            }
            self._transaction_stack.append(transaction_state)
            depth = len(self._transaction_stack)
            logger.debug(f"Transaction stack depth: {depth}")
            return TransactionResult(action='begin', success=True, transaction_depth=depth)
        except BaseException:
            del self._transaction_stack[starting_depth:]
            if not starting_depth:
                self._release_outer_lease()
            raise
    
    def commit_transaction(self) -> TransactionResult:
        """
        Commit the current transaction.
        Merges modifications into parent transaction or storage.
        
        Returns:
            TransactionResult with action='commit', success=True, and depth after commit
        
        Raises:
            InvalidSQLStatementError: If no transaction is in progress
        """
        self.assert_usable()
        if not self._transaction_stack:
            raise InvalidSQLStatementError("No transaction in progress")

        current_state = self._transaction_stack[-1]

        if len(self._transaction_stack) == 1:
            # Outermost transaction — persist a candidate state before
            # publishing it or removing the transaction layer.
            candidate_state = self._build_candidate_storage_state(current_state)
            previous_revision = self.storage._revision
            published = False
            try:
                self.storage.save_state(candidate_state)
                published = True
                self._apply_modifications_to_storage(current_state)
            except IndeterminateCommitError:
                # This layer cannot safely be retried or reported as rolled back.
                self._transaction_stack.clear()
                self._release_outer_lease()
                raise
            except BaseException as exc:
                if published:
                    self.storage._indeterminate_commit = (
                        previous_revision, self.storage._revision
                    )
                    self._transaction_stack.clear()
                    self._release_outer_lease()
                    raise IndeterminateCommitError(
                        self.storage.filename, previous_revision, self.storage._revision
                    ) from exc
                raise
            self._transaction_stack.pop()
            self._release_outer_lease()
            logger.debug("Outermost transaction committed and saved to disk")
        else:
            # Nested transaction — merge modifications into parent
            parent_state = self._transaction_stack[-2]
            self._merge_modifications(current_state, parent_state)
            self._transaction_stack.pop()
            logger.debug("Nested transaction committed and merged into parent")
        
        depth = len(self._transaction_stack)
        return TransactionResult(action='commit', success=True, transaction_depth=depth)
    
    def _apply_modifications_to_storage(self, txn_state: dict):
        """
        Apply transaction modifications to storage.
        Only modified tables/indexes are touched — untouched data is already correct.
        
        Args:
            txn_state: Transaction state with modifications
        """
        # Apply modified tables
        for table_name, table_data in txn_state.get('modified_tables', {}).items():
            if table_data.get('__deleted__', False):
                self.storage._tables.pop(table_name, None)
            else:
                existing_table = self.storage._tables.get(table_name)
                if isinstance(existing_table, dict):
                    existing_table.clear()
                    existing_table.update(table_data)
                else:
                    self.storage._tables[table_name] = table_data
        
        # Apply modified indexes
        for table_name, table_indexes in txn_state.get('modified_indexes', {}).items():
            if not table_indexes:
                self.storage._indexes.pop(table_name, None)
            else:
                existing_indexes = self.storage._indexes.setdefault(table_name, {})
                for column_name in set(existing_indexes) - set(table_indexes):
                    existing_indexes.pop(column_name)
                for column_name, index_data in table_indexes.items():
                    existing_index = existing_indexes.get(column_name)
                    if isinstance(existing_index, dict):
                        existing_index.clear()
                        existing_index.update(index_data)
                    else:
                        existing_indexes[column_name] = index_data
        
        # Apply modified index names
        for index_name, index_info in txn_state.get('modified_index_names', {}).items():
            if index_info is None:
                self.storage._index_names.pop(index_name, None)
            else:
                self.storage._index_names[index_name] = index_info
        
        # Apply modified primary keys
        for table_name, pk_column in txn_state.get('modified_primary_keys', {}).items():
            if pk_column is None:
                self.storage._primary_keys.pop(table_name, None)
            else:
                self.storage._primary_keys[table_name] = pk_column

    def _build_candidate_storage_state(self, txn_state: dict) -> dict:
        """Return the post-commit state without mutating live storage."""
        candidate = {
            'tables': dict(self.storage._tables),
            'indexes': copy.deepcopy(self.storage._indexes),
            'index_names': dict(self.storage._index_names),
            'primary_keys': dict(self.storage._primary_keys),
        }

        for table_name, table_data in txn_state.get('modified_tables', {}).items():
            if table_data.get('__deleted__', False):
                candidate['tables'].pop(table_name, None)
            else:
                candidate['tables'][table_name] = table_data

        for table_name, table_indexes in txn_state.get('modified_indexes', {}).items():
            if not table_indexes:
                candidate['indexes'].pop(table_name, None)
            else:
                # A transaction owns the complete index map for a table.  Replace
                # rather than overlay it so dropping one index is committed.
                candidate['indexes'][table_name] = table_indexes

        for index_name, index_info in txn_state.get('modified_index_names', {}).items():
            if index_info is None:
                candidate['index_names'].pop(index_name, None)
            else:
                candidate['index_names'][index_name] = index_info

        for table_name, pk_column in txn_state.get('modified_primary_keys', {}).items():
            if pk_column is None:
                candidate['primary_keys'].pop(table_name, None)
            else:
                candidate['primary_keys'][table_name] = pk_column

        return candidate
    
    def _merge_modifications(self, child_state: dict, parent_state: dict):
        """
        Merge child transaction modifications into parent transaction.
        
        Args:
            child_state: Child transaction state
            parent_state: Parent transaction state
        """
        # Merge modified tables (deep copy to parent's modified set)
        for table_name, table_data in child_state.get('modified_tables', {}).items():
            copied_table = copy.deepcopy(table_data)
            existing_table = parent_state['modified_tables'].get(table_name)
            if isinstance(existing_table, dict):
                existing_table.clear()
                existing_table.update(copied_table)
            else:
                parent_state['modified_tables'][table_name] = copied_table
        
        # Merge modified indexes
        for table_name, table_indexes in child_state.get('modified_indexes', {}).items():
            if not table_indexes:
                parent_state['modified_indexes'][table_name] = {}
            else:
                copied_indexes = copy.deepcopy(table_indexes)
                existing_indexes = parent_state['modified_indexes'].get(table_name)
                if isinstance(existing_indexes, dict):
                    existing_indexes.clear()
                    existing_indexes.update(copied_indexes)
                else:
                    parent_state['modified_indexes'][table_name] = copied_indexes
        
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
        self.assert_owner()
        if not self._transaction_stack:
            raise InvalidSQLStatementError("No transaction in progress")
        
        # Simply discard the topmost transaction state (and all its modifications)
        self._transaction_stack.pop()
        depth = len(self._transaction_stack)
        if not depth:
            self._release_outer_lease()
        logger.debug(f"Transaction rolled back, stack depth: {depth}")
        
        return TransactionResult(action='rollback', success=True, transaction_depth=depth)

    @contextmanager
    def statement_transaction(self) -> Iterator[None]:
        """Provide statement atomicity using an internal transaction layer."""
        self.assert_usable()
        starting_depth = len(self._transaction_stack)
        self.begin_transaction()
        try:
            yield
        except BaseException:
            self.rollback_transaction()
            raise

        try:
            self.commit_transaction()
        except BaseException:
            # Prepublication failure leaves the explicit transaction retryable.
            # Discard an implicit statement's unpublished layer instead.
            # An uncertain commit has already cleared its transaction layers.
            if len(self._transaction_stack) > starting_depth:
                self.rollback_transaction()
            raise

    # =========================================================================
    # State Access — True Lazy Copy-On-Write
    # =========================================================================
    
    def get_current_state(self) -> dict:
        """Return a detached snapshot of the visible transactional state."""
        state = self._get_current_state()
        materialized = {
            key: dict(value.items()) if key in ('tables', 'indexes') else value
            for key, value in state.items()
        }
        return copy.deepcopy(materialized)

    def _get_current_state(self) -> dict:
        """
        Get the current working state (transaction or storage).
        
        For transactions: Returns a proxy with lazy dict wrappers.
        Read access through this state is zero-copy (references only).
        
        For non-transactions: Returns storage state directly.
        
        Returns:
            Dictionary containing current tables, indexes, index_names, and primary_keys
        """
        self.assert_usable()
        if self._transaction_stack:
            return self._create_lazy_state_proxy()
        else:
            return self.storage._get_state()
    
    def _create_lazy_state_proxy(self) -> dict:
        """
        Create a lazy state proxy using LazyTablesDict and LazyIndexesDict.
        
        Read access returns references — zero copy.
        Write mutations require get_table_for_write() / get_indexes_for_write().
        
        Returns:
            State dictionary with lazy proxies
        """
        txn_index = len(self._transaction_stack) - 1
        
        # Build merged view of index_names (small metadata — always merged eagerly)
        index_names_proxy = {}
        if self.storage._index_names:
            index_names_proxy.update(self.storage._index_names)
        for txn in self._transaction_stack:
            for idx_name, idx_info in txn.get('modified_index_names', {}).items():
                if idx_info is None:
                    index_names_proxy.pop(idx_name, None)
                else:
                    index_names_proxy[idx_name] = idx_info
        
        # Build merged view of primary_keys (small metadata — always merged eagerly)
        primary_keys_proxy = {}
        if self.storage._primary_keys:
            primary_keys_proxy.update(self.storage._primary_keys)
        for txn in self._transaction_stack:
            for table_name, pk_col in txn.get('modified_primary_keys', {}).items():
                if pk_col is None:
                    primary_keys_proxy.pop(table_name, None)
                else:
                    primary_keys_proxy[table_name] = pk_col
        
        return {
            'tables': LazyTablesDict(self, txn_index),
            'indexes': LazyIndexesDict(self, txn_index),
            'index_names': index_names_proxy,
            'primary_keys': primary_keys_proxy,
        }
    
    def get_table_for_write(self, table_name: str) -> dict:
        """
        Get a table deep-copied for mutation (INSERT/UPDATE/DELETE).
        
        First call for a given table deep-copies it into modified_tables.
        Subsequent calls return the already-copied version.
        
        This is the heart of True Lazy Copy-On-Write:
        only the table being written to gets copied.
        
        Args:
            table_name: Name of the table to get for writing
            
        Returns:
            Deep-copied table data dict (safe to mutate)
            
        Raises:
            InvalidSQLStatementError: If table doesn't exist
        """
        self.assert_usable()
        if not self._transaction_stack:
            # Not in transaction — return storage table directly
            if table_name not in self.storage._tables:
                raise InvalidSQLStatementError(f"Table {table_name} does not exist")
            return self.storage._tables[table_name]
        
        current_txn = self._transaction_stack[-1]
        txn_index = len(self._transaction_stack) - 1
        
        # Already copied in this transaction?
        if table_name in current_txn['modified_tables']:
            data = current_txn['modified_tables'][table_name]
            if data.get('__deleted__', False):
                raise InvalidSQLStatementError(f"Table {table_name} does not exist")
            return data
        
        # Find the source (read-only reference from parents)
        source = self._find_table_in_parents(table_name, txn_index)
        if source is None or source.get('__deleted__', False):
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")
        
        # Deep-copy on first write access
        table_copy = copy.deepcopy(source)
        current_txn['modified_tables'][table_name] = table_copy
        logger.debug(f"Copy-on-write: deep-copied table '{table_name}' for mutation")
        
        return table_copy
    
    def get_indexes_for_write(self, table_name: str) -> dict:
        """
        Get indexes for a table, deep-copied for mutation.
        
        Args:
            table_name: Name of the table
            
        Returns:
            Deep-copied indexes dict for this table (safe to mutate), or empty dict
        """
        self.assert_usable()
        if not self._transaction_stack:
            if table_name not in self.storage._indexes:
                self.storage._indexes[table_name] = {}
            return self.storage._indexes[table_name]
        
        current_txn = self._transaction_stack[-1]
        txn_index = len(self._transaction_stack) - 1
        
        # Already copied?
        if table_name in current_txn['modified_indexes']:
            return current_txn['modified_indexes'][table_name]
        
        # Find source
        source = self._find_indexes_in_parents(table_name, txn_index)
        
        if source:
            indexes_copy = copy.deepcopy(source)
        else:
            indexes_copy = {}
        
        current_txn['modified_indexes'][table_name] = indexes_copy
        logger.debug(f"Copy-on-write: deep-copied indexes for '{table_name}' for mutation")
        
        return indexes_copy
    
    # =========================================================================
    # Parent Lookup Helpers (used by lazy proxies and get_*_for_write)
    # =========================================================================
    
    def _find_table_in_parents(self, table_name: str, txn_index: int) -> Optional[dict]:
        """
        Find a table by searching parent transaction layers, then storage.
        Returns a read-only reference (no copy).
        
        Args:
            table_name: Table to find
            txn_index: Current transaction index (searches layers below this)
            
        Returns:
            Table data dict reference, or None if not found
        """
        # Search backwards through parent layers (below current)
        for i in range(txn_index - 1, -1, -1):
            txn = self._transaction_stack[i]
            if table_name in txn['modified_tables']:
                return txn['modified_tables'][table_name]
        
        # Fall through to storage
        return self.storage._tables.get(table_name)
    
    def _find_indexes_in_parents(self, table_name: str, txn_index: int) -> Optional[dict]:
        """
        Find indexes for a table by searching parent layers, then storage.
        Returns a read-only reference (no copy).
        
        Args:
            table_name: Table whose indexes to find
            txn_index: Current transaction index
            
        Returns:
            Indexes dict reference, or None if not found
        """
        for i in range(txn_index - 1, -1, -1):
            txn = self._transaction_stack[i]
            if table_name in txn['modified_indexes']:
                return txn['modified_indexes'][table_name]
        
        return self.storage._indexes.get(table_name)
    
    def is_in_transaction(self) -> bool:
        """
        Check if currently in a transaction.
        
        Returns:
            True if in transaction, False otherwise
        """
        self.assert_owner()
        return len(self._transaction_stack) > 0

    def transaction_depth(self) -> int:
        """Return the current nested transaction depth for lifecycle helpers."""
        self.assert_owner()
        return len(self._transaction_stack)
    
    # =========================================================================
    # DDL Helpers (CREATE/DROP TABLE, indexes, primary keys)
    # =========================================================================
    
    def add_table(self, table_name: str, table_schema: dict):
        """
        Add a new table to the current state (handles transactions).
        
        Args:
            table_name: Name of the table
            table_schema: Table schema dictionary
        """
        self.assert_usable()
        if self._transaction_stack:
            current_txn = self._transaction_stack[-1]
            current_txn['modified_tables'][table_name] = table_schema
        else:
            self.storage._tables[table_name] = table_schema
    
    def remove_table(self, table_name: str):
        """
        Remove a table from the current state (handles transactions).
        
        Args:
            table_name: Name of the table
        """
        self.assert_usable()
        if self._transaction_stack:
            current_txn = self._transaction_stack[-1]
            current_txn['modified_tables'][table_name] = {'__deleted__': True}
        else:
            if table_name in self.storage._tables:
                del self.storage._tables[table_name]
    
    def add_index_to_table(self, table_name: str, column_name: str, index_data: dict):
        """
        Add an index to a table (handles transactions).
        
        Args:
            table_name: Name of the table
            column_name: Name of the column
            index_data: Index data dictionary
        """
        self.assert_usable()
        if self._transaction_stack:
            current_txn = self._transaction_stack[-1]
            if table_name not in current_txn['modified_indexes']:
                # Need to copy existing indexes first if they exist
                txn_index = len(self._transaction_stack) - 1
                source = self._find_indexes_in_parents(table_name, txn_index)
                if source:
                    current_txn['modified_indexes'][table_name] = copy.deepcopy(source)
                else:
                    current_txn['modified_indexes'][table_name] = {}
            current_txn['modified_indexes'][table_name][column_name] = index_data
        else:
            if table_name not in self.storage._indexes:
                self.storage._indexes[table_name] = {}
            self.storage._indexes[table_name][column_name] = index_data
    
    def add_index_name(self, index_name: str, table_name: str, column_name: str):
        """
        Register an index name (handles transactions).
        
        Args:
            index_name: Name of the index
            table_name: Name of the table
            column_name: Name of the column
        """
        self.assert_usable()
        if self._transaction_stack:
            current_txn = self._transaction_stack[-1]
            current_txn['modified_index_names'][index_name] = (table_name, column_name)
        else:
            self.storage._index_names[index_name] = (table_name, column_name)
    
    def add_primary_key(self, table_name: str, column_name: str):
        """
        Set a primary key for a table (handles transactions).
        
        Args:
            table_name: Name of the table
            column_name: Name of the primary key column
        """
        self.assert_usable()
        if self._transaction_stack:
            current_txn = self._transaction_stack[-1]
            current_txn['modified_primary_keys'][table_name] = column_name
        else:
            self.storage._primary_keys[table_name] = column_name
