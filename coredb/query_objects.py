from typing import List, Optional

class Query:
    """Base class for all query types."""
    pass


class SelectQuery(Query):
    def __init__(self, table: str, columns: List[str], join_type: Optional[str] = None, 
                 join_table: Optional[str] = None, join_condition: Optional[str] = None, 
                 where_clause: Optional[str] = None):
        self.table = table
        self.columns = columns
        self.join_type = join_type
        self.join_table = join_table
        self.join_condition = join_condition
        self.where_clause = where_clause

    def __repr__(self):
        return (f"SelectQuery(table={self.table}, columns={self.columns}, join_type={self.join_type}, "
                f"join_table={self.join_table}, join_condition={self.join_condition}, "
                f"where_clause={self.where_clause})")
    
    def __eq__(self, value):
        if not isinstance(value, SelectQuery):
            return False
        return (
            self.table == value.table and
            self.columns == value.columns and
            self.join_type == value.join_type and
            self.join_table == value.join_table and
            self.join_condition == value.join_condition and
            self.where_clause == value.where_clause
        )

# You can add other query objects here, such as:
class InsertQuery(Query):
    def __init__(self, table: str, columns: Optional[List[str]], values: List[List[Optional[str]]]):
        self.table = table
        self.columns = columns
        self.values = values

    def __repr__(self):
        return f"InsertQuery(table={self.table}, columns={self.columns}, values={self.values})"
    
    def __eq__(self, value):
        if not isinstance(value, InsertQuery):
            return False
        return (
            self.table == value.table and
            self.columns == value.columns and
            self.values == value.values
        )

class UpdateQuery(Query):
    def __init__(self, table: str, set_clause: dict, where_clause: Optional[str] = None):
        self.table = table
        self.set_clause = set_clause
        self.where_clause = where_clause

    def __repr__(self):
        return f"UpdateQuery(table={self.table}, set_clause={self.set_clause}, where_clause={self.where_clause})"
    
    def __eq__(self, value):
        if not isinstance(value, UpdateQuery):
            return False
        return (
            self.table == value.table and
            self.set_clause == value.set_clause and
            self.where_clause == value.where_clause
        )

class DeleteQuery(Query):
    def __init__(self, table: str, where_clause: Optional[str] = None):
        self.table = table
        self.where_clause = where_clause

    def __repr__(self):
        return f"DeleteQuery(table={self.table}, where_clause={self.where_clause})"
    
    def __eq__(self, value):
        if not isinstance(value, DeleteQuery):
            return False
        return (
            self.table == value.table and
            self.where_clause == value.where_clause
        )
    

class CreateIndexQuery(Query):
    def __init__(self, table_name: str, column_name: str):
        self.table_name = table_name
        self.column_name = column_name

    def __repr__(self):
        return f"CreateIndexQuery(table_name={self.table_name}, column_name={self.column_name})"
    
    def __eq__(self, other):
        if not isinstance(other, CreateIndexQuery):
            return False
        return (
            self.table_name == other.table_name and
            self.column_name == other.column_name
        )
    
class DropIndexQuery(Query):
    def __init__(self, index_name: str, column_name: str):
        self.index_name = index_name
        self.column_name = column_name

    def __repr__(self):
        return f"DropIndexQuery(table_name={self.table_name}, column_name={self.column_name})"
    
    def __eq__(self, other):
        if not isinstance(other, DropIndexQuery):
            return False
        return (
            self.index_name == other.index_name and
            self.column_name == other.column_name
        )
    
class CreateTableQuery(Query):
    def __init__(self, table_name: str, columns: List[str], primary_key: Optional[str] = None):
        self.table_name = table_name
        self.columns = columns
        self.primary_key = primary_key

    def __repr__(self):
        return (f"CreateTableQuery(table_name={self.table_name}, columns={self.columns}, "
                f"primary_key={self.primary_key})")
    
    def __eq__(self, other):
        if not isinstance(other, CreateTableQuery):
            return False
        return (
            self.table_name == other.table_name and
            self.columns == other.columns and
            self.primary_key == other.primary_key
        )

class CreateTableQuery(Query):
    def __init__(self, table_name: str, columns: List[str], primary_key: Optional[str] = None):
        self.table_name = table_name
        self.columns = columns
        self.primary_key = primary_key

    def __repr__(self):
        return (f"CreateTableQuery(table_name={self.table_name}, columns={self.columns}, "
                f"primary_key={self.primary_key})")
    
    def __eq__(self, other):
        if not isinstance(other, CreateTableQuery):
            return False
        return (
            self.table_name == other.table_name and
            self.columns == other.columns and
            self.primary_key == other.primary_key
        )
    
class DropTableQuery(Query):
    def __init__(self, table_name: str):
        self.table_name = table_name

    def __repr__(self):
        return f"DropTableQuery(table_name={self.table_name})"
    
    def __eq__(self, other):
        if not isinstance(other, DropTableQuery):
            return False
        return (
            self.table_name == other.table_name
        )
    
class BeginTransactionQuery(Query):
    def __repr__(self):
        return "BeginTransactionQuery()"
    
    def __eq__(self, other):
        return isinstance(other, BeginTransactionQuery)
    
class CommitTransactionQuery(Query):
    def __repr__(self):
        return "CommitTransactionQuery()"
    
    def __eq__(self, other):
        return isinstance(other, CommitTransactionQuery)

class RollbackTransactionQuery(Query):
    def __repr__(self):
        return "RollbackTransactionQuery()"
    
    def __eq__(self, other):
        return isinstance(other, RollbackTransactionQuery)
    
class ColumnDefinition:
    def __init__(self, name: str, column_type: type, is_primary_key: bool = False, is_not_null: bool = False):
        self.name = name
        self.column_type = column_type
        self.is_primary_key = is_primary_key
        self.is_not_null = is_not_null

    def __repr__(self):
        return (f"ColumnDefinition(name={self.name}, column_type={self.column_type.__name__}, "
                f"is_primary_key={self.is_primary_key}, is_not_null={self.is_not_null})")
    
    def __eq__(self, value):
        if not isinstance(value, ColumnDefinition):
            return False
        return (
            self.name == value.name and
            self.column_type == value.column_type and
            self.is_primary_key == value.is_primary_key and
            self.is_not_null == value.is_not_null
        )
