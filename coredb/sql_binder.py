"""Structural parameter binding for CoreDb SQL query objects."""

from __future__ import annotations

from collections.abc import Sequence

from coredb.exceptions import ParameterBindingError
from coredb.query_objects import (DeleteQuery, InsertQuery, Query, SelectQuery,
                                  UpdateQuery)
from coredb.sql_ast import (BoundParameterExpression, PlaceholderExpression,
                            ScalarExpression, ScalarValue)
from coredb.sql_predicate_parser import SQLPredicateParser


class SQLBinder:
    """Bind validated scalar parameters without rewriting SQL text."""

    _SCALAR_TYPES = (str, int, float, bool)

    def bind(
        self,
        query: Query,
        params: Sequence[ScalarValue] = (),
    ) -> Query:
        """Return an executable query with parameters bound to value nodes."""

        values = self._validate_params(params)
        if isinstance(query, InsertQuery):
            return self._bind_insert(query, values)
        if isinstance(query, UpdateQuery):
            return self._bind_update(query, values)
        if isinstance(query, SelectQuery):
            return self._bind_select(query, values)
        if isinstance(query, DeleteQuery):
            return self._bind_delete(query, values)
        if values:
            operation = type(query).__name__.removesuffix("Query").upper()
            raise ParameterBindingError(
                f"Parameters are not supported for {operation} statements yet"
            )
        return query

    def _bind_insert(
        self,
        query: InsertQuery,
        values: tuple[ScalarValue, ...],
    ) -> InsertQuery:
        placeholders = [
            expression
            for row in query.values
            for expression in row
            if isinstance(expression, PlaceholderExpression)
        ]
        self._validate_placeholder_arity("INSERT", placeholders, values)

        if not placeholders:
            return query

        bound_rows = []
        for row in query.values:
            bound_rows.append(
                tuple(self._bind_expression(expression, values) for expression in row)
            )

        return InsertQuery(
            query.table,
            list(query.columns) if query.columns is not None else None,
            bound_rows,
        )

    def _bind_update(
        self,
        query: UpdateQuery,
        values: tuple[ScalarValue, ...],
    ) -> UpdateQuery:
        assignment_placeholders = [
            expression
            for expression in query.set_clause.values()
            if isinstance(expression, PlaceholderExpression)
        ]
        where_ast = self._parse_where(
            query.where_clause,
            placeholder_offset=len(assignment_placeholders),
        )
        placeholders = assignment_placeholders + self._find_placeholders(where_ast)
        self._validate_placeholder_arity("UPDATE", placeholders, values)

        return UpdateQuery(
            query.table,
            {
                column: self._bind_expression(expression, values)
                for column, expression in query.set_clause.items()
            },
            query.where_clause,
            self._bind_predicate(where_ast, values),
        )

    def _bind_select(
        self,
        query: SelectQuery,
        values: tuple[ScalarValue, ...],
    ) -> SelectQuery:
        where_ast = query.where_ast or self._parse_where(query.where_clause)
        placeholders = self._find_placeholders(where_ast)
        self._validate_placeholder_arity("SELECT", placeholders, values)
        if where_ast is None:
            return query
        return SelectQuery(
            query.table,
            list(query.columns),
            query.join_type,
            query.join_table,
            query.join_condition,
            query.where_clause,
            query.order_by,
            query.order_direction,
            query.limit,
            query.offset,
            self._bind_predicate(where_ast, values),
        )

    def _bind_delete(
        self,
        query: DeleteQuery,
        values: tuple[ScalarValue, ...],
    ) -> DeleteQuery:
        where_ast = query.where_ast or self._parse_where(query.where_clause)
        placeholders = self._find_placeholders(where_ast)
        self._validate_placeholder_arity("DELETE", placeholders, values)
        if where_ast is None:
            return query
        return DeleteQuery(
            query.table,
            query.where_clause,
            self._bind_predicate(where_ast, values),
        )

    @staticmethod
    def _parse_where(
        where_clause: str | None,
        placeholder_offset: int = 0,
    ) -> dict | None:
        if where_clause is None:
            return None
        return SQLPredicateParser().parse(
            where_clause,
            allow_placeholders=True,
            placeholder_offset=placeholder_offset,
        )

    @classmethod
    def _find_placeholders(cls, value: object) -> list[PlaceholderExpression]:
        if isinstance(value, PlaceholderExpression):
            return [value]
        if isinstance(value, dict):
            placeholders = []
            for child in value.values():
                placeholders.extend(cls._find_placeholders(child))
            return placeholders
        if isinstance(value, (list, tuple)):
            placeholders = []
            for child in value:
                placeholders.extend(cls._find_placeholders(child))
            return placeholders
        return []

    @classmethod
    def _bind_predicate(
        cls,
        value: object,
        values: tuple[ScalarValue, ...],
    ) -> object:
        if isinstance(value, PlaceholderExpression):
            return cls._bind_expression(value, values)
        if isinstance(value, dict):
            return {
                key: cls._bind_predicate(child, values)
                for key, child in value.items()
            }
        if isinstance(value, list):
            return [cls._bind_predicate(child, values) for child in value]
        if isinstance(value, tuple):
            return tuple(cls._bind_predicate(child, values) for child in value)
        return value

    @staticmethod
    def _bind_expression(
        expression: ScalarExpression,
        values: tuple[ScalarValue, ...],
    ) -> ScalarExpression:
        if isinstance(expression, PlaceholderExpression):
            return BoundParameterExpression(
                values[expression.index],
                expression.index,
                expression.source_position,
            )
        return expression

    @staticmethod
    def _validate_placeholder_arity(
        operation: str,
        placeholders: list[PlaceholderExpression],
        values: tuple[ScalarValue, ...],
    ) -> None:
        expected_indices = list(range(len(placeholders)))
        actual_indices = [placeholder.index for placeholder in placeholders]
        if actual_indices != expected_indices:
            raise ParameterBindingError(
                f"{operation} statement contains invalid placeholder ordering"
            )

        if len(values) != len(placeholders):
            expected_label = (
                "parameter" if len(placeholders) == 1 else "parameters"
            )
            provided_verb = "was" if len(values) == 1 else "were"
            raise ParameterBindingError(
                f"{operation} statement expects {len(placeholders)} "
                f"{expected_label} but {len(values)} {provided_verb} provided"
            )

    @classmethod
    def _validate_params(
        cls, params: Sequence[ScalarValue]
    ) -> tuple[ScalarValue, ...]:
        if isinstance(params, (str, bytes, bytearray)) or not isinstance(
            params, Sequence
        ):
            raise ParameterBindingError(
                "Parameters must be provided as a non-string sequence"
            )

        values = tuple(params)
        for index, value in enumerate(values):
            if value is not None and type(value) not in cls._SCALAR_TYPES:
                raise ParameterBindingError(
                    f"Parameter {index + 1} has unsupported type "
                    f"'{type(value).__name__}'; expected str, int, float, "
                    "bool, or None"
                )
        return values
