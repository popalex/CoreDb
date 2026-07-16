import logging

import pytest

from coredb import Database, ParameterBindingError
from coredb.sql_ast import PlaceholderExpression


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "update_parameter_binding.db"),
        enable_backups=False,
    )
    database.execute(
        "CREATE TABLE records (id int PRIMARY KEY, name str, note str, score float)"
    )
    database.execute(
        "INSERT INTO records VALUES (?, ?, ?, ?), (?, ?, ?, ?)",
        (1, "first", "one", 1.0, 2, "second", "two", 2.0),
    )
    return database


def test_execute_binds_update_set_values(db: Database) -> None:
    result = db.execute(
        'UPDATE "records" SET "name"=?, "note"=?, "score"=? WHERE id=1',
        ("updated", "a = b, still data", 9.5),
    )

    assert result.rows_affected == 1
    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "updated", "a = b, still data", 9.5),
        (2, "second", "two", 2.0),
    ]


def test_tokenized_update_executes_complex_literal_assignments(db: Database) -> None:
    db.execute(
        "UPDATE records SET name='Doe, Jane', "
        "note='a = (b)   and it''s valid' WHERE id=1"
    )

    assert db.execute("SELECT name, note FROM records WHERE id=1") == [
        ("Doe, Jane", "a = (b)   and it's valid")
    ]


def test_bound_update_strings_are_not_sql(db: Database) -> None:
    injection_shaped = "x', score=999 WHERE id=2; --"

    db.execute(
        "UPDATE records SET name=?, note=? WHERE id=1",
        ("  NULL  ", injection_shaped),
    )

    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "  NULL  ", injection_shaped, 1.0),
        (2, "second", "two", 2.0),
    ]
    assert db.tables() == ["records"]


def test_bound_update_without_where_updates_every_row(db: Database) -> None:
    result = db.execute("UPDATE records SET note=?", ("all",))

    assert result.rows_affected == 2
    assert db.execute("SELECT id, note FROM records ORDER BY id") == [
        (1, "all"),
        (2, "all"),
    ]


def test_update_binding_failure_is_atomic(db: Database) -> None:
    with pytest.raises(
        ParameterBindingError,
        match="expects 2 parameters but 1 was provided",
    ):
        db.execute("UPDATE records SET name=?, note=? WHERE id=1", ("only",))

    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "first", "one", 1.0),
        (2, "second", "two", 2.0),
    ]


def test_update_binds_set_and_where_in_statement_order(db: Database) -> None:
    result = db.execute(
        "UPDATE records SET name=?, score=? WHERE id=?",
        ("updated", 8.5, 2),
    )

    assert result.rows_affected == 1
    assert db.execute("SELECT id, name, score FROM records ORDER BY id") == [
        (1, "first", 1.0),
        (2, "updated", 8.5),
    ]


def test_cached_update_template_does_not_retain_values(db: Database) -> None:
    sql = "UPDATE records SET name=? WHERE id=?"
    db.query_cache.clear()

    db.execute(sql, ("first update", 1))
    db.execute(sql, ("second update", 1))

    stats = db.query_cache.stats()
    assert stats["misses"] == 1
    assert stats["hits"] == 1
    assert db.execute("SELECT name FROM records WHERE id=1") == [
        ("second update",)
    ]

    cached_ast = db.parser.parse(sql)
    assert isinstance(cached_ast.set_clause["name"], PlaceholderExpression)


def test_update_plan_does_not_retain_assignment_values(db: Database) -> None:
    sql = "UPDATE records SET name=? WHERE id=?"

    db.execute(sql, ("private value", 1))
    plan = db.query_cache.get(sql)

    assert plan.set_columns == {"name": None}
    assert "private value" not in repr(plan)


def test_default_update_logging_excludes_bound_values(
    db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "synthetic-update-secret"
    sql = "UPDATE records SET note=? WHERE id=1"
    caplog.set_level(logging.DEBUG)

    db.execute(sql, (secret,))

    assert secret not in "\n".join(record.getMessage() for record in caplog.records)
    timing_records = [
        record
        for record in caplog.records
        if getattr(record, "query_operation", None) == "UPDATE"
        and getattr(record, "query_status", None) == "success"
    ]
    assert timing_records[-1].query_preview is None
    assert len(timing_records[-1].query_fingerprint) == 16
