from collections.abc import Sequence
from typing import Any, List, Optional

from coredb.exceptions import InvalidSQLStatementError
from coredb.sql_ast import (BoundParameterExpression, ExecutionValue,
                            LiteralExpression, PlaceholderExpression,
                            ScalarExpression, ScalarValue)

class Query:
    """Base class for all query types."""
    pass


class SelectQuery(Query):
    def __init__(self, table: str, columns: List[str], join_type: Optional[str] = None, 
                 join_table: Optional[str] = None, join_condition: Optional[str] = None, 
                 where_clause: Optional[str] = None, order_by: Optional[str] = None,
                 order_direction: str = 'ASC', limit: Optional[int] = None, 
                 offset: Optional[int] = None,
                 where_ast: Optional[dict[str, Any]] = None):
        self.table = table
        self.columns = columns
        self.join_type = join_type
        self.join_table = join_table
        self.join_condition = join_condition
        self.where_clause = where_clause
        self.order_by = order_by
        self.order_direction = order_direction.upper()
        self.limit = limit
        self.offset = offset
        self.where_ast = where_ast

    def __repr__(self):
        return (f"SelectQuery(table={self.table}, columns={self.columns}, join_type={self.join_type}, "
                f"join_table={self.join_table}, join_condition={self.join_condition}, "
                f"where_clause={self.where_clause}, order_by={self.order_by}, "
                f"order_direction={self.order_direction}, limit={self.limit}, "
                f"offset={self.offset}, where_ast={self.where_ast})")
    
    def __eq__(self, value):
        if not isinstance(value, SelectQuery):
            return False
        return (
            self.table == value.table and
            self.columns == value.columns and
            self.join_type == value.join_type and
            self.join_table == value.join_table and
            self.join_condition == value.join_condition and
            self.where_clause == value.where_clause and
            self.order_by == value.order_by and
            self.order_direction == value.order_direction and
            self.limit == value.limit and
            self.offset == value.offset and
            self.where_ast == value.where_ast
        )

# You can add other query objects here, such as:
class InsertQuery(Query):
    def __init__(
        self,
        table: str,
        columns: Optional[List[str]],
        values: Sequence[Sequence[ScalarExpression | ScalarValue]],
    ):
        self.table = table
        self.columns = columns
        self.values = [
            tuple(
                value
                if isinstance(
                    value,
                    (
                        LiteralExpression,
                        PlaceholderExpression,
                        BoundParameterExpression,
                    ),
                )
                else LiteralExpression(value)
                for value in row
            )
            for row in values
        ]

    def literal_values(self) -> list[tuple[ScalarValue, ...]]:
        """Resolve literal rows, rejecting placeholders until binding exists."""

        return [
            tuple(
                value.value
                if isinstance(value, BoundParameterExpression)
                else value
                for value in row
            )
            for row in self.execution_values()
        ]

    def execution_values(self) -> list[tuple[ExecutionValue, ...]]:
        """Materialize rows while retaining bound-parameter provenance."""

        rows: list[tuple[ExecutionValue, ...]] = []
        for row in self.values:
            resolved_row: list[ExecutionValue] = []
            for expression in row:
                if isinstance(expression, PlaceholderExpression):
                    raise InvalidSQLStatementError(
                        f"Parameter placeholder {expression.index + 1} is not bound"
                    )
                if isinstance(expression, BoundParameterExpression):
                    resolved_row.append(expression)
                else:
                    resolved_row.append(expression.value)
            rows.append(tuple(resolved_row))
        return rows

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
    def __init__(self, table: str, set_clause: dict, where_clause: Optional[str] = None,
                 where_ast: Optional[dict[str, Any]] = None):
        self.table = table
        self.set_clause = {
            column: value
            if isinstance(
                value,
                (
                    LiteralExpression,
                    PlaceholderExpression,
                    BoundParameterExpression,
                ),
            )
            else LiteralExpression(value)
            for column, value in set_clause.items()
        }
        self.where_clause = where_clause
        self.where_ast = where_ast

    def literal_set_clause(self) -> dict[str, ScalarValue]:
        """Resolve assignment literals, rejecting unbound placeholders."""

        return {
            column: value.value
            if isinstance(value, BoundParameterExpression)
            else value
            for column, value in self.execution_set_clause().items()
        }

    def execution_set_clause(self) -> dict[str, ExecutionValue]:
        """Materialize assignments while retaining parameter provenance."""

        resolved: dict[str, ExecutionValue] = {}
        for column, expression in self.set_clause.items():
            if isinstance(expression, PlaceholderExpression):
                raise InvalidSQLStatementError(
                    f"Parameter placeholder {expression.index + 1} is not bound"
                )
            if isinstance(expression, BoundParameterExpression):
                resolved[column] = expression
            else:
                resolved[column] = expression.value
        return resolved

    def __repr__(self):
        return (f"UpdateQuery(table={self.table}, set_clause={self.set_clause}, "
                f"where_clause={self.where_clause}, where_ast={self.where_ast})")
    
    def __eq__(self, value):
        if not isinstance(value, UpdateQuery):
            return False
        return (
            self.table == value.table and
            self.set_clause == value.set_clause and
            self.where_clause == value.where_clause and
            self.where_ast == value.where_ast
        )

