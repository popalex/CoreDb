import copy
import json
import logging
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple, Union

import msgpack

from .sql_parser import InvalidSQLStatementError, SQLParser

logger = logging.getLogger(__name__)

class Database:
    def __init__(self, filename: str, log_values: bool = False):
        logger.debug(f"Initializing database with file {filename}")
        self._MAX_BATCH_INSERT_SIZE = 4000
        self._LOG_VALUES = log_values
        self._filename = filename
        self._tables = {}
        self._indexes = {}
        self._parser = SQLParser()
        self._transaction = None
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

        except FileNotFoundError:
            self._tables = {}
            self._indexes = {}

    def _save(self):
        # JSON format
        # with open(self.filename, 'w') as file:
        #     json.dump(self.tables, file)

        # MessagePack format
        with open(self._filename, 'wb') as file:
            data = {
                'tables': self._tables,
                'indexes': self._indexes
            }
            msgpack.pack(data, file)
            logger.debug(f"Database saved to {self._filename}")
        
    def tables(self):
        return list(self._tables.keys())
    
    def indexes(self, table_name: str):
        return list(self._indexes.get(table_name, {}).keys())

    def execute(self, query: str):
        logger.debug(f"Executing SQL query: {query}")
        parsed = self._parser.parse(query)
        if not parsed:
            raise InvalidSQLStatementError("Failed to parse SQL query")
        
        command, *args = parsed

        if command == "select":
            return self.select(*args)
        elif command == "insert":
            return self.insert(*args)
        elif command == "update":
            return self.update(*args)
        elif command == "delete":
            return self.delete(*args)
        elif command == "create_table":
            return self.create_table(*args)
        elif command == "create_index":
            return self.create_index(*args)
        elif command == "drop_table":
            return self.drop_table(*args)
        elif command == "drop_index":
            return self.drop_index(*args)
        elif command == "begin_transaction":
            return self.begin_transaction()
        elif command == "commit":
            return self.commit()
        elif command == "rollback":
            return self.rollback()
        else:
            raise InvalidSQLStatementError("Unsupported SQL command")

    def begin_transaction(self):
        if self._transaction is not None:
            raise InvalidSQLStatementError("Transaction already in progress")
        self._transaction = {
            'tables': copy.deepcopy(self._tables),
            'indexes': copy.deepcopy(self._indexes)
        }
        logger.debug("Transaction started")

    def commit(self):
        if self._transaction is None:
            raise InvalidSQLStatementError("No transaction in progress")
        # Copy transaction data to main tables and indexes
        self._tables = self._transaction['tables']
        self._indexes = self._transaction['indexes']
        self._transaction = None
        self._save()
        logger.debug("Transaction committed")

    def rollback(self):
        if self._transaction is None:
            raise InvalidSQLStatementError("No transaction in progress")
        # Discard transaction data
        self._transaction = None
        self._save()
        logger.debug("Transaction rolled back")

    def create_table(self, table: str, columns: list):
        logger.debug(f"Creating table {table} with columns {columns}")
        if self._transaction is not None:
            if table in self._transaction['tables']:
                raise InvalidSQLStatementError(f"Table {table} already exists")
            self._transaction['tables'][table] = {
                'columns': [{'name': name, 'type': type.__name__} for name, type in columns],
                'rows': []
            }
        else:
            if table in self._tables:
                raise InvalidSQLStatementError(f"Table {table} already exists")
            self._tables[table] = {
                'columns': [{'name': name, 'type': type.__name__} for name, type in columns],
                'rows': []
            }
            
        self._save()

    def create_index(self, table_name: str, column_name: str):
        """Create an index on the specified column of the table"""
        logger.debug(f"Creating index on column {column_name} in table {table_name}")
        if table_name not in self._tables:
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")

        # Initialize index structure for the table if it doesn't exist
        if table_name not in self._indexes:
            self._indexes[table_name] = {}

        # Create the index
        index = defaultdict(list)
        for i, row in enumerate(self._tables[table_name]['rows']):
            value = row.get(column_name)
            index[value].append(i)

        # Store the index
        if self._transaction is not None:
            if table_name not in self._transaction['indexes']:
                self._transaction['indexes'][table_name] = {}
            self._transaction['indexes'][table_name][column_name] = dict(index)
        else:
            self._indexes[table_name][column_name] = dict(index)
        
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
        
        # Save at the end to avoid multiple writes
        self._save()
  

    def insert_row(self, table: str, columns: list = None, values: list = [], save: bool = True):
        # logger.debug(f"Inserting values into table {table}: {values}")
        if table not in self._tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # If no columns specified, use all table columns in order
        if columns is None:
            columns = [col['name'] for col in self._tables[table]['columns']]

        # Check if the number of columns matches the number of values
        if len(columns) != len(values):
            raise InvalidSQLStatementError("Number of columns does not match number of values")

        # Get column types from table definition
        column_types = {col['name']: col['type'] for col in self._tables[table]['columns']}
        
        # Process values based on column types
        processed_values = []
        for col, val in zip(columns, values):
            val = val.strip().strip("'\"")  # Remove quotes
            if column_types[col] == 'int':
                processed_values.append(int(val))
            elif column_types[col] == 'float':
                processed_values.append(float(val))
            else:
                processed_values.append(val)

        # Create the row dictionary
        row = dict(zip(columns, processed_values))
        
        # Add the row
        row_index = len(self._tables[table]['rows'])
        if self._transaction is not None:
            self._transaction['tables'][table]['rows'].append(row)
            if table in self._transaction['indexes']:
                self._update_index(table, row_index, row, transaction=True)
        else:
            self._tables[table]['rows'].append(row)
            if table in self._indexes:
                self._update_index(table, row_index, row)
        
        if save:
            self._save()
    
    def select(self, table: str, columns: list, where: Optional[Dict] = None) -> List[Tuple]:
        logger.debug(f"Selecting columns {columns} from table {table}")
        if table not in self._tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # If no columns specified or '*', use all columns
        if columns is None or (len(columns) == 1 and columns[0] == '*'):
            columns = [col['name'] for col in self._tables[table]['columns']]

        result = []

        # Get rows from transaction if available
        if self._transaction is not None:
            rows = self._transaction['tables'][table]['rows']
        else:
            rows = self._tables[table]['rows']

        # Filter rows based on where clause if provided
        if where:
            field, value = where.split('=')
            field = field.strip()
            value = value.strip().strip("'\"")  # Remove quotes

            # Use index if available
            if table in self._indexes and field in self._indexes[table]:

                # Get row indices from transaction if available
                if self._transaction is not None:
                    row_indices = self._transaction['indexes'][table][field].get(value, [])
                else:
                    row_indices = self._indexes[table][field].get(value, [])

                filtered_rows = [rows[i] for i in row_indices]
            else:
                # Fallback to full table scan
                filtered_rows = [row for row in rows if str(row.get(field)) == value]
        else:
            filtered_rows = rows

        # Create result tuples with selected columns
        for row in filtered_rows:
            result.append(tuple(row.get(col) for col in columns))

        return result
    
    def update(self, table: str, set_clause: Dict, where_clause: Optional[Dict] = None) -> None:
        logger.debug(f"Updating table {table} with set clause {set_clause}")
        if table not in self._tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # Handle WHERE clause if present
        if self._transaction is not None:
            rows_to_update = self._transaction['tables'][table]['rows']
        else:
            rows_to_update = self._tables[table]['rows']

        if where_clause:
            where_col, where_val = map(str.strip, where_clause.split('='))
            where_val = where_val.strip("'")
            if self._transaction is not None:
                rows_to_update = [row for row in self._transaction['tables'][table]['rows'] if row.get(where_col) == where_val]
            else:
                rows_to_update = [row for row in self._tables[table]['rows'] if row.get(where_col) == where_val]

        # Update rows
        for row in rows_to_update:
            row.update(set_clause)

        self._save()

    def delete(self, table: str, where: str) -> None:
        logger.debug(f"Deleting rows from table {table} with where clause {where}")
        if table not in self._tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        field, value = where.split('=')
        field = field.strip()
        value = value.strip().strip("'")

        # Use index for finding rows if available
        if table in self._indexes and field in self._indexes[table]:
            row_indices = self._indexes[table][field].get(value, [])
            # Remove rows in reverse order to maintain correct indices
            for idx in sorted(row_indices, reverse=True):
                if self._transaction is not None:
                    self._transaction['tables'][table]['rows'].pop(idx)
                else:
                    self._tables[table]['rows'].pop(idx)
            # Rebuild indexes after deletion
            for column in self._indexes[table]:
                self.create_index(table, column)
        else:
            # Fallback to full table scan
            if self._transaction is not None:
                self._transaction['tables'][table]['rows'] = [
                    row for row in self._transaction['tables'][table]['rows']
                    if str(row.get(field)) != value
                ]
                # Rebuild indexes after deletion
                if table in self._transaction['indexes']:
                    for column in self._transaction['indexes'][table]:
                        self.create_index(table, column)
            else:
                self._tables[table]['rows'] = [
                    row for row in self._tables[table]['rows']
                    if str(row.get(field)) != value
                ]
                # Rebuild indexes after deletion
                if table in self._indexes:
                    for column in self._indexes[table]:
                        self.create_index(table, column)

        self._save()
    
    def drop_table(self, table: str, _) -> None:
        if table not in self._tables:
            logger.error(f"Table {table} does not exist")
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        if self._transaction is not None:
            del self._transaction['tables'][table]
        else:
            del self._tables[table]
            
        self._save()
    
    def drop_index(self, table_name: str, column_name: str) -> None:
        logger.debug(f"Dropping index on column {column_name} in table {table_name}")
        if table_name not in self._tables:
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")

        if table_name in self._indexes and column_name in self._indexes[table_name]:
            del self._indexes[table_name][column_name]
            self._save()
        else:
            raise InvalidSQLStatementError(f"Index on column {column_name} in table {table_name} does not exist")