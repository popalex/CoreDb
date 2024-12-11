import re

class SQLParserError(Exception):
    """Base class for SQL parser errors."""
    pass

class InvalidSQLStatementError(SQLParserError):
    """Exception raised for invalid SQL statements."""
    def __init__(self, message="Invalid SQL statement"):
        self.message = message
        super().__init__(self.message)

class UnsupportedSQLOperationError(SQLParserError):
    """Exception raised for unsupported SQL operations."""
    def __init__(self, operation):
        self.message = f"Unsupported SQL operation: {operation}"
        super().__init__(self.message)

class SQLParser:
    def parse(self, sql):
        sql = sql.strip()
        command = sql.split()[0].lower()
        if command == "create":
            return self._parse_create_table(sql)
        elif command == "insert":
            return self._parse_insert(sql)
        elif command == "select":
            return self._parse_select(sql)
        elif command == "update":
            return self._parse_update(sql)
        elif command == "delete":
            return self._parse_delete(sql)
        else:
            raise UnsupportedSQLOperationError(command)

    def _parse_create_table(self, sql):
        match = re.match(r"create table (\w+) \((.+)\)", sql, re.IGNORECASE)
        if not match:
            raise InvalidSQLStatementError("Invalid CREATE TABLE statement")
        table = match.group(1)
        columns = [self._parse_column(col.strip()) for col in match.group(2).split(",")]
        return ("create_table", table, columns)

    def _parse_column(self, column):
        match = re.match(r"(\w+) (\w+)", column, re.IGNORECASE)
        if not match:
            raise InvalidSQLStatementError("Invalid column definition")
        name = match.group(1)
        type_str = match.group(2)
        type_map = {
            "int": int,
            "integer": int,
            "str": str,
            "string": str,
            "float": float,
            "bool": bool,
            "boolean": bool
        }
        if type_str not in type_map:
            raise InvalidSQLStatementError(f"Unsupported column type: {type_str}")
        return (name, type_map[type_str])

    def _parse_insert(self, sql):
        match = re.match(r"insert into (\w+) \((.+)\) values \((.+)\)", sql, re.IGNORECASE)
        if match:
            table = match.group(1)
            columns = [col.strip() for col in match.group(2).split(",")]
            values = [val.strip() for val in match.group(3).split(",")]
            return ("insert", table, columns, values)
        
        match = re.match(r"insert into (\w+) values \((.+)\)", sql, re.IGNORECASE)
        if match:
            table = match.group(1)
            values = [val.strip() for val in match.group(2).split(",")]
            return ("insert", table, None, values)
        
        raise InvalidSQLStatementError("Invalid INSERT statement")

    def _parse_select(self, sql):
        match = re.match(r"select (.+) from (\w+)( where (.+))?", sql, re.IGNORECASE)
        if not match:
            raise InvalidSQLStatementError("Invalid SELECT statement")
        columns = [col.strip() for col in match.group(1).split(",")]
        table = match.group(2)
        where_clause = match.group(4)
        return ("select", table, columns, where_clause)

    def _parse_update(self, sql):
        match = re.match(r"update (\w+) set (.+?)( where (.+))?$", sql, re.IGNORECASE)
        if not match:
            raise InvalidSQLStatementError("Invalid UPDATE statement")
        table = match.group(1)
        set_clause = [clause.strip() for clause in match.group(2).split(",")]
        where_clause = match.group(4)
        return ("update", table, set_clause, where_clause)

    def _parse_delete(self, sql):
        match = re.match(r"delete from (\w+)( where (.+))?", sql, re.IGNORECASE)
        if not match:
            raise InvalidSQLStatementError("Invalid DELETE statement")
        table = match.group(1)
        where_clause = match.group(3)
        return ("delete", table, where_clause)