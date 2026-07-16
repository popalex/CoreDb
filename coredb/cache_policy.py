"""Value-retention policy shared by SQL caches."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from coredb.query_objects import (
    DeleteQuery,
    ExplainQuery,
    InsertQuery,
    Query,
    SelectQuery,
    UpdateQuery,
)
from coredb.sql_ast import (
    BoundParameterExpression,
    LiteralExpression,
    PlaceholderExpression,
)


def predicate_contains_values(predicate: object) -> bool:
    """Return whether a predicate AST contains literal or bound values."""
    if isinstance(predicate, PlaceholderExpression):
        return False
    if isinstance(predicate, BoundParameterExpression):
        return True
    if isinstance(predicate, dict):
        operator = predicate.get("op")
        if operator in {"AND", "OR"}:
            return predicate_contains_values(
                predicate.get("left")
            ) or predicate_contains_values(predicate.get("right"))
        if operator == "NOT":
            return predicate_contains_values(predicate.get("expr"))
        if operator in {"IS NULL", "IS NOT NULL"}:
            return False
        return "right" in predicate and predicate_contains_values(
            predicate["right"]
        )
    if isinstance(predicate, Sequence) and not isinstance(
        predicate, (str, bytes, bytearray)
    ):
        return any(predicate_contains_values(value) for value in predicate)
    return True


def query_contains_values(query: Query) -> bool:
    """Return whether retaining a parsed query would retain submitted values."""
    if isinstance(query, InsertQuery):
        return any(
            isinstance(value, (LiteralExpression, BoundParameterExpression))
            for row in query.values
            for value in row
        )
    if isinstance(query, UpdateQuery):
        if any(
            isinstance(value, (LiteralExpression, BoundParameterExpression))
            for value in query.set_clause.values()
        ):
            return True
        if query.where_clause is not None and query.where_ast is None:
            return True
        return (
            query.where_ast is not None
            and predicate_contains_values(query.where_ast)
        )
    if isinstance(query, (SelectQuery, DeleteQuery)):
        if isinstance(query, SelectQuery) and (
            query.limit is not None or query.offset is not None
        ):
            return True
        return (
            query.where_ast is not None
            and predicate_contains_values(query.where_ast)
        )
    if isinstance(query, ExplainQuery):
        return query_contains_values(query.explained_query)
    return False


def plan_contains_values(plan: Any) -> bool:
    """Return whether retaining a query plan would retain submitted values."""
    where_ast = getattr(plan, "where_ast", None)
    return where_ast is not None and predicate_contains_values(where_ast)
