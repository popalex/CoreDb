import pytest

from coredb.exceptions import ParameterBindingError, SQLParserError
from coredb.query_objects import InsertQuery, SelectQuery
from coredb.sql_ast import (BoundParameterExpression, LiteralExpression,
                            PlaceholderExpression)
from coredb.sql_binder import SQLBinder
from coredb.sql_parser import SQLParser


@pytest.fixture
def binder() -> SQLBinder:
    return SQLBinder()


def test_binds_insert_placeholders_into_fresh_ast(binder: SQLBinder) -> None:
    query = SQLParser().parse(
        "INSERT INTO items VALUES (?, 'fixed'), (?, ?)"
    )

    bound = binder.bind(query, (1, 2, "third"))

    assert isinstance(bound, InsertQuery)
    assert bound is not query
    assert bound.literal_values() == [(1, "fixed"), (2, "third")]
    assert isinstance(bound.values[0][0], BoundParameterExpression)
    assert isinstance(bound.values[0][1], LiteralExpression)
    assert isinstance(bound.values[1][0], BoundParameterExpression)
    assert isinstance(bound.values[1][1], BoundParameterExpression)
    assert [bound.values[0][0].index, bound.values[1][0].index,
            bound.values[1][1].index] == [0, 1, 2]

    assert isinstance(query.values[0][0], PlaceholderExpression)
    assert isinstance(query.values[1][0], PlaceholderExpression)
    assert isinstance(query.values[1][1], PlaceholderExpression)


def test_literal_insert_without_parameters_is_reused(binder: SQLBinder) -> None:
    query = SQLParser().parse("INSERT INTO items VALUES (1, 'literal')")

    assert binder.bind(query) is query


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ((), "expects 2 parameters but 0 were provided"),
        ((1,), "expects 2 parameters but 1 was provided"),
        ((1, 2, 3), "expects 2 parameters but 3 were provided"),
    ],
)
def test_rejects_insert_parameter_count_mismatch(
    binder: SQLBinder, params: tuple, message: str
) -> None:
    query = SQLParser().parse("INSERT INTO items VALUES (?, ?)")

    with pytest.raises(ParameterBindingError, match=message):
        binder.bind(query, params)


def test_rejects_parameters_when_insert_has_no_placeholders(
    binder: SQLBinder,
) -> None:
    query = SQLParser().parse("INSERT INTO items VALUES (1)")

    with pytest.raises(ParameterBindingError, match="expects 0 parameters"):
        binder.bind(query, (1,))


@pytest.mark.parametrize("value", [b"bytes", ["list"], {"set"}, {"key": "value"}])
def test_rejects_non_scalar_parameter_types(
    binder: SQLBinder, value: object
) -> None:
    query = SQLParser().parse("INSERT INTO items VALUES (?)")

    with pytest.raises(
        ParameterBindingError,
        match=f"unsupported type '{type(value).__name__}'",
    ):
        binder.bind(query, (value,))


@pytest.mark.parametrize("params", ["value", b"value", iter(["value"])])
def test_rejects_invalid_parameter_containers(
    binder: SQLBinder, params: object
) -> None:
    query = SQLParser().parse("INSERT INTO items VALUES (?)")

    with pytest.raises(ParameterBindingError, match="non-string sequence"):
        binder.bind(query, params)  # type: ignore[arg-type]


def test_rejects_parameters_for_unmigrated_statement_types(
    binder: SQLBinder,
) -> None:
    query = SelectQuery("items", ["*"])

    with pytest.raises(
        ParameterBindingError,
        match="not supported for SELECT statements yet",
    ):
        binder.bind(query, (1,))

    assert binder.bind(query) is query


def test_rejects_invalid_placeholder_ordering(binder: SQLBinder) -> None:
    query = InsertQuery(
        "items",
        None,
        [(PlaceholderExpression(1, 10),)],
    )

    with pytest.raises(ParameterBindingError, match="placeholder ordering"):
        binder.bind(query, (1,))


def test_binding_error_uses_parser_error_hierarchy() -> None:
    assert issubclass(ParameterBindingError, SQLParserError)
