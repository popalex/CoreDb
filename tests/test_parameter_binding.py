import logging

import pytest

from coredb import Database, ParameterBindingError
from coredb.exceptions import InvalidSQLStatementError
from coredb.sql_ast import PlaceholderExpression


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "parameter_binding.db"),
        enable_backups=False,
    )
    database.execute(
        "CREATE TABLE records ("
        "id int PRIMARY KEY, name str, score float, active bool, note str)"
    )
    return database


def test_execute_binds_all_supported_scalar_types(db: Database) -> None:
    result = db.execute(
        "INSERT INTO records VALUES (?, ?, ?, ?, ?)",
        params=(1, "Alice", 9.5, True, None),
    )

    assert result.rows_affected == 1
    assert db.execute("SELECT * FROM records") == [
        (1, "Alice", 9.5, True, None)
    ]


def test_execute_binds_multi_row_insert_in_source_order(db: Database) -> None:
    result = db.execute(
        "INSERT INTO records VALUES (?, 'fixed', ?, TRUE, NULL), "
        "(?, ?, 2.5, ?, ?)",
        [1, 1.5, 2, "second", False, "note"],
    )

    assert result.rows_affected == 2
    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "fixed", 1.5, True, None),
        (2, "second", 2.5, False, "note"),
    ]


def test_bound_strings_are_values_not_sql(db: Database) -> None:
    injection_shaped = "Robert'); DROP TABLE records; --"

    db.execute(
        "INSERT INTO records VALUES (?, ?, ?, ?, ?)",
        (1, "  padded  ", 1.0, False, injection_shaped),
    )
    db.execute(
        "INSERT INTO records VALUES (?, ?, ?, ?, ?)",
        (2, "NULL", 2.0, True, "'quoted'"),
    )

    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "  padded  ", 1.0, False, injection_shaped),
        (2, "NULL", 2.0, True, "'quoted'"),
    ]
    assert db.tables() == ["records"]


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ((1, "name"), "expects 5 parameters but 2 were provided"),
        ((1, "name", 1.0, True, None, "extra"), "expects 5 parameters but 6 were provided"),
    ],
)
def test_binding_arity_failure_does_not_mutate_database(
    db: Database, params: tuple, message: str
) -> None:
    with pytest.raises(ParameterBindingError, match=message):
        db.execute("INSERT INTO records VALUES (?, ?, ?, ?, ?)", params)

    assert db.execute("SELECT * FROM records") == []


def test_unsupported_parameter_error_does_not_expose_value(db: Database) -> None:
    secret = b"synthetic-secret-value"

    with pytest.raises(ParameterBindingError) as exc_info:
        db.execute(
            "INSERT INTO records VALUES (?, 'name', 1.0, TRUE, NULL)",
            (secret,),
        )

    assert "bytes" in str(exc_info.value)
    assert "synthetic-secret-value" not in str(exc_info.value)
    assert db.execute("SELECT * FROM records") == []


def test_parameters_are_rejected_without_select_placeholders(db: Database) -> None:
    with pytest.raises(
        ParameterBindingError,
        match="SELECT statement expects 0 parameters but 1 was provided",
    ):
        db.execute("SELECT * FROM records", (1,))


def test_placeholder_cannot_replace_identifier(db: Database) -> None:
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO ? VALUES (1, 'name', 1.0, TRUE, NULL)", ("records",))

    assert db.execute("SELECT * FROM records") == []


def test_cached_template_does_not_retain_bound_values(db: Database) -> None:
    sql = "INSERT INTO records VALUES (?, ?, ?, ?, ?)"
    db.query_cache.clear()

    db.execute(sql, (1, "first", 1.0, True, None))
    db.execute(sql, (2, "second", 2.0, False, "other"))

    stats = db.query_cache.stats()
    assert stats["misses"] == 1
    assert stats["hits"] == 1
    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "first", 1.0, True, None),
        (2, "second", 2.0, False, "other"),
    ]

    cached_ast = db.parser.parse(sql)
    assert all(
        isinstance(expression, PlaceholderExpression)
        for expression in cached_ast.values[0]
    )


def test_default_logging_does_not_include_bound_values(
    db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "synthetic-bound-secret"
    sql = "INSERT INTO records VALUES (?, ?, ?, ?, ?)"
    caplog.set_level(logging.DEBUG)

    db.execute(sql, (1, secret, 1.0, True, None))

    assert secret not in "\n".join(record.getMessage() for record in caplog.records)
    timing_records = [
        record
        for record in caplog.records
        if getattr(record, "query_operation", None) == "INSERT"
        and getattr(record, "query_status", None) == "success"
    ]
    assert timing_records[-1].query_preview is None
    assert len(timing_records[-1].query_fingerprint) == 16