class DeleteQuery(Query):
    def __init__(self, table: str, where_clause: Optional[str] = None,
                 where_ast: Optional[dict[str, Any]] = None):
        self.table = table
        self.where_clause = where_clause
        self.where_ast = where_ast

    def __repr__(self):
        return (f"DeleteQuery(table={self.table}, where_clause={self.where_clause}, "
                f"where_ast={self.where_ast})")
    
    def __eq__(self, value):
        if not isinstance(value, DeleteQuery):
            return False
        return (
            self.table == value.table and
            self.where_clause == value.where_clause and
            self.where_ast == value.where_ast
        )
    

class CreateIndexQuery(Query):
    def __init__(self, table: str, index:str, column: str):
        self.table = table
        self.index = index
        self.column = column

    def __repr__(self):
        return f"CreateIndexQuery(table={self.table}, index={self.index}, column={self.column})"
    
    def __eq__(self, other):
        if not isinstance(other, CreateIndexQuery):
            return False
        return (
            self.table == other.table and
            self.index == other.index and
            self.column == other.column
        )
    
# We don't support index names yet, so we don't include it in the constructor
# but we can add it in the future if needed.
# 
#TODO: Add index name to CreateIndexQuery and DropIndexQuery
class DropIndexQuery(Query):
    def __init__(self, table:str, index: str):
        self.table = table
        self.index = index

    def __repr__(self):
        return f"DropIndexQuery(table={self.table}, index={self.index})"
    
    def __eq__(self, other):
        if not isinstance(other, DropIndexQuery):
            return False
        return (
            self.table == other.table and
            self.index == other.index
        )
    
class CreateTableQuery(Query):
    def __init__(self, table: str, columns: List[str], primary_key: Optional[str] = None):
        self.table = table
        self.columns = columns
        self.primary_key = primary_key

    def __repr__(self):
        return (f"CreateTableQuery(table={self.table}, columns={self.columns}, "
                f"primary_key={self.primary_key})")
    
    def __eq__(self, other):
        if not isinstance(other, CreateTableQuery):
            return False
        return (
            self.table == other.table and
            self.columns == other.columns and
            self.primary_key == other.primary_key
        )

class CreateTableQuery(Query):
    def __init__(self, table: str, columns: List[str], primary_key: Optional[str] = None):
        self.table = table
        self.columns = columns
        self.primary_key = primary_key

    def __repr__(self):
        return (f"CreateTableQuery(table={self.table}, columns={self.columns}, "
                f"primary_key={self.primary_key})")
    
    def __eq__(self, other):
        if not isinstance(other, CreateTableQuery):
            return False
        return (
            self.table == other.table and
            self.columns == other.columns and
            self.primary_key == other.primary_key
        )
    
class DropTableQuery(Query):
    def __init__(self, table: str):
        self.table = table

    def __repr__(self):
        return f"DropTableQuery(table={self.table})"
    
    def __eq__(self, other):
        if not isinstance(other, DropTableQuery):
            return False
        return (
            self.table == other.table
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


class ExplainQuery(Query):
    """Query to explain the execution plan of another query."""
    def __init__(self, explained_query: Query, sql: str):
        self.explained_query = explained_query
        self.sql = sql  # Original SQL being explained
    
    def __repr__(self):
        return f"ExplainQuery(query={self.explained_query})"
    
    def __eq__(self, other):
        return isinstance(other, ExplainQuery) and self.explained_query == other.explained_query
    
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
