"""
Index Manager for CoreDb.

Handles index creation, updates, and lookups for query optimization.
"""

import logging
from collections import defaultdict
from typing import Optional

from ..exceptions import InvalidSQLStatementError

logger = logging.getLogger(__name__)


class IndexManager:
    """
    Manages database indexes for performance optimization.
    """
    
    def __init__(self, storage_engine):
        """
        Initialize index manager.
        
        Args:
            storage_engine: StorageEngine instance
        """
        self.storage = storage_engine
    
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

        # Add the primary key to the primary_keys
        current_state['primary_keys'][table_name] = column_name

    def create_index(self, table_name: str, column_name: str, current_state: dict, 
                    index_name: Optional[str] = None):
        """
        Creates an index on the specified column of a table.

        Args:
            table_name: The name of the table
            column_name: The column to index
            current_state: Current database state (for transaction support)
            index_name: The name of the index. If not provided, defaults to 'table_column_idx'
            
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

        # Initialize index structure for the table if it doesn't exist
        if table_name not in current_state['indexes']:
            current_state['indexes'][table_name] = {}

        # Create the index
        index = defaultdict(list)
        current_state['index_names'][index_name] = (table_name, column_name)

        rows = current_state['tables'][table_name]['rows']
        for i, row in enumerate(rows):
            value = row.get(column_name)
            index[value].append(i)

        # Store the index
        current_state['indexes'][table_name][column_name] = dict(index)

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

    def drop_index(self, index_name: str, current_state: dict):
        """
        Drops the index with the specified name.

        Args:
            index_name: The name of the index to drop
            current_state: Current database state (for transaction support)
            
        Raises:
            InvalidSQLStatementError: If index doesn't exist
        """
        logger.debug(f"Dropping index {index_name}")

        # Look up the index in the global index_names (not current_state)
        # because index_names is stored at the storage level
        if index_name not in self.storage.index_names and index_name not in current_state.get('index_names', {}):
            raise InvalidSQLStatementError(f"Index {index_name} does not exist")
        
        # Get table and column from whichever index_names has it
        if index_name in current_state.get('index_names', {}):
            table_name, column_name = current_state['index_names'][index_name]
        else:
            table_name, column_name = self.storage.index_names[index_name]

        if table_name not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")

        if table_name not in current_state['indexes'] or column_name not in current_state['indexes'][table_name]:
            raise InvalidSQLStatementError(f"Index on column {column_name} in table {table_name} does not exist")

        # Remove the index
        del current_state['indexes'][table_name][column_name]
        
        # Remove from index_names
        if index_name in current_state.get('index_names', {}):
            del current_state['index_names'][index_name]
        if index_name in self.storage.index_names:
            del self.storage.index_names[index_name]

        # If no more indexes exist for the table, clean up the table's index entry
        if not current_state['indexes'][table_name]:
            del current_state['indexes'][table_name]
