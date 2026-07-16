"""Structural parameter binding for CoreDb SQL query objects."""

from __future__ import annotations

from collections.abc import Sequence

from coredb.exceptions import ParameterBindingError
from coredb.query_objects import InsertQuery, Query, UpdateQuery
from coredb.sql_ast import (BoundParameterExpression, PlaceholderExpression,
                            ScalarExpression, ScalarValue)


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
        placeholders = [
            expression
            for expression in query.set_clause.values()
            if isinstance(expression, PlaceholderExpression)
        ]
        self._validate_placeholder_arity("UPDATE", placeholders, values)

        if not placeholders:
            return query

        return UpdateQuery(
            query.table,
            {
                column: self._bind_expression(expression, values)
                for column, expression in query.set_clause.items()
            },
            query.where_clause,
        )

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
