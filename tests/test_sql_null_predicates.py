import pytest

from coredb import Database
from coredb.exceptions import WhereClauseError
from coredb.sql_predicate_parser import SQLPredicateParser


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "sql_null_predicates.db"),
        enable_backups=False,
    )
    database.execute(
        "CREATE TABLE records (id int PRIMARY KEY, value str, marker str)"
    )
    database.execute(
        "INSERT INTO records VALUES "
        "(1, NULL, 'one'), (2, 'alpha', 'two'), (3, 'beta', 'three')"
    )
    return database


@pytest.mark.parametrize(
    ("predicate", "expected"),
    [
        ("value IS NULL", {"op": "IS NULL", "left": "value"}),
        (
            'records."value" IS NOT NULL',
            {"op": "IS NOT NULL", "left": "records.value"},
        ),
    ],
)
def test_parser_builds_structural_null_predicates(
    predicate: str,
    expected: dict,
) -> None:
    assert SQLPredicateParser().parse(predicate) == expected


@pytest.mark.parametrize(
    "predicate",
    [
        "value IS",
        "value IS NOT",
        "value IS 1",
        "value IS NOT 1",
        "value IS NULL trailing",
    ],
)
def test_parser_rejects_malformed_null_predicates(predicate: str) -> None:
    with pytest.raises(WhereClauseError):
        SQLPredicateParser().parse(predicate)


def test_is_null_and_is_not_null_select_complementary_rows(
    db: Database,
) -> None:
    assert db.execute(
        'SELECT id FROM records WHERE "value" IS NULL'
    ) == [(1,)]
    assert db.execute(
        "SELECT id FROM records WHERE value IS NOT NULL ORDER BY id"
    ) == [(2,), (3,)]


@pytest.mark.parametrize(
    "predicate",
    [
        "value = NULL",
        "value != NULL",
        "value <> NULL",
        "value < NULL",
        "value <= NULL",
        "value > NULL",
        "value >= NULL",
        "value LIKE NULL",
    ],
)
def test_ordinary_comparison_with_null_is_unknown(
    db: Database,
    predicate: str,
) -> None:
    assert db.execute(f"SELECT id FROM records WHERE {predicate}") == []


def test_bound_null_uses_ordinary_unknown_comparison(db: Database) -> None:
    assert db.execute(
        "SELECT id FROM records WHERE value=?",
        (None,),
    ) == []


def test_in_with_null_matches_only_an_equal_non_null_value(
    db: Database,
) -> None:
    assert db.execute(
        "SELECT id FROM records WHERE value IN ('alpha', NULL)"
    ) == [(2,)]
    assert db.execute(
        "SELECT id FROM records WHERE value IN ('missing', NULL)"
    ) == []


@pytest.mark.parametrize(
    ("predicate", "expected"),
    [
        ("value = NULL OR id = 2", [(2,)]),
        ("value = NULL AND id = 2", []),
        ("value = NULL AND id = 99", []),
        ("value = NULL OR id = 99", []),
        ("NOT value = NULL", []),
        ("NOT (value IN ('alpha', NULL))", []),
    ],
)
def test_logical_operators_preserve_unknown(
    db: Database,
    predicate: str,
    expected: list[tuple[int]],
) -> None:
    assert db.execute(
        f"SELECT id FROM records WHERE {predicate} ORDER BY id"
    ) == expected


def test_update_and_delete_support_null_predicates(db: Database) -> None:
    updated = db.execute(
        "UPDATE records SET marker='missing' WHERE value IS NULL"
    )
    assert updated.rows_affected == 1
    assert db.execute(
        "SELECT id, marker FROM records WHERE marker='missing'"
    ) == [(1, "missing")]

    deleted = db.execute("DELETE FROM records WHERE value IS NOT NULL")
    assert deleted.rows_affected == 2
    assert db.execute("SELECT id FROM records") == [(1,)]


def test_null_predicate_is_rendered_in_query_plan(db: Database) -> None:
    plan = db.explain("SELECT id FROM records WHERE value IS NULL")

    assert plan["where_ast"] == "value IS NULL"
    assert "value IS NOT NULL" in db.format_plan(
        "DELETE FROM records WHERE value IS NOT NULL"
    )
