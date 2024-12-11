import json
import msgpack
from collections import defaultdict
from .sql_parser import InvalidSQLStatementError, SQLParser

class Database:
    def __init__(self, filename):
        self.filename = filename
        self.tables = {}
        self.indexes = {}
        self.parser = SQLParser()
        # Load or initialize the database file
        self._load()

    def _load(self):
        try:
            # JSON format
            # with open(self.filename, 'r') as file:
            #     self.tables = json.load(file)

            # MessagePack format
            with open(self.filename, 'rb') as file:
                data = msgpack.unpack(file, raw=False)
                self.tables = data.get('tables', {})
                self.indexes = data.get('indexes', {})

        except FileNotFoundError:
            self.tables = {}
            self.indexes = {}

    def _save(self):
        # JSON format
        # with open(self.filename, 'w') as file:
        #     json.dump(self.tables, file)

        # MessagePack format
        with open(self.filename, 'wb') as file:
            data = {
                'tables': self.tables,
                'indexes': self.indexes
            }
            msgpack.pack(data, file)
        
    def execute(self, query):
        parsed = self.parser.parse(query)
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
        else:
            raise InvalidSQLStatementError("Unsupported SQL command")

    def create_table(self, table, columns):
        if table in self.tables:
            raise InvalidSQLStatementError(f"Table {table} already exists")
        
        self.tables[table] = {
            'columns': [{'name': name, 'type': type.__name__} for name, type in columns],
            'rows': []
        }
        self._save()
        return True

    def create_index(self, table_name, column_name):
        """Create an index on the specified column of the table"""
        if table_name not in self.tables:
            raise InvalidSQLStatementError(f"Table {table_name} does not exist")

        # Initialize index structure for the table if it doesn't exist
        if table_name not in self.indexes:
            self.indexes[table_name] = {}

        # Create the index
        index = defaultdict(list)
        for i, row in enumerate(self.tables[table_name]['rows']):
            value = row.get(column_name)
            index[value].append(i)

        # Store the index
        self.indexes[table_name][column_name] = dict(index)
        self._save()

    def _update_index(self, table_name, row_index, row):
        """Update all indexes for a table after a row modification"""
        if table_name in self.indexes:
            for column_name in self.indexes[table_name]:
                # Remove old index entries
                value = row.get(column_name)
                if value in self.indexes[table_name][column_name]:
                    self.indexes[table_name][column_name][value] = [
                        i for i in self.indexes[table_name][column_name][value] 
                        if i != row_index
                    ]
                
                # Add new index entry
                if value not in self.indexes[table_name][column_name]:
                    self.indexes[table_name][column_name][value] = []
                self.indexes[table_name][column_name][value].append(row_index)


    def insert(self, table, columns, values):
        if table not in self.tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # If no columns specified, use all table columns in order
        if columns is None:
            columns = [col['name'] for col in self.tables[table]['columns']]

        # Get column types from table definition
        column_types = {col['name']: col['type'] for col in self.tables[table]['columns']}
        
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
        row_index = len(self.tables[table]['rows'])
        self.tables[table]['rows'].append(row)
        
        # Update indexes if they exist
        if table in self.indexes:
            self._update_index(table, row_index, row)
        
        self._save()
        return True
    
    def select(self, table, columns=None, where=None):
        if table not in self.tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # If no columns specified or '*', use all columns
        if columns is None or (len(columns) == 1 and columns[0] == '*'):
            columns = [col['name'] for col in self.tables[table]['columns']]

        result = []
        rows = self.tables[table]['rows']

        # Filter rows based on where clause if provided
        if where:
            field, value = where.split('=')
            field = field.strip()
            value = value.strip().strip("'\"")  # Remove quotes

            # Use index if available
            if table in self.indexes and field in self.indexes[table]:
                row_indices = self.indexes[table][field].get(value, [])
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
    
    def update(self, table, set_clause, where_clause):
        if table not in self.tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        # Handle WHERE clause if present
        rows_to_update = self.tables[table]['rows']
        if where_clause:
            where_col, where_val = map(str.strip, where_clause.split('='))
            where_val = where_val.strip("'")
            rows_to_update = [row for row in self.tables[table]['rows'] if row.get(where_col) == where_val]

        # Update rows
        for row in rows_to_update:
            row.update(set_clause)

        self._save()
        return True

    def delete(self, table, where):
        if table not in self.tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        field, value = where.split('=')
        field = field.strip()
        value = value.strip().strip("'")

        # Use index for finding rows if available
        if table in self.indexes and field in self.indexes[table]:
            row_indices = self.indexes[table][field].get(value, [])
            # Remove rows in reverse order to maintain correct indices
            for idx in sorted(row_indices, reverse=True):
                self.tables[table]['rows'].pop(idx)
            # Rebuild indexes after deletion
            for column in self.indexes[table]:
                self.create_index(table, column)
        else:
            # Fallback to full table scan
            self.tables[table]['rows'] = [
                row for row in self.tables[table]['rows']
                if str(row.get(field)) != value
            ]
            # Rebuild indexes after deletion
            if table in self.indexes:
                for column in self.indexes[table]:
                    self.create_index(table, column)

        self._save()
        return True