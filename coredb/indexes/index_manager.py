"""
Index Manager for CoreDb.

Handles index creation, updates, and lookups for query optimization.
"""

from bisect import bisect_left
import logging
from collections import defaultdict
from typing import Optional

from ..exceptions import IntegrityError, InvalidSQLStatementError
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

    @staticmethod
    def get_index_definition(
        index_name: str,
        current_state: dict,
    ) -> Optional[tuple[str, str]]:
        """Return a validated catalog target for an index name, if present."""
        definition = current_state.get('index_names', {}).get(index_name)
        if not isinstance(definition, (list, tuple)) or len(definition) != 2:
            return None
        table_name, column_name = definition
        if not isinstance(table_name, str) or not isinstance(column_name, str):
            return None
        return table_name, column_name
    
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

        table = current_state['tables'][table_name]
        column_definition = next(
            (column for column in table['columns']
             if column['name'] == column_name),
            None,
        )
        if column_definition is None:
            raise InvalidSQLStatementError(f"Column {column_name} does not exist in table {table_name}")

        existing_primary_key = current_state.get('primary_keys', {}).get(table_name)
        metadata_primary_key = next(
            (column['name'] for column in table['columns']
             if column['primary_key']),
            None,
        )
        if existing_primary_key is not None:
            raise InvalidSQLStatementError(
                f"Table {table_name} already has primary key {existing_primary_key}"
            )
        if (metadata_primary_key is not None
                and metadata_primary_key != column_name):
            raise InvalidSQLStatementError(
                f"Table {table_name} already defines primary key "
                f"{metadata_primary_key}"
            )

        expected_types = {
            'int': int,
            'float': float,
            'str': str,
            'bool': bool,
        }
        expected_type = expected_types[column_definition['type']]
        seen = set()
        for row in table['rows']:
            value = row.get(column_name)
            if value is None:
                raise IntegrityError(
                    f"Primary key column {column_name} cannot contain NULL"
                )
            if type(value) is not expected_type:
                raise IntegrityError(
                    f"Primary key column {column_name} contains an invalid value type"
                )
            if value in seen:
                raise IntegrityError(
                    f"Primary key column {column_name} contains duplicate values"
                )
            seen.add(value)

        # Validation is complete; only now acquire and mutate transaction-owned
        # candidates so every failure above leaves schema, rows, and indexes
        # untouched.
        if self.transactions and self.transactions.is_in_transaction():
            writable_table = self.transactions.get_table_for_write(table_name)
        else:
            writable_table = current_state['tables'][table_name]
        writable_column = next(
            column for column in writable_table['columns']
            if column['name'] == column_name
        )
        writable_column['primary_key'] = True
        writable_table['rows'].sort(key=lambda x: x[column_name])

        # Add the primary key using transaction-aware method
        if self.transactions:
            self.transactions.add_primary_key(table_name, column_name)
        else:
            current_state['primary_keys'][table_name] = column_name

        # Sorting changes every positional index. Rebuild each existing index
        # against the reordered candidate rows before it can be queried.
        if self.transactions and self.transactions.is_in_transaction():
            writable_indexes = self.transactions.get_indexes_for_write(table_name)
        else:
            writable_indexes = current_state.get('indexes', {}).get(table_name, {})
        for indexed_column in list(writable_indexes):
            rebuilt = defaultdict(list)
            for position, row in enumerate(writable_table['rows']):
                rebuilt[row.get(indexed_column)].append(position)
            writable_indexes[indexed_column] = dict(rebuilt)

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

        index_names = current_state.get('index_names', {})
        if index_name in index_names:
            raise InvalidSQLStatementError(
                f"Index {index_name} already exists"
            )

        existing_name = next(
            (
                name
                for name, definition in index_names.items()
                if isinstance(definition, (list, tuple))
                and tuple(definition) == (table_name, column_name)
            ),
            None,
        )
        physical_index_exists = column_name in current_state.get(
            'indexes', {}
        ).get(table_name, {})
        if existing_name is not None or physical_index_exists:
            detail = f" as {existing_name}" if existing_name is not None else ""
            raise InvalidSQLStatementError(
                f"Index on column {column_name} in table {table_name} "
                f"already exists{detail}"
            )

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

    def drop_index(
        self,
        index_name: str,
        current_state: dict,
        expected_table_name: Optional[str] = None,
    ) -> DropIndexResult:
        """
        Drops the index with the specified name.

        Args:
            index_name: The name of the index to drop
            current_state: Current database state (for transaction support)
            expected_table_name: SQL table qualifier that must own the index
            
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

        if (
            expected_table_name is not None
            and table_name != expected_table_name
        ):
            raise InvalidSQLStatementError(
                f"Index {index_name} belongs to table {table_name}, not "
                f"{expected_table_name}"
            )

        if table_name not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")

        remaining_aliases = any(
            other_name != index_name
            and isinstance(definition, (list, tuple))
            and tuple(definition) == (table_name, column_name)
            for other_name, definition in current_state.get(
                'index_names', {}
            ).items()
        )
        physical_index_exists = column_name in current_state.get(
            'indexes', {}
        ).get(table_name, {})

        # Remove the index using transaction-aware operations
        if self.transactions and self.transactions.is_in_transaction():
            # Mark the index name as deleted in the transaction
            current_txn = self.transactions._transaction_stack[-1]
            current_txn['modified_index_names'][index_name] = None

            if physical_index_exists and not remaining_aliases:
                # Get a writable copy only when the last alias owns removal of
                # the shared physical index.
                writable_indexes = self.transactions.get_indexes_for_write(
                    table_name
                )
                del writable_indexes[column_name]

                # An empty mapping explicitly replaces inherited indexes.
                if not writable_indexes:
                    current_txn['modified_indexes'][table_name] = {}
        else:
            # Not in transaction — modify storage directly
            if physical_index_exists and not remaining_aliases:
                del self.storage._indexes[table_name][column_name]
                if not self.storage._indexes[table_name]:
                    del self.storage._indexes[table_name]
            del self.storage._index_names[index_name]
        
        return DropIndexResult(index_name=index_name)

    def update_index_incremental(self, table_name: str, column_name: str, 
                                 row_index: int, old_value, new_value, 
                                 writable_indexes: dict):
        """
        Incrementally update a single index entry (for UPDATE operations).
        More efficient than rebuilding the entire index.
        
        Args:
            table_name: The name of the table
            column_name: The column being indexed
            row_index: Index of the row being updated
            old_value: Previous value of the column
            new_value: New value of the column
            writable_indexes: Mutable indexes dict for this table (from get_indexes_for_write)
        """
        logger.debug(f"Incrementally updating index on {table_name}.{column_name}")
        
        if column_name not in writable_indexes:
            return
        
        index = writable_indexes[column_name]
        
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
            index[new_value].sort()

    def add_row_to_indexes(self, row_data: dict, row_index: int, writable_indexes: dict):
        """Add a row to every existing index for the table."""
        for column_name, index in writable_indexes.items():
            value = row_data.get(column_name)
            if value not in index:
                index[value] = []
            index[value].append(row_index)
            index[value].sort()

    def shift_index_positions_for_insert(self, writable_indexes: dict, row_index: int):
        """Shift stored row positions after inserting a row into the table."""
        for index in writable_indexes.values():
            for positions in index.values():
                for i, position in enumerate(positions):
                    if position >= row_index:
                        positions[i] = position + 1

    def shift_index_positions_for_delete(self, writable_indexes: dict, deleted_row_indices: list[int]):
        """Remove deleted row positions and shift remaining positions down."""
        if not deleted_row_indices:
            return

        deleted_positions = sorted(deleted_row_indices)
        deleted_set = set(deleted_positions)

        for index in writable_indexes.values():
            empty_values = []
            for value, positions in index.items():
                updated_positions = []
                for position in positions:
                    if position in deleted_set:
                        continue
                    shift = bisect_left(deleted_positions, position)
                    updated_positions.append(position - shift)

                if updated_positions:
                    index[value] = updated_positions
                else:
                    empty_values.append(value)

            for value in empty_values:
                del index[value]

    def shift_index_positions_for_relocate(
        self,
        writable_indexes: dict,
        old_row_index: int,
        new_row_index: int,
    ):
        """Shift stored row positions after moving one row within a sorted table."""
        if old_row_index == new_row_index:
            return

        for index in writable_indexes.values():
            for positions in index.values():
                for i, position in enumerate(positions):
                    if position == old_row_index:
                        positions[i] = new_row_index
                    elif old_row_index < new_row_index and old_row_index < position <= new_row_index:
                        positions[i] = position - 1
                    elif new_row_index < old_row_index and new_row_index <= position < old_row_index:
                        positions[i] = position + 1
                positions.sort()
