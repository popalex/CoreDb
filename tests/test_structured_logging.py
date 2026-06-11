import logging
import os

import pytest

from coredb.database import Database
from coredb.exceptions import InvalidSQLStatementError


DB_NAME = 'test_structured_logging.db'


@pytest.fixture
def db():
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)

    database = Database(DB_NAME, enable_backups=False)
    database.execute("CREATE TABLE users (id int, name str)")

    yield database

    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)


def test_execute_logs_query_timing_on_success(db, caplog):
    caplog.set_level(logging.DEBUG, logger='coredb.database')

    db.execute("INSERT INTO users VALUES (1, 'Alice')")

    timing_records = [
        record for record in caplog.records
        if getattr(record, 'query_operation', None) == 'INSERT'
        and getattr(record, 'query_status', None) == 'success'
    ]

    assert timing_records
    record = timing_records[-1]
    assert record.query_duration_ms >= 0
    assert record.query_preview == "INSERT INTO users VALUES (1, 'Alice')"
    assert record.query_error_type is None
    assert 'duration_ms=' in record.getMessage()


def test_execute_logs_query_timing_on_failure(db, caplog):
    caplog.set_level(logging.DEBUG, logger='coredb.database')

    with pytest.raises(InvalidSQLStatementError):
        db.execute("SELECT missing_column FROM users")

    timing_records = [
        record for record in caplog.records
        if getattr(record, 'query_operation', None) == 'SELECT'
        and getattr(record, 'query_status', None) == 'error'
    ]

    assert timing_records
    record = timing_records[-1]
    assert record.query_duration_ms >= 0
    assert record.query_preview == 'SELECT missing_column FROM users'
    assert record.query_error_type == 'InvalidSQLStatementError'
    assert 'status=error' in record.getMessage()