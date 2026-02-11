"""
Lazy Copy-On-Write State Proxy for CoreDb Transactions.

Provides dict-like objects that return read-only references by default,
and only deep-copy individual tables/indexes when explicitly requested
for write access. This avoids the overhead of copying all tables when
only one is being modified, and avoids copying at all for read-only operations.
"""

import copy
import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


class LazyTablesDict(dict):
    """
    A dict-like proxy for the 'tables' portion of database state during transactions.
    
    Read access (SELECT) returns references to parent data — zero copy overhead.
    Write access must go through mark_for_write() which deep-copies that one table
    into the transaction's modified set.
    
    This is the core of True Lazy Copy-On-Write: only the table being mutated
    gets copied, and only on first mutation.
    """
    
    def __init__(self, transaction_manager, transaction_index: int):
        """
        Initialize lazy tables dict.
        
        Args:
            transaction_manager: The TransactionManager instance
            transaction_index: Index into transaction_stack for this transaction
        """
        super().__init__()
        self._txn_manager = transaction_manager
        self._txn_index = transaction_index
    
    def __getitem__(self, table_name: str) -> dict:
        """
        Get table data — returns reference for reads.
        
        If the table has been marked for write (copied into modified_tables),
        returns the copy. Otherwise returns a read-only reference to the
        source (parent transaction or storage).
        """
        txn = self._txn_manager.transaction_stack[self._txn_index]
        
        # Already copied for write in this transaction?
        if table_name in txn['modified_tables']:
            data = txn['modified_tables'][table_name]
            if data.get('__deleted__', False):
                raise KeyError(table_name)
            return data
        
        # Find in parent layers (read-only reference)
        data = self._txn_manager._find_table_in_parents(table_name, self._txn_index)
        if data is None:
            raise KeyError(table_name)
        if data.get('__deleted__', False):
            raise KeyError(table_name)
        return data
    
    def __contains__(self, table_name: str) -> bool:
        txn = self._txn_manager.transaction_stack[self._txn_index]
        
        # Check current transaction's modifications first
        if table_name in txn['modified_tables']:
            return not txn['modified_tables'][table_name].get('__deleted__', False)
        
        # Check parents
        data = self._txn_manager._find_table_in_parents(table_name, self._txn_index)
        if data is None:
            return False
        return not data.get('__deleted__', False)
    
    def get(self, table_name: str, default=None):
        try:
            return self[table_name]
        except KeyError:
            return default
    
    def keys(self):
        return iter(self._all_table_names())
    
    def values(self):
        for name in self._all_table_names():
            yield self[name]
    
    def items(self):
        for name in self._all_table_names():
            yield name, self[name]
    
    def __iter__(self):
        return iter(self._all_table_names())
    
    def __len__(self):
        return len(self._all_table_names())
    
    def __setitem__(self, table_name: str, value: dict):
        """Block direct writes — use TransactionManager.add_table() or get_table_for_write() instead."""
        raise RuntimeError(
            f"Cannot write to LazyTablesDict directly. "
            f"Use TransactionManager.add_table() or get_table_for_write('{table_name}') instead."
        )
    
    def __delitem__(self, table_name: str):
        """Block direct deletes — use TransactionManager.remove_table() instead."""
        raise RuntimeError(
            f"Cannot delete from LazyTablesDict directly. "
            f"Use TransactionManager.remove_table('{table_name}') instead."
        )
    
    def pop(self, table_name: str, *args):
        """Block pop — use TransactionManager.remove_table() instead."""
        raise RuntimeError(
            f"Cannot pop from LazyTablesDict directly. "
            f"Use TransactionManager.remove_table('{table_name}') instead."
        )
    
    def _all_table_names(self) -> set:
        """Get all visible table names (merging all layers)."""
        txn = self._txn_manager.transaction_stack[self._txn_index]
        
        # Start with storage tables
        names = set(self._txn_manager.storage.tables.keys())
        
        # Apply each transaction layer up to and including this one
        for i in range(self._txn_index + 1):
            layer = self._txn_manager.transaction_stack[i]
            for tname, tdata in layer['modified_tables'].items():
                if tdata.get('__deleted__', False):
                    names.discard(tname)
                else:
                    names.add(tname)
        
        return names


class LazyIndexesDict(dict):
    """
    A dict-like proxy for the 'indexes' portion of database state during transactions.
    
    Same lazy copy-on-write semantics as LazyTablesDict but for index data.
    """
    
    def __init__(self, transaction_manager, transaction_index: int):
        super().__init__()
        self._txn_manager = transaction_manager
        self._txn_index = transaction_index
    
    def __getitem__(self, table_name: str) -> dict:
        txn = self._txn_manager.transaction_stack[self._txn_index]
        
        if table_name in txn['modified_indexes']:
            data = txn['modified_indexes'][table_name]
            if not data:  # empty dict = deleted
                raise KeyError(table_name)
            return data
        
        data = self._txn_manager._find_indexes_in_parents(table_name, self._txn_index)
        if data is None or not data:
            raise KeyError(table_name)
        return data
    
    def __contains__(self, table_name: str) -> bool:
        txn = self._txn_manager.transaction_stack[self._txn_index]
        
        if table_name in txn['modified_indexes']:
            return bool(txn['modified_indexes'][table_name])
        
        data = self._txn_manager._find_indexes_in_parents(table_name, self._txn_index)
        return data is not None and bool(data)
    
    def get(self, table_name: str, default=None):
        try:
            return self[table_name]
        except KeyError:
            return default
    
    def keys(self):
        return iter(self._all_index_table_names())
    
    def values(self):
        for name in self._all_index_table_names():
            yield self[name]
    
    def items(self):
        for name in self._all_index_table_names():
            yield name, self[name]
    
    def __iter__(self):
        return iter(self._all_index_table_names())
    
    def __len__(self):
        return len(self._all_index_table_names())
    
    def __setitem__(self, table_name: str, value: dict):
        """Block direct writes — use TransactionManager.add_index_to_table() or get_indexes_for_write() instead."""
        raise RuntimeError(
            f"Cannot write to LazyIndexesDict directly. "
            f"Use TransactionManager.add_index_to_table() or get_indexes_for_write('{table_name}') instead."
        )
    
    def __delitem__(self, table_name: str):
        """Block direct deletes — use get_indexes_for_write() instead."""
        raise RuntimeError(
            f"Cannot delete from LazyIndexesDict directly. "
            f"Use get_indexes_for_write('{table_name}') instead."
        )
    
    def pop(self, table_name: str, *args):
        """Block pop — use get_indexes_for_write() instead."""
        raise RuntimeError(
            f"Cannot pop from LazyIndexesDict directly. "
            f"Use get_indexes_for_write('{table_name}') instead."
        )
    
    def _all_index_table_names(self) -> set:
        names = set()
        if self._txn_manager.storage.indexes:
            names.update(self._txn_manager.storage.indexes.keys())
        
        for i in range(self._txn_index + 1):
            layer = self._txn_manager.transaction_stack[i]
            for tname, tdata in layer['modified_indexes'].items():
                if not tdata:  # empty dict = deleted
                    names.discard(tname)
                else:
                    names.add(tname)
        
        return names
