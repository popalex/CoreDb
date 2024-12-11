import json
import msgpack
from .sql_parser import InvalidSQLStatementError, SQLParser

class Database:
    def __init__(self, filename):
        self.filename = filename
        self.tables = {}
        self.parser = SQLParser()
        # Load or initialize the database file
        self._load()

    def _load(self):
        try:
            # MessagePack format
            with open(self.filename, 'rb') as file:
                self.tables = msgpack.unpack(file, raw=False)
            # JSON format
            # with open(self.filename, 'r') as file:
            #     self.tables = json.load(file)
        except FileNotFoundError:
            self.tables = {}

    def _save(self):
        with open(self.filename, 'wb') as file:
            msgpack.pack(self.tables, file)
        # JSON format
        # with open(self.filename, 'w') as file:
        #     json.dump(self.tables, file)

    def execute(self, query):
        command, *args = self.parser.parse(query)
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
        else:
            raise ValueError("Unsupported SQL command")

    def create_table(self, table, columns):
        if table in self.tables:
            raise InvalidSQLStatementError(f"Table {table} already exists")
        self.tables[table] = {
            # 'columns': [col[0] for col in columns],

            # Store type name instead of type object
            'columns': [{'name': name, 'type': type.__name__} for name, type in columns],
            'rows': []
        }
        self._save()

    def insert(self, table, columns, values):
        if table not in self.tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")
    
        if columns is None:
            columns = [col['name'] for col in self.tables[table]['columns']]
        else:
            # Verify columns exist in table
            table_columns = {col['name'] for col in self.tables[table]['columns']}
            columns = [col for col in columns if col in table_columns]
    
        if len(columns) != len(values):
            raise InvalidSQLStatementError("Number of columns and values do not match")
    
        # Get column types from table definition
        column_types = {col['name']: col['type'] for col in self.tables[table]['columns']}
        
        # Convert values based on column types
        processed_values = []
        for col, val in zip(columns, values):
            val = val.strip().strip("'")
            if column_types[col] == 'int':
                processed_values.append(int(val))
            else:
                processed_values.append(val)
    
        row = dict(zip(columns, processed_values))
        print(f"Inserting row: {row}")  # Debug print
        self.tables[table]['rows'].append(row)
        self._save()
    
    def select(self, table, columns=None, where=None):
        if table not in self.tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")
    
        # If no columns specified, select all columns
        if columns is None or columns == ['*']:
            columns = [col['name'] for col in self.tables[table]['columns']]
    
        result = []
        rows = self.tables[table]['rows']
    
        # Filter rows based on where clause if provided
        if where:
            field, value = where.split('=')
            field = field.strip()
            value = value.strip().strip("'")  # Remove quotes from string values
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

        # Convert set_clause to dictionary comprehension
        updates = {col.strip(): val.strip().strip("'") 
                for col, val in (item.split('=') for item in set_clause)}

        # Handle where clause more elegantly
        if where_clause:
            where_col, where_val = [x.strip() for x in where_clause.split('=')]
            where_val = where_val.strip("'")
            
            # Update matching rows using dictionary update method
            for row in self.tables[table]['rows']:
                if row.get(where_col) == where_val:
                    row.update(updates)
        else:
            # Update all rows if no where clause
            for row in self.tables[table]['rows']:
                row.update(updates)

        self._save()

    def delete(self, table, where_clause):
        if table not in self.tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        column, value = where_clause.split('=')
        column = column.strip()
        value = value.strip().strip("'")

        self.tables[table]['rows'] = [
            row for row in self.tables[table]['rows'] if row.get(column) != value
        ]
        self._save()