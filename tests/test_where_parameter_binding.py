import logging

import pytest

from coredb import Database, ParameterBindingError
from coredb.exceptions import InvalidSQLStatementError
from coredb.sql_ast import BoundParameterExpression, PlaceholderExpression


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "where_parameter_binding.db"),
        enable_backups=False,
    )
    database.execute(
        "CREATE TABLE records "
        "(id int PRIMARY KEY, name str, note str, score float)"
    )
    database.execute(
        "INSERT INTO records VALUES (?, ?, ?, ?), (?, ?, ?, ?), (?, ?, ?, ?)",
        (
            1, "first", None, 1.0,
            2, "second", "two", 2.0,
            3, "third", "three", 3.0,
        ),
    )
    return database


def test_select_binds_injection_shaped_string_as_data(db: Database) -> None:
    injection_shaped = "second' OR id=1; DROP TABLE records; --"
    db.execute("UPDATE records SET name=? WHERE id=2", (injection_shaped,))

    assert db.execute(
        "SELECT id FROM records WHERE name=?",
        (injection_shaped,),
    ) == [(2,)]
    assert db.tables() == ["records"]


def test_select_binds_logical_in_between_and_like_predicates(db: Database) -> None:
    result = db.execute(
        "SELECT id FROM records WHERE "
        "(id IN (?, ?) OR score BETWEEN ? AND ?) AND name LIKE ? "
        "ORDER BY id",
        (1, 9, 2.0, 3.0, "%ird%"),
    )

    assert result == [(3,)]


def test_select_preserves_bound_null_and_null_shaped_strings(db: Database) -> None:
    db.execute("UPDATE records SET note=? WHERE id=2", ("NULL",))

    assert db.execute("SELECT id FROM records WHERE note=?", (None,)) == []
    assert db.execute("SELECT id FROM records WHERE note IS NULL") == [(1,)]
    assert db.execute("SELECT id FROM records WHERE note=?", ("NULL",)) == [(2,)]


def test_delete_binds_predicate_without_rewriting_sql(db: Database) -> None:
    result = db.execute(
        "DELETE FROM records WHERE id=? OR name=?",
        (1, "third"),
    )

    assert result.rows_affected == 2
    assert db.execute("SELECT id FROM records") == [(2,)]


@pytest.mark.parametrize(
    ("sql", "params", "operation", "count"),
    [
        ("SELECT * FROM records WHERE id=?", (), "SELECT", 0),
        ("SELECT * FROM records WHERE id=?", (1, 2), "SELECT", 2),
        ("DELETE FROM records WHERE id=?", (), "DELETE", 0),
        ("UPDATE records SET note=? WHERE id=?", ("only",), "UPDATE", 1),
    ],
)
def test_where_parameter_count_mismatch_is_atomic(
    db: Database,
    sql: str,
    params: tuple,
    operation: str,
    count: int,
) -> None:
    before = db.execute("SELECT * FROM records ORDER BY id").fetchall()

    with pytest.raises(
        ParameterBindingError,
        match=rf"{operation} statement expects .* but {count} .* provided",
    ):
        db.execute(sql, params)

    assert db.execute("SELECT * FROM records ORDER BY id").fetchall() == before


def test_parameters_cannot_replace_identifiers(db: Database) -> None:
    with pytest.raises(
        InvalidSQLStatementError,
        match="Expected column name",
    ):
        db.execute("SELECT ? FROM records", ("name",))


def test_cached_select_template_uses_each_calls_bound_value(db: Database) -> None:
    sql = "SELECT name FROM records WHERE id=?"
    db.query_cache.clear()

    assert db.execute(sql, (1,)) == [("first",)]
    assert db.execute(sql, (3,)) == [("third",)]

    stats = db.query_cache.stats()
    assert stats["misses"] == 1
    assert stats["hits"] == 1
    plan = db.query_cache.get(sql)
    assert isinstance(plan.where_ast["right"], PlaceholderExpression)


def test_cached_delete_template_does_not_retain_bound_values(db: Database) -> None:
    sql = "DELETE FROM records WHERE name=?"

    db.execute(sql, ("first",))
    plan = db.query_cache.get(sql)

    assert isinstance(plan.where_ast["right"], PlaceholderExpression)
    assert not isinstance(plan.where_ast["right"], BoundParameterExpression)
    assert "first" not in repr(plan)


def test_default_logging_excludes_bound_predicate_values(
    db: Database,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "synthetic-where-secret"
    caplog.set_level(logging.DEBUG)

    db.execute("SELECT id FROM records WHERE note=?", (secret,))

    assert secret not in "\n".join(record.getMessage() for record in caplog.records)
