import pytest

from coredb.exceptions import ParameterBindingError, SQLParserError
from coredb.query_objects import DeleteQuery, InsertQuery, SelectQuery, UpdateQuery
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


def test_binds_update_assignments_into_fresh_ast(binder: SQLBinder) -> None:
    query = SQLParser().parse(
        "UPDATE items SET name=?, note='fixed', score=? WHERE id=1"
    )

    bound = binder.bind(query, ("updated", 2.5))

    assert isinstance(bound, UpdateQuery)
    assert bound is not query
    assert bound.literal_set_clause() == {
        "name": "updated",
        "note": "fixed",
        "score": 2.5,
    }
    assert isinstance(bound.set_clause["name"], BoundParameterExpression)
    assert isinstance(bound.set_clause["note"], LiteralExpression)
    assert isinstance(bound.set_clause["score"], BoundParameterExpression)
    assert isinstance(query.set_clause["name"], PlaceholderExpression)
    assert isinstance(query.set_clause["score"], PlaceholderExpression)


def test_binds_update_placeholders_in_statement_order(binder: SQLBinder) -> None:
    query = SQLParser().parse(
        "UPDATE items SET name=?, score=? WHERE id=? AND status IN (?, ?)"
    )

    bound = binder.bind(query, ("updated", 2.5, 7, "open", "held"))

    assert bound.set_clause["name"].index == 0
    assert bound.set_clause["score"].index == 1
    assert bound.where_ast["left"]["right"].index == 2
    assert [value.index for value in bound.where_ast["right"]["right"]] == [3, 4]


def test_binds_select_and_delete_predicates(binder: SQLBinder) -> None:
    select = SQLParser().parse(
        "SELECT * FROM items WHERE id=? AND score BETWEEN ? AND ?"
    )
    delete = SQLParser().parse("DELETE FROM items WHERE status=?")

    bound_select = binder.bind(select, (7, 1.5, 9.5))
    bound_delete = binder.bind(delete, ("closed",))

    assert isinstance(bound_select, SelectQuery)
    assert bound_select.where_ast["left"]["right"].value == 7
    assert bound_select.where_ast["right"]["right"][0].value == 1.5
    assert bound_select.where_ast["right"]["right"][1].value == 9.5
    assert isinstance(bound_delete, DeleteQuery)
    assert bound_delete.where_ast["right"].value == "closed"


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ((), "UPDATE statement expects 2 parameters but 0 were provided"),
        ((1,), "UPDATE statement expects 2 parameters but 1 was provided"),
        ((1, 2, 3), "UPDATE statement expects 2 parameters but 3 were provided"),
    ],
)
def test_rejects_update_parameter_count_mismatch(
    binder: SQLBinder, params: tuple, message: str
) -> None:
    query = SQLParser().parse("UPDATE items SET name=?, score=? WHERE id=1")

    with pytest.raises(ParameterBindingError, match=message):
        binder.bind(query, params)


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


def test_rejects_parameters_without_select_placeholders(
    binder: SQLBinder,
) -> None:
    query = SelectQuery("items", ["*"])

    with pytest.raises(
        ParameterBindingError,
        match="SELECT statement expects 0 parameters but 1 was provided",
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
