import inspect

import pytest

from coredb import Database
from coredb.exceptions import InvalidSQLStatementError
from coredb.executors.dml_executor import DMLExecutor


def test_insert_row_layers_use_none_for_optional_values() -> None:
    database_signature = inspect.signature(Database.insert_row)
    executor_signature = inspect.signature(DMLExecutor.insert_row)

    assert database_signature.parameters["values"].default is None
    assert executor_signature.parameters["values"].default is None


def test_repeated_omitted_values_fail_independently_without_state(
    tmp_path,
) -> None:
    db = Database(str(tmp_path / "insert_row_default.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int)")
    revision = db.storage.revision

    for _ in range(2):
        with pytest.raises(InvalidSQLStatementError, match="expected 1 values"):
            db.insert_row("records")
        assert db.execute("SELECT * FROM records") == []
        assert db.storage.revision == revision
        assert not db.transactions.is_in_transaction()


def test_insert_row_does_not_mutate_caller_values(tmp_path) -> None:
    db = Database(str(tmp_path / "insert_row_values.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, note str)")
    values = [1, "caller-owned"]

    db.insert_row("records", values=values)

    assert values == [1, "caller-owned"]
    assert db.execute("SELECT * FROM records") == [(1, "caller-owned")]
