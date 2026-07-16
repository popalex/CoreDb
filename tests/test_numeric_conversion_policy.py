import math

import pytest

from coredb import Database
from coredb.exceptions import CorruptionError, InvalidSQLStatementError
from coredb.storage.payload_format import (
    CURRENT_PAYLOAD_VERSION,
    CURRENT_SCHEMA_VERSION,
    prepare_payload,
)


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "numeric_policy.db"),
        enable_backups=False,
    )
    database.execute(
        "CREATE TABLE records (id int PRIMARY KEY, count int, ratio float)"
    )
    database.execute("INSERT INTO records VALUES (1, 1, 1.0)")
    return database


@pytest.mark.parametrize("value", [1.9, -1.9])
def test_direct_lossy_float_to_int_is_rejected_atomically(
    db: Database,
    value: float,
) -> None:
    before = db.execute("SELECT * FROM records").fetchall()
    revision = db.storage.revision

    with pytest.raises(InvalidSQLStatementError, match="Cannot convert"):
        db.insert_row("records", values=[2, value, 2.0])

    assert db.execute("SELECT * FROM records").fetchall() == before
    assert db.storage.revision == revision


def test_exact_integral_float_to_int_remains_supported(db: Database) -> None:
    db.insert_row("records", values=[2, 2.0, 2])

    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, 1, 1.0),
        (2, 2, 2.0),
    ]


def test_sql_and_bound_lossy_integer_values_are_rejected(db: Database) -> None:
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO records VALUES (2, 2.5, 2.0)")
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO records VALUES (?, ?, ?)", (2, 2.5, 2.0))

    assert db.execute("SELECT id FROM records") == [(1,)]


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_float_inputs_are_rejected(
    db: Database,
    value: float,
) -> None:
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO records VALUES (?, ?, ?)", (2, 2, value))

    assert db.execute("SELECT id FROM records") == [(1,)]


def test_overflowing_sql_float_literal_is_rejected(db: Database) -> None:
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO records VALUES (2, 2, 1e999)")


def test_failed_non_finite_update_is_statement_atomic(db: Database) -> None:
    with pytest.raises(InvalidSQLStatementError):
        db.execute("UPDATE records SET ratio=? WHERE id=1", (math.nan,))

    assert db.execute("SELECT ratio FROM records") == [(1.0,)]


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_values_cannot_cast_to_bool(
    db: Database,
    value: float,
) -> None:
    with pytest.raises(InvalidSQLStatementError):
        db.type_system.cast_value(value, "bool", "flag")


def test_float_overflow_uses_project_exception(db: Database) -> None:
    with pytest.raises(InvalidSQLStatementError):
        db.type_system.cast_value(10 ** 400, "float", "ratio")


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_persisted_non_finite_float_is_rejected(value: float) -> None:
    state = {
        "payload_version": CURRENT_PAYLOAD_VERSION,
        "schema_version": CURRENT_SCHEMA_VERSION,
        "revision": 0,
        "migration_history": [],
        "tables": {
            "records": {
                "columns": [{
                    "name": "ratio",
                    "type": "float",
                    "primary_key": False,
                    "not_null": False,
                    "unique": False,
                }],
                "rows": [{"ratio": value}],
            }
        },
        "indexes": {},
        "index_names": {},
        "primary_keys": {},
    }

    with pytest.raises(CorruptionError, match="non-finite"):
        prepare_payload(state, "non-finite.db")
