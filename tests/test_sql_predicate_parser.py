import pytest

from coredb.exceptions import WhereClauseError
from coredb.sql_predicate_parser import SQLPredicateParser


@pytest.fixture
def parser() -> SQLPredicateParser:
    return SQLPredicateParser()


def test_parses_comparison_and_logical_precedence(parser: SQLPredicateParser) -> None:
    assert parser.parse("age > 18 OR active = TRUE AND deleted != NULL") == {
        "op": "OR",
        "left": {"op": ">", "left": "age", "right": 18},
        "right": {
            "op": "AND",
            "left": {"op": "=", "left": "active", "right": True},
            "right": {"op": "!=", "left": "deleted", "right": None},
        },
    }


def test_parses_parentheses_and_not(parser: SQLPredicateParser) -> None:
    assert parser.parse("NOT (age < 18 OR status = 'blocked')") == {
        "op": "NOT",
        "expr": {
            "op": "OR",
            "left": {"op": "<", "left": "age", "right": 18},
            "right": {"op": "=", "left": "status", "right": "blocked"},
        },
    }


def test_parses_between_without_splitting_its_and(parser: SQLPredicateParser) -> None:
    assert parser.parse("score BETWEEN -1.5 AND +10") == {
        "op": "BETWEEN",
        "left": "score",
        "right": (-1.5, 10),
    }


def test_parses_in_values_with_quoted_commas(parser: SQLPredicateParser) -> None:
    assert parser.parse("status IN ('Doe, Jane', 'a = b', NULL)") == {
        "op": "IN",
        "left": "status",
        "right": ["Doe, Jane", "a = b", None],
    }


def test_parses_qualified_and_quoted_columns(parser: SQLPredicateParser) -> None:
    assert parser.parse('"user data"."display name" LIKE \'A%\'') == {
        "op": "LIKE",
        "left": "user data.display name",
        "right": "A%",
    }


def test_preserves_escaped_quotes_and_whitespace(parser: SQLPredicateParser) -> None:
    assert parser.parse("note = 'a   b, it''s exact'") == {
        "op": "=",
        "left": "note",
        "right": "a   b, it's exact",
    }


@pytest.mark.parametrize(
    "expression",
    [
        "",
        "age",
        "age =",
        "= 1",
        "age IN ()",
        "age IN (1,)",
        "age BETWEEN 1",
        "age BETWEEN 1 AND",
        "(age = 1",
        "age = 1 trailing",
        "age = 1; status = 'active'",
    ],
)
def test_rejects_malformed_or_trailing_input(
    parser: SQLPredicateParser, expression: str
) -> None:
    with pytest.raises(WhereClauseError):
        parser.parse(expression)


def test_rejects_placeholders_until_binder_exists(parser: SQLPredicateParser) -> None:
    with pytest.raises(WhereClauseError, match="WHERE placeholders"):
        parser.parse("id = ?")


def test_parses_ordered_placeholders_for_structural_binding(
    parser: SQLPredicateParser,
) -> None:
    ast = parser.parse(
        "id = ? AND score BETWEEN ? AND ?",
        allow_placeholders=True,
        placeholder_offset=2,
    )

    assert ast["left"]["right"].index == 2
    assert ast["right"]["right"][0].index == 3
    assert ast["right"]["right"][1].index == 4
