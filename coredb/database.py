import copy
import json
import logging
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple, Union

import msgpack

from coredb.query_objects import (BeginTransactionQuery, ColumnDefinition,
                                  CommitTransactionQuery, CreateIndexQuery,
                                  CreateTableQuery, DeleteQuery,
                                  DropIndexQuery, DropTableQuery, InsertQuery,
                                  Query, RollbackTransactionQuery, SelectQuery,
                                  UpdateQuery)

from .sql_parser import IntegrityError, InvalidSQLStatementError, SQLParser

logger = logging.getLogger(__name__)

class Database:
    def __init__(self, filename: str, log_values: bool = False):
        logger.debug(f"Initializing database with file {filename}")
        self._MAX_BATCH_INSERT_SIZE = 4000
        self._LOG_VALUES = log_values
        self._filename = filename
        self._tables = {}
        self._indexes = {}
        self._index_names = {}
        self._primary_keys = {}
        self._parser = SQLParser()
        self._transactions = []
        # self._transactions = []  # Stack for nested transactions
        # Load or initialize the database file
        self._load()

    def _load(self):
        try:
            # JSON format
            # with open(self.filename, 'r') as file:
            #     self.tables = json.load(file)

            # MessagePack format
            with open(self._filename, 'rb') as file:
                data = msgpack.unpack(file, raw=False)
                self._tables = data.get('tables', {})
                self._indexes = data.get('indexes', {})
                self._index_names = data.get('index_names', {})

        except FileNotFoundError:
            self._tables = {}
            self._indexes = {}
            self._index_names = {}

    def _save(self):
        # JSON format
        # with open(self.filename, 'w') as file:
        #     json.dump(self.tables, file)

        # MessagePack format
        with open(self._filename, 'wb') as file:
            data = {
                'tables': self._tables,
                'indexes': self._indexes,
                'index_names': self._index_names
            }
            msgpack.pack(data, file)
            logger.debug(f"Database saved to {self._filename}")
        
    def tables(self):
        return list(self._tables.keys())
    
    def indexes(self, table_name: str):
        return list(self._indexes.get(table_name, {}).keys())
    
    def index_names(self):
        return list(self._index_names.keys())
    
    def primary_key(self, table_name: str):
        return self._primary_keys.get(table_name)

    def execute(self, query: str):
        logger.debug(f"Executing SQL query: {query}")
        parsed = self._parser.parse(query)
        if not parsed:
            raise InvalidSQLStatementError("Failed to parse SQL query")
        
        # command, *args = parsed

        if isinstance(parsed, SelectQuery):
            return self.select(parsed.table, parsed.columns, parsed.join_type, parsed.join_table, parsed.join_condition, parsed.where_clause, parsed.order_by, parsed.order_direction, parsed.limit, parsed.offset)
        elif isinstance(parsed, InsertQuery):
            return self.insert(parsed.table, parsed.columns, parsed.values)
        elif isinstance(parsed, UpdateQuery):
            return self.update(parsed.table, parsed.set_clause, parsed.where_clause)
        elif isinstance(parsed, DeleteQuery):
            return self.delete(parsed.table, parsed.where_clause)
        elif isinstance(parsed, CreateTableQuery):
            return self.create_table(parsed.table, parsed.columns)
        elif isinstance(parsed, CreateIndexQuery):
            return self.create_index(parsed.table, parsed.column, parsed.index)
        elif isinstance(parsed, DropTableQuery):
            return self.drop_table(parsed.table)
        elif isinstance(parsed, DropIndexQuery):
            return self.drop_index(parsed.index)
        elif isinstance(parsed, BeginTransactionQuery):
            return self.begin_transaction()
        elif isinstance(parsed, CommitTransactionQuery):
            return self.commit_transaction()
        elif isinstance(parsed, RollbackTransactionQuery):
            return self.rollback_transaction()
        else:
            raise InvalidSQLStatementError("Unsupported SQL command")

    def begin_transaction(self):
        logger.debug("Starting a new transaction")
        # Save the current database state to a new transaction layer
        transaction_state = {
            'tables': copy.deepcopy(self._transactions[-1]['tables'] if self._transactions else self._tables),
            'indexes': copy.deepcopy(self._transactions[-1]['indexes'] if self._transactions else self._indexes),
            'index_names': copy.deepcopy(self._transactions[-1]['index_names'] if self._transactions else self._index_names),
            'primary_keys': copy.deepcopy(self._transactions[-1]['primary_keys'] if self._transactions else self._primary_keys)
        }
        self._transactions.append(transaction_state)
        logger.debug(f"Transaction stack depth: {len(self._transactions)}")

    def commit_transaction(self):
        """
        Commit the current transaction. If nested, merge changes into the parent.
        """
        if not self._transactions:
            raise InvalidSQLStatementError("No transaction in progress")

        if len(self._transactions) == 1:
            # If this is the outermost transaction, apply changes to the main database
            state = self._transactions.pop()
            self._tables = state['tables']
            self._indexes = state['indexes']
            self._index_names = state['index_names']
            self._save()
        else:
            # Merge the current transaction into its parent
            state = self._transactions.pop()
            parent_state = self._transactions[-1]

            # Merge tables
            parent_state['tables'] = copy.deepcopy(state['tables'])

            # Merge indexes
            parent_state['indexes'] = copy.deepcopy(state['indexes'])

            # Merge index names
            parent_state['index_names'] = copy.deepcopy(state['index_names'])

        logger.debug("Transaction committed")

    def rollback_transaction(self):
        """
        Rollback the current transaction. If nested, discard only the current level's changes.
        """
        if not self._transactions:
            raise InvalidSQLStatementError("No transaction in progress")

        # Simply discard the topmost transaction state
        self._transactions.pop()

        logger.debug("Transaction rolled back")

    def create_table(self, table: str, columns: list):
        """
        Creates a new table in the database.

        Args:
            table (str): The name of the table.
            columns (list): A list of tuples specifying column names, types, primary key status and not null status.
                            Example: [("id", int, True, True), ("name", str, False, False)]
        """
        logger.debug(f"Creating table {table} with columns {columns}")

        # Use the current transaction state or the main database
        current_state = self._transactions[-1] if self._transactions else {
            'tables': self._tables,
            'indexes': self._indexes,
            'index_names': self._index_names,
            'primary_keys': self._primary_keys
        }

        if table in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} already exists")

        # Add the table schema to the current state
        current_state['tables'][table] = {
            'columns': [{'name': name, 'type': type.__name__, 'primary_key': isPK, 'not_null': isNull, 'unique':isUnique } for name, type, isPK, isNull, isUnique in columns],
            'rows': [],
            'primary_keys': []
        }

        # initialize an index for the primary key
        [self.create_primary_key(table, col) for col, _, isPK, _, _ in columns if isPK]

        # Initialize unique indexes for unique columns
        [self.create_index(table, col, f"{table}_{col}_unique_idx") for col, _, _, _, isUnique in columns if isUnique]

        logger.debug(f"Table {table} created with schema: {current_state['tables'][table]}")

        if not self._transactions:  # Save only if not in a transaction
            self._save()
            

    def create_primary_key(self, table_name: str, column_name: str):
        """
        Creates a unique index on the specified column of a table.

        Args:
            table_name (str): The name of the table.
            column_name (str): The column to index.
        """
        logger.debug(f"Creating unique index on column {column_name} in table {table_name}")

        # Use the current transaction state or the main database
        current_state = self._transactions[-1] if self._transactions else {
            'tables': self._tables,
            'indexes': self._indexes,
            'index_names': self._index_names,
            'primary_keys': self._primary_keys
        }

        if table_name not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")

        if column_name not in [col['name'] for col in current_state['tables'][table_name]['columns']]:
            raise InvalidSQLStatementError(f"Column {column_name} does not exist in table {table_name}")

        # Don't add the index to indexes, but sort the table by the primary key
        current_state['tables'][table_name]['rows'].sort(key=lambda x: x[column_name])

        # Add the primary key to the primary_keys
        current_state['primary_keys'][table_name] = column_name        

        if not self._transactions:  # Save only if not in a transaction
            self._save()

    def create_index(self, table_name: str, column_name: str, index_name: Optional[str] = None):
        """
        Creates an index on the specified column of a table.

        Args:
            table_name (str): The name of the table.
            column_name (str): The column to index.
            index_name (Optional[str]): The name of the index. If not provided, defaults to 'table_column_idx'.
        """
        logger.debug(f"Creating index on column {column_name} in table {table_name}")

        # Use the current transaction state or the main database
        current_state = self._transactions[-1] if self._transactions else {
            'tables': self._tables,
            'indexes': self._indexes,
            'index_names': self._index_names,
            'primary_keys': self._primary_keys
        }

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

        if not self._transactions:  # Save only if not in a transaction
            self._save()


    def _update_index(self, table_name: str, row_index: int, row: dict):
        """Update all indexes for a table after a row modification"""
        logger.debug(f"Updating indexes for table {table_name}")
        if table_name in self._indexes:
            for column_name in self._indexes[table_name]:
                # Remove old index entries
                value = row.get(column_name)
                if value in self._indexes[table_name][column_name]:
                    self._indexes[table_name][column_name][value] = [
                        i for i in self._indexes[table_name][column_name][value] 
                        if i != row_index
                    ]
                
                # Add new index entry
                if value not in self._indexes[table_name][column_name]:
                    self._indexes[table_name][column_name][value] = []
                self._indexes[table_name][column_name][value].append(row_index)

    def insert(self, table: str, columns: list, values: list):
        logger.debug(f"Inserting values into table {table}")

        if (self._LOG_VALUES):
            logger.debug(f"Values: {values}")

        if len(values) > self._MAX_BATCH_INSERT_SIZE:
            raise InvalidSQLStatementError(f"Batch insert exceeds the maximum limit of {self._MAX_BATCH_INSERT_SIZE} rows")

        for value in values:
            self.insert_row(table, columns, value, save=False)
        
        if not self._transactions:
            self._save()  # Save changes if not in a transaction
  

    def insert_row(self, table: str, columns: list = None, values: list = [], save: bool = True):
        # logger.debug(f"Inserting values into table {table}: {values}")

        # Use the current transaction state or the main database
        current_state = self._transactions[-1] if self._transactions else {
            'tables': self._tables,
            'indexes': self._indexes,
            'index_names': self._index_names,
            'primary_keys': self._primary_keys
        }

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # If no columns specified, use all table columns in order
        if columns is None:
            columns = [col['name'] for col in current_state['tables'][table]['columns']]

        # Check if the number of columns matches the number of values
        if len(columns) != len(values):
            raise InvalidSQLStatementError("Number of columns does not match number of values")

        # Get column types from table definition
        column_types = {col['name']: col['type'] for col in current_state['tables'][table]['columns']}
        nullable_columns = [col['name'] for col in current_state['tables'][table]['columns'] if not col['not_null']]
        # unique_columns = [col['name'] for col in current_state['tables'][table]['columns'] if col['unique']]

        # Check for NOT NULL constraints
        for col_def in current_state['tables'][table]['columns']:
            if col_def['not_null'] and col_def['name'] not in columns:
                raise InvalidSQLStatementError(f"Column {col_def['name']} cannot be NULL")

        # Check for UNIQUE constraints   
        for col_def in current_state['tables'][table]['columns']:
            if col_def['unique'] and col_def['name'] in columns:
                if values[columns.index(col_def['name'])].strip("'\"") in [row[col_def['name']] for row in current_state['tables'][table]['rows']]:
                    raise IntegrityError(f"Column {col_def['name']} must be unique")


        # Process values based on column types
        processed_values = []
        for col, val in zip(columns, values):
            # Strip quotes and convert to correct type
            # only if the value is a string
            val = val.strip().strip("'\"") if isinstance(val, str) else val
            if val is None or val.upper() == 'NULL':
                val = None
            elif column_types[col] == 'int':
                processed_values.append(int(val))
            elif column_types[col] == 'float':
                processed_values.append(float(val))
            else:
                processed_values.append(val)

            # Check for NOT NULL constraint
            if col not in nullable_columns and val is None:
                raise InvalidSQLStatementError(f"Column {col} cannot be NULL")

        # Create the row dictionary
        row = dict(zip(columns, processed_values))
        
        # Before adding the row, check if it violates the primary key constraint
        if table in current_state['primary_keys']:
            primary_key = current_state['primary_keys'][table]
            if row.get(primary_key) in [r.get(primary_key) for r in current_state['tables'][table]['rows']]:
                raise IntegrityError("Primary key violation")

        # Add the row to the table
        row_index = len(current_state['tables'][table]['rows'])
        current_state['tables'][table]['rows'].append(row)

        # Update indexes if they exist
        if table in current_state['indexes']:
            for column_name in current_state['indexes'][table]:
                index = current_state['indexes'][table][column_name]
                value = row.get(column_name)
                if value not in index:
                    index[value] = []
                index[value].append(row_index)
        
        # If there is a primary key, reorganize the table by the primary key
        if table in current_state['primary_keys']:
            current_state['tables'][table]['rows'].sort(key=lambda x: x[current_state['primary_keys'][table]])
        
        if save:
            self._save()
    
    def select(self, table: str, columns: list, join_type: Optional[str] = None, join_table: Optional[str] = None, join_condition: Optional[str] = None, where: Optional[Dict] = None, order_by: Optional[str] = None, order_direction: str = 'ASC', limit: Optional[int] = None, offset: Optional[int] = None) -> List[Tuple]:
        logger.debug(f"Selecting columns {columns} from table {table}")

        # Use the current transaction state or the main database
        current_state = self._transactions[-1] if self._transactions else {
            'tables': self._tables,
            'indexes': self._indexes,
            'index_names': self._index_names,
            'primary_keys': self._primary_keys
        }

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # If no columns specified or '*', use all columns
        if columns is None or (len(columns) == 1 and columns[0] == '*'):
            columns = [col['name'] for col in current_state['tables'][table]['columns']]

        result = []

        # Get the rows from the current transaction or the main table
        rows = current_state['tables'][table]['rows']

        if join_table:
            if join_table not in current_state['tables']:
                raise InvalidSQLStatementError(f"Join table {join_table} does not exist")
            join_rows = current_state['tables'][join_table]['rows']

            # Special case for cross joins which don't have a join condition'
            if join_type == 'cross':
                main_table_name = table
                join_table_name = join_table
            else:
                main_table_name, main_column = join_condition.split('=')[0].strip().split('.')
                join_table_name, join_column = join_condition.split('=')[1].strip().split('.')

            if main_table_name != table or join_table_name != join_table:
                raise InvalidSQLStatementError("Invalid join condition")

            joined_rows = []
            # Handle left and inner joins
            for row in rows:
                match_found = False
                for join_row in join_rows:
                    if join_type != 'cross' and row[main_column] == join_row[join_column]:
                        joined_row = {**{f"{main_table_name}.{k}": v for k, v in row.items()}, **{f"{join_table_name}.{k}": v for k, v in join_row.items()}}
                        joined_rows.append(joined_row)
                        match_found = True
                        if join_type == 'inner':
                            break
                if join_type == 'left' and not match_found:
                    joined_row = {**{f"{main_table_name}.{k}": v for k, v in row.items()}, **{f"{join_table_name}.{k}": None for k in join_rows[0].keys()}}
                    joined_rows.append(joined_row)

            # Handle right joins
            if join_type == 'right':
                for join_row in join_rows:
                    match_found = False
                    for row in rows:
                        if row[main_column] == join_row[join_column]:
                            match_found = True
                            break
                    if not match_found:
                        joined_row = {**{f"{main_table_name}.{k}": None for k in rows[0].keys()}, **{f"{join_table_name}.{k}": v for k, v in join_row.items()}}
                        joined_rows.append(joined_row)
            
            # Handle cross joins
            if join_type == 'cross':
                for row in rows:
                    for join_row in join_rows:
                        joined_row = {**{f"{main_table_name}.{k}": v for k, v in row.items()}, **{f"{join_table_name}.{k}": v for k, v in join_row.items()}}
                        joined_rows.append(joined_row)

        # If no join table, then the joined rows are the same as the main table
        if not join_table:
            joined_rows = rows

        if where:
            where_condition = where.split('.')[1] if '.' in where else where
            where_table = where.split('.')[0] if join_table else table

            filtered_rows = self._apply_where_filter(where_table, where_condition, joined_rows)
        else:
            filtered_rows = joined_rows

        # Create result tuples with selected columns
        for row in filtered_rows:
            result.append(tuple(row.get(col) for col in columns))

        # Apply ORDER BY if specified
        if order_by:
            # Handle table-qualified column names (e.g., table.column)
            order_column = order_by
            
            # Find the index of the order_by column in the result columns
            try:
                col_index = columns.index(order_column)
            except ValueError:
                raise InvalidSQLStatementError(f"ORDER BY column '{order_column}' not in SELECT columns")
            
            # Sort the result by the specified column
            # Strategy: Separate None and non-None values, sort non-None, then concatenate
            reverse = (order_direction.upper() == 'DESC')
            
            none_rows = [row for row in result if row[col_index] is None]
            non_none_rows = [row for row in result if row[col_index] is not None]
            
            # Sort non-None rows
            non_none_rows.sort(key=lambda row: row[col_index], reverse=reverse)
            
            # NULLs always come first
            result = none_rows + non_none_rows

        # Apply OFFSET and LIMIT
        if offset is not None:
            result = result[offset:]
        if limit is not None:
            result = result[:limit]

        return result
    
    def update(self, table: str, set_clause: Dict, where_clause: Optional[Dict] = None) -> None:
        """
        Updates rows in the specified table.

        Args:
            table (str): The name of the table to update.
            set_clause (Dict[str, Any]): A dictionary of columns and their new values.
            where_clause (Optional[str]): A SQL-like WHERE clause for filtering rows (e.g., "id=5").
        """
        logger.debug(f"Updating table {table} with set clause {set_clause}")
            # Use the current transaction state or the main database
        current_state = self._transactions[-1] if self._transactions else {
            'tables': self._tables,
            'indexes': self._indexes,
            'index_names': self._index_names,
            'primary_keys': self._primary_keys
        }

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        rows = current_state['tables'][table]['rows']

        # Check for NOT NULL constraints
        for col_def in current_state['tables'][table]['columns']:
            if col_def['not_null'] and col_def['name'] in set_clause and set_clause[col_def['name']] is None:
                raise InvalidSQLStatementError(f"Column {col_def['name']} cannot be NULL")

        # Check for UNIQUE constraints
        for col_def in current_state['tables'][table]['columns']:
            if col_def['unique'] and col_def['name'] in set_clause:
                if set_clause[col_def['name']].strip("'\"") in [row[col_def['name']] for row in rows]:
                    raise IntegrityError(f"Column {col_def['name']} must be unique")

        # Filter rows based on the WHERE clause
        if where_clause:
            where_col, where_val = map(str.strip, where_clause.split('='))
            where_val = where_val.strip("'\"")

            # Use index if available
            if table in current_state.get('indexes', {}) and where_col in current_state['indexes'][table]:
                row_indices = current_state['indexes'][table][where_col].get(where_val, [])
                target_rows = [rows[i] for i in row_indices]
            else:
                # Fallback to full table scan
                target_rows = [row for row in rows if str(row.get(where_col)) == where_val]
        else:
            # No WHERE clause means update all rows
            target_rows = rows

        # Get column types from table definition
        column_types = {col['name']: col['type'] for col in current_state['tables'][table]['columns']}
                
        # Before updating the rows, check if the primary key is violated
        if table in current_state['primary_keys']:
            primary_key = current_state['primary_keys'][table]
            new_values = {col: value for col, value in set_clause.items() if col in target_rows[0]}
            # Fix int and float types
            for col, value in new_values.items():
                if column_types[col] == 'int':
                    new_values[col] = int(value)
                elif column_types[col] == 'float':
                    new_values[col] = float(value)
            for row in target_rows:
                if row.get(primary_key) != new_values.get(primary_key) and new_values.get(primary_key) in [r.get(primary_key) for r in current_state['tables'][table]['rows']]:
                    raise IntegrityError("Primary key violation")
                
        # Update the selected rows
        for row in target_rows:
            for col, value in set_clause.items():
                if col in row:
                    if column_types[col] == 'int':
                        row[col] = int(value)
                    elif column_types[col] == 'float':
                        row[col] = float(value)
                    else:
                        row[col] = value

        # Update indexes if necessary
        if table in current_state.get('indexes', {}):
            for col in set_clause.keys():
                if col in current_state['indexes'][table]:
                    for i, row in enumerate(rows):
                        if row in target_rows:
                            value = row.get(col)
                            current_state['indexes'][table][col][value] = current_state['indexes'][table][col].get(value, [])
                            if i not in current_state['indexes'][table][col][value]:
                                current_state['indexes'][table][col][value].append(i)

        if table in current_state['primary_keys']:
            current_state['tables'][table]['rows'].sort(key=lambda x: x[current_state['primary_keys'][table]])

        if not self._transactions:  # Save only if not in a transaction
            self._save()

    def delete(self, table: str, where_clause: str) -> None:
        """
        Deletes rows from the specified table.

        Args:
            table (str): The name of the table.
            where_clause (Optional[str]): A SQL-like WHERE clause for filtering rows (e.g., "id=5").
        """
        logger.debug(f"Deleting rows from table {table} with WHERE clause: {where_clause}")

        # Use the current transaction state or the main database
        current_state = self._transactions[-1] if self._transactions else {
            'tables': self._tables,
            'indexes': self._indexes,
            'index_names': self._index_names,
            'primary_keys': self._primary_keys
        }

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        rows = current_state['tables'][table]['rows']

        # Identify rows to delete based on the WHERE clause
        rows_to_delete = self._apply_where_filter(table, where_clause, rows)

        # Remove the rows
        for row in rows_to_delete:
            rows.remove(row)

        # Update indexes if necessary
        if table in current_state.get('indexes', {}):
            for col in current_state['indexes'][table]:
                index = current_state['indexes'][table][col]
                for row in rows_to_delete:
                    value = row.get(col)
                    if value in index:
                        index[value] = [i for i in index[value] if rows[i] != row]
                        if not index[value]:  # Clean up empty lists
                            del index[value]

        if not self._transactions:  # Save only if not in a transaction
            self._save()
    
    def drop_table(self, table: str, _=None) -> None:
        """
        Drops the specified table and all its associated data and indexes.

        Args:
            table (str): The name of the table to drop.
        """
        logger.debug(f"Dropping table {table}")

        # Use the current transaction state or the main database
        current_state = self._transactions[-1] if self._transactions else {
            'tables': self._tables,
            'indexes': self._indexes,
            'index_names': self._index_names,
            'primary_keys': self._primary_keys
        }

        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # Remove the table and its associated indexes
        del current_state['tables'][table]
        if table in current_state['indexes']:
            del current_state['indexes'][table]

        if not self._transactions:  # Save only if not in a transaction
            self._save()

    
    def drop_index(self, index_name: str):
        """
        Drops the index with the specified name.

        Args:
            index_name (str): The name of the index to drop.
        """
        logger.debug(f"Dropping index on index_ {index_name}")

        # Use the current transaction state or the main database
        current_state = self._transactions[-1] if self._transactions else {
            'tables': self._tables,
            'indexes': self._indexes,
            'index_names': self._index_names,
            'primary_keys': self._primary_keys
        }

        table_name, column_name = self._index_names[index_name]

        if table_name not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")

        if table_name not in current_state['indexes'] or column_name not in current_state['indexes'][table_name]:
            raise InvalidSQLStatementError(f"Index on column {column_name} in table {table_name} does not exist")

        # Remove the index
        del current_state['indexes'][table_name][column_name]
        del self._index_names[index_name]

        # If no more indexes exist for the table, clean up the table's index entry
        if not current_state['indexes'][table_name]:
            del current_state['indexes'][table_name]

        if not self._transactions:  # Save only if not in a transaction
            self._save()

    # def _apply_where_filter(self, table: str, where: Optional[Dict], rows: list) -> list:
    #     if where:
    #         field, value = where.split('=')
    #         field = field.strip()
    #         value = value.strip().strip("'\"")

    #         # Use index if available
    #         if table in self._indexes and field in self._indexes[table]:
    #             row_indices = self._indexes[table].get(field, {}).get(value, [])
    #             return [rows[i] for i in row_indices]
    #         else:
    #             return [row for row in rows if str(row.get(field)) == value]
    #     return rows

    def _apply_where_filter(self, table: str, where: Optional[Dict], rows: list) -> list:
        if where:
            if ' = NULL' in where:
                field = where.split('=')[0].strip()
                filtered_rows = [row for row in rows if row.get(field) is None]
                return filtered_rows
            else:
                field, value = where.split('=')
                field = field.strip()
                value = value.strip().strip("'\"")
    
            filtered_rows = []
            for row in rows:
                # Check if the field is prefixed with the table name
                prefixed_field = f"{table}.{field}"
                if prefixed_field in row and row[prefixed_field] == value:
                    filtered_rows.append(row)
                elif field in row and row[field] == value:
                    filtered_rows.append(row)
    
            return filtered_rows
        return rows