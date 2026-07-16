"""Public Database.execute result typing contract."""

from typing import Any, get_args, get_type_hints

import coredb
from coredb import (
    CreateIndexResult,
    CreateTableResult,
    Database,
    DeleteResult,
    DropIndexResult,
    DropTableResult,
    ExecutionResult,
    ExplainResult,
    InsertResult,
    QueryResult,
    TransactionResult,
    UpdateResult,
)


def test_execution_result_union_is_complete_and_public() -> None:
    assert get_type_hints(Database.execute)["return"] == ExecutionResult
    assert get_type_hints(Database.explain)["return"] == ExplainResult
    assert get_args(ExecutionResult) == (
        QueryResult,
        InsertResult,
        UpdateResult,
        DeleteResult,
        CreateTableResult,
        DropTableResult,
        CreateIndexResult,
        DropIndexResult,
        TransactionResult,
        dict[str, Any],
    )

    for result_name in (
        "QueryResult",
        "InsertResult",
        "UpdateResult",
        "DeleteResult",
        "CreateTableResult",
        "DropTableResult",
        "CreateIndexResult",
        "DropIndexResult",
        "TransactionResult",
        "ExplainResult",
        "ExecutionResult",
    ):
        assert result_name in coredb.__all__
        assert getattr(coredb, result_name) is globals()[result_name]


def test_every_execute_operation_returns_a_declared_result(tmp_path) -> None:
    db = Database(str(tmp_path / "results.db"), enable_backups=False)

    assert isinstance(
        db.execute("CREATE TABLE records (id int PRIMARY KEY, note str)"),
        CreateTableResult,
    )
    assert isinstance(
        db.execute("CREATE INDEX idx_note ON records (note)"),
        CreateIndexResult,
    )
    assert isinstance(
        db.execute("INSERT INTO records VALUES (1, 'before')"),
        InsertResult,
    )
    assert isinstance(
        db.execute("SELECT * FROM records"),
        QueryResult,
    )
    assert isinstance(
        db.execute("UPDATE records SET note='after' WHERE id=1"),
        UpdateResult,
    )
    assert isinstance(
        db.execute("DELETE FROM records WHERE id=1"),
        DeleteResult,
    )
    assert isinstance(
        db.execute("DROP INDEX idx_note ON records"),
        DropIndexResult,
    )

    assert isinstance(db.execute("BEGIN TRANSACTION"), TransactionResult)
    assert isinstance(db.execute("ROLLBACK"), TransactionResult)

    explained = db.execute("EXPLAIN SELECT * FROM records")
    assert type(explained) is dict
    assert explained["type"] == "SelectPlan"
    assert isinstance(db.explain("SELECT * FROM records"), dict)

    assert isinstance(db.execute("DROP TABLE records"), DropTableResult)
