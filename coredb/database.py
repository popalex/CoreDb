import json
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
            with open(self.filename, 'r') as file:
                self.tables = json.load(file)
        except FileNotFoundError:
            self.tables = {}

    def _save(self):
        with open(self.filename, 'w') as file:
            json.dump(self.tables, file)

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
            'columns': [col[0] for col in columns],
            'rows': []
        }
        self._save()

    def insert(self, table, columns, values):
        if table not in self.tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        if columns is None:
            columns = self.tables[table]['columns']
        else:
            columns = [col for col in columns if col in self.tables[table]['columns']]

        if len(columns) != len(values):
            raise InvalidSQLStatementError("Number of columns and values do not match")

        # Strip quotes from values and convert id to integer
        values = [int(val.strip().strip("'")) if col == 'id' else val.strip().strip("'") for col, val in zip(columns, values)]

        row = {col: val for col, val in zip(columns, values)}
        print(f"Inserting row: {row}")  # Debug print
        self.tables[table]['rows'].append(row)
        self._save()

    def select(self, table, columns, where_clause):
        if table not in self.tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        if columns == ["*"]:
            columns = self.tables[table]['columns']

        result = []
        for row in self.tables[table]['rows']:
            if where_clause:
                column, value = where_clause.split('=')
                column = column.strip()
                value = value.strip().strip("'")
                print(f"Checking row: {row}, column: {column}, value: {value}")  # Debug print
                if row.get(column) == value:
                    result.append(tuple(row[col] for col in columns))
            else:
                result.append(tuple(row[col] for col in columns))

        print(f"Select result: {result}")  # Debug print
        return result
    
    def update(self, table, set_clause, where_clause):
        if table not in self.tables:
            raise InvalidSQLStatementError(f"Table {table} does not exist")

        set_dict = {}
        for clause in set_clause:
            column, value = clause.split('=')
            column = column.strip()
            value = value.strip().strip("'")
            set_dict[column] = value

        for row in self.tables[table]['rows']:
            if where_clause:
                column, value = where_clause.split('=')
                column = column.strip()
                value = value.strip().strip("'")
                if row.get(column) == value:
                    for set_col, set_val in set_dict.items():
                        row[set_col] = set_val
            else:
                for set_col, set_val in set_dict.items():
                    row[set_col] = set_val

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