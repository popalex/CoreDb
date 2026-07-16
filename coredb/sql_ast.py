"""Typed SQL expression nodes shared by parsers and binders."""

from __future__ import annotations

from dataclasses import dataclass, field


ScalarValue = str | int | float | bool | None


@dataclass(frozen=True, slots=True)
class LiteralExpression:
    """A scalar value written directly in a SQL statement."""

    value: ScalarValue
    source_position: int = field(default=-1, compare=False)


@dataclass(frozen=True, slots=True)
class PlaceholderExpression:
    """A positional value placeholder awaiting structural binding."""

    index: int
    source_position: int = field(compare=False)


@dataclass(frozen=True, slots=True)
class BoundParameterExpression:
    """A validated parameter bound to one positional placeholder."""

    value: ScalarValue
    index: int
    source_position: int = field(compare=False)


ScalarExpression = (
    LiteralExpression | PlaceholderExpression | BoundParameterExpression
)
ExecutionValue = ScalarValue | BoundParameterExpression
