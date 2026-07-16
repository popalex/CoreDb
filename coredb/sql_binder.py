"""Structural parameter binding for CoreDb SQL query objects."""

from __future__ import annotations

from collections.abc import Sequence

from coredb.exceptions import ParameterBindingError
from coredb.query_objects import InsertQuery, Query
from coredb.sql_ast import (BoundParameterExpression, PlaceholderExpression,
                            ScalarValue)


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
        if not isinstance(query, InsertQuery):
            if values:
                operation = type(query).__name__.removesuffix("Query").upper()
                raise ParameterBindingError(
                    f"Parameters are not supported for {operation} statements yet"
                )
            return query

        placeholders = [
            expression
            for row in query.values
            for expression in row
            if isinstance(expression, PlaceholderExpression)
        ]
        expected_indices = list(range(len(placeholders)))
        actual_indices = [placeholder.index for placeholder in placeholders]
        if actual_indices != expected_indices:
            raise ParameterBindingError(
                "INSERT statement contains invalid placeholder ordering"
            )

        if len(values) != len(placeholders):
            expected_label = (
                "parameter" if len(placeholders) == 1 else "parameters"
            )
            provided_verb = "was" if len(values) == 1 else "were"
            raise ParameterBindingError(
                f"INSERT statement expects {len(placeholders)} {expected_label} "
                f"but {len(values)} {provided_verb} provided"
            )

        if not placeholders:
            return query

        bound_rows = []
        for row in query.values:
            bound_row = []
            for expression in row:
                if isinstance(expression, PlaceholderExpression):
                    bound_row.append(
                        BoundParameterExpression(
                            values[expression.index],
                            expression.index,
                            expression.source_position,
                        )
                    )
                else:
                    bound_row.append(expression)
            bound_rows.append(tuple(bound_row))

        return InsertQuery(
            query.table,
            list(query.columns) if query.columns is not None else None,
            bound_rows,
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
