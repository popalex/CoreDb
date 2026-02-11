"""
Index Manager for CoreDb.

Handles index creation, updates, and lookups for query optimization.
"""

import logging
from collections import defaultdict
from typing import Optional

from ..exceptions import InvalidSQLStatementError
from ..result import CreateIndexResult, DropIndexResult

logger = logging.getLogger(__name__)


class IndexManager:
    """
    Manages database indexes for performance optimization.
    """
    
    def __init__(self, storage_engine, transaction_manager=None):
        """
        Initialize index manager.
        
        Args:
            storage_engine: StorageEngine instance
            transaction_manager: TransactionManager instance (optional, for transaction support)
        """
        self.storage = storage_engine
        self.transactions = transaction_manager
    
    def create_primary_key(self, table_name: str, column_name: str, current_state: dict):
        """
        Creates a primary key on the specified column of a table.
        Sorts the table by the primary key column.

        Args:
            table_name: The name of the table
            column_name: The column to use as primary key
            current_state: Current database state (for transaction support)
            
        Raises:
            InvalidSQLStatementError: If table or column doesn't exist
        """
        logger.debug(f"Creating primary key on column {column_name} in table {table_name}")

        if table_name not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")

        if column_name not in [col['name'] for col in current_state['tables'][table_name]['columns']]:
            raise InvalidSQLStatementError(f"Column {column_name} does not exist in table {table_name}")

        # Sort the table by the primary key
        current_state['tables'][table_name]['rows'].sort(key=lambda x: x[column_name])

        # Add the primary key using transaction-aware method
        if self.transactions:
            self.transactions.add_primary_key(table_name, column_name)
        else:
            current_state['primary_keys'][table_name] = column_name

    def create_index(self, table_name: str, column_name: str, current_state: dict, 
                    index_name: Optional[str] = None) -> CreateIndexResult:
        """
        Creates an index on the specified column of a table.

        Args:
            table_name: The name of the table
            column_name: The column to index
            current_state: Current database state (for transaction support)
            index_name: The name of the index. If not provided, defaults to 'table_column_idx'
            
        Returns:
            CreateIndexResult with index details
            
        Raises:
            InvalidSQLStatementError: If table or column doesn't exist
        """
        logger.debug(f"Creating index on column {column_name} in table {table_name}")

        if table_name not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")

        if column_name not in [col['name'] for col in current_state['tables'][table_name]['columns']]:
            raise InvalidSQLStatementError(f"Column {column_name} does not exist in table {table_name}")

        # Generate a default index name if not provided
        if not index_name:
            index_name = f"{table_name}_{column_name}_idx"

        # Create the index
        index = defaultdict(list)

        rows = current_state['tables'][table_name]['rows']
        for i, row in enumerate(rows):
            value = row.get(column_name)
            index[value].append(i)

        # Store the index using transaction-aware methods
        if self.transactions:
            self.transactions.add_index_to_table(table_name, column_name, dict(index))
            self.transactions.add_index_name(index_name, table_name, column_name)
        else:
            # Not in transaction - modify storage directly
            if table_name not in current_state['indexes']:
                current_state['indexes'][table_name] = {}
            current_state['indexes'][table_name][column_name] = dict(index)
            current_state['index_names'][index_name] = (table_name, column_name)
        
        return CreateIndexResult(
            index_name=index_name,
            table_name=table_name,
            column_name=column_name
        )

    def update_index(self, table_name: str, row_index: int, row: dict, current_state: dict):
        """
        Update all indexes for a table after a row modification.
        
        Args:
            table_name: The name of the table
            row_index: Index of the modified row
            row: The row data
            current_state: Current database state (for transaction support)
        """
        logger.debug(f"Updating indexes for table {table_name}")
        if table_name in current_state['indexes']:
            for column_name in current_state['indexes'][table_name]:
                # Remove old index entries
                value = row.get(column_name)
                if value in current_state['indexes'][table_name][column_name]:
                    current_state['indexes'][table_name][column_name][value] = [
                        i for i in current_state['indexes'][table_name][column_name][value] 
                        if i != row_index
                    ]
                
                # Add new index entry
                if value not in current_state['indexes'][table_name][column_name]:
                    current_state['indexes'][table_name][column_name][value] = []
                current_state['indexes'][table_name][column_name][value].append(row_index)

    def drop_index(self, index_name: str, current_state: dict) -> DropIndexResult:
        """
        Drops the index with the specified name.

        Args:
            index_name: The name of the index to drop
            current_state: Current database state (for transaction support)
            
        Returns:
            DropIndexResult with index name
            
        Raises:
            InvalidSQLStatementError: If index doesn't exist
        """
        logger.debug(f"Dropping index {index_name}")

        # Look up the index name in current state (includes transaction overlay)
        if index_name not in current_state.get('index_names', {}):
            raise InvalidSQLStatementError(f"Index {index_name} does not exist")
        
        table_name, column_name = current_state['index_names'][index_name]

        if table_name not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")

        if table_name not in current_state['indexes'] or column_name not in current_state['indexes'][table_name]:
            raise InvalidSQLStatementError(f"Index on column {column_name} in table {table_name} does not exist")

        # Remove the index using transaction-aware operations
        if self.transactions and self.transactions.is_in_transaction():
            # Get a writable copy of the indexes for this table
            writable_indexes = self.transactions.get_indexes_for_write(table_name)
            if column_name in writable_indexes:
                del writable_indexes[column_name]
            
            # Mark the index name as deleted in the transaction
            current_txn = self.transactions.transaction_stack[-1]
            current_txn['modified_index_names'][index_name] = None
            
            # If no more indexes, mark table indexes as empty (signals deletion)
            if not writable_indexes:
                current_txn['modified_indexes'][table_name] = {}
        else:
            # Not in transaction — modify storage directly
            if table_name in self.storage.indexes:
                if column_name in self.storage.indexes[table_name]:
                    del self.storage.indexes[table_name][column_name]
                if not self.storage.indexes[table_name]:
                    del self.storage.indexes[table_name]
            if index_name in self.storage.index_names:
                del self.storage.index_names[index_name]
        
        return DropIndexResult(index_name=index_name)    
    def remove_from_indexes(self, table_name: str, row_index: int, row: dict, current_state: dict):
        """
        Remove a row from all indexes of a table (for DELETE operations).
        
        Args:
            table_name: The name of the table
            row_index: Index of the row being deleted
            row: The row data being deleted
            current_state: Current database state (for transaction support)
        """
        logger.debug(f"Removing row {row_index} from indexes for table {table_name}")
        
        if table_name not in current_state.get('indexes', {}):
            return
        
        # Remove from each index
        for column_name in current_state['indexes'][table_name]:
            value = row.get(column_name)
            index = current_state['indexes'][table_name][column_name]
            
            if value in index:
                # Remove this row index from the index
                index[value] = [i for i in index[value] if i != row_index]
                
                # Clean up empty lists
                if not index[value]:
                    del index[value]
    
    def reindex_after_deletion(self, table_name: str, deleted_indices: list, current_state: dict):
        """
        Update all index positions after rows have been deleted.
        When rows are deleted, all subsequent row indices shift down.
        
        Args:
            table_name: The name of the table
            deleted_indices: Sorted list of deleted row indices
            current_state: Current database state (for transaction support)
        """
        logger.debug(f"Reindexing table {table_name} after deletion of {len(deleted_indices)} rows")
        
        if table_name not in current_state.get('indexes', {}):
            return
        
        # For each deleted index, we need to shift down all indices that come after it
        # Sort deleted indices in descending order to process from highest to lowest
        sorted_deleted = sorted(deleted_indices, reverse=True)
        
        # For each column index
        for column_name in current_state['indexes'][table_name]:
            index = current_state['indexes'][table_name][column_name]
            
            # For each value in the index
            for value in list(index.keys()):
                new_indices = []
                
                for idx in index[value]:
                    # Calculate how many deleted rows are before this index
                    shift = sum(1 for deleted_idx in deleted_indices if deleted_idx < idx)
                    new_idx = idx - shift
                    new_indices.append(new_idx)
                
                # Update the index with shifted positions
                if new_indices:
                    index[value] = new_indices
                else:
                    # Clean up empty entries
                    del index[value]
    
    def update_index_incremental(self, table_name: str, column_name: str, 
                                 row_index: int, old_value, new_value, 
                                 current_state: dict):
        """
        Incrementally update a single index entry (for UPDATE operations).
        More efficient than rebuilding the entire index.
        
        Args:
            table_name: The name of the table
            column_name: The column being indexed
            row_index: Index of the row being updated
            old_value: Previous value of the column
            new_value: New value of the column
            current_state: Current database state (for transaction support)
        """
        logger.debug(f"Incrementally updating index on {table_name}.{column_name}")
        
        if table_name not in current_state.get('indexes', {}):
            return
        
        if column_name not in current_state['indexes'][table_name]:
            return
        
        index = current_state['indexes'][table_name][column_name]
        
        # Remove from old value's index
        if old_value in index:
            index[old_value] = [i for i in index[old_value] if i != row_index]
            if not index[old_value]:
                del index[old_value]
        
        # Add to new value's index
        if new_value not in index:
            index[new_value] = []
        if row_index not in index[new_value]:
            index[new_value].append(row_index)