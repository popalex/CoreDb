"""Regression coverage for explicit NULL representation in stored rows."""

from copy import deepcopy

import msgpack
import pytest

from coredb.database import Database
from coredb.exceptions import CorruptionError
from coredb.storage.payload_format import (
    CURRENT_PAYLOAD_VERSION,
    CURRENT_SCHEMA_VERSION,
    PAYLOAD_VERSION_FIELD,
    SCHEMA_VERSION_FIELD,
    prepare_payload,
)


def _column(
    name: str,
    type_name: str,
    *,
    not_null: bool = False,
) -> dict:
    return {
        "name": name,
        "type": type_name,
        "primary_key": False,
        "not_null": not_null,
        "unique": False,
    }


def _payload(row: dict, *, note_not_null: bool = False) -> dict:
    return {
        PAYLOAD_VERSION_FIELD: CURRENT_PAYLOAD_VERSION,
        SCHEMA_VERSION_FIELD: CURRENT_SCHEMA_VERSION,
        "tables": {
            "records": {
                "columns": [
                    _column("id", "int", not_null=True),
                    _column("note", "str", not_null=note_not_null),
                    _column("score", "float"),
                ],
                "rows": [row],
            }
        },
        "indexes": {},
        "index_names": {},
        "primary_keys": {},
        "migration_history": [],
        "revision": 0,
    }


def _create_table(db: Database) -> None:
    db.execute(
        "CREATE TABLE records "
        "(id int NOT NULL, note str, score float)"
    )


def test_sql_and_direct_inserts_store_complete_explicit_null_rows(tmp_path) -> None:
    db = Database(str(tmp_path / "rows.db"), enable_backups=False)
    _create_table(db)

    db.execute("INSERT INTO records (id) VALUES (1)")
    db.insert_row("records", columns=["id", "note"], values=[2, "two"])

    assert db.storage.tables["records"]["rows"] == [
        {"id": 1, "note": None, "score": None},
        {"id": 2, "note": "two", "score": None},
    ]
    assert db.execute(
        "SELECT id FROM records WHERE note IS NULL"
    ).fetchall() == [(1,)]


def test_omitted_indexed_nullable_column_uses_the_null_index_key(tmp_path) -> None:
    db = Database(str(tmp_path / "index.db"), enable_backups=False)
    _create_table(db)
    db.execute("CREATE INDEX idx_records_note ON records (note)")

    db.execute("INSERT INTO records (id) VALUES (1), (2)")

    assert db.storage.indexes["records"]["note"][None] == [0, 1]
    assert db.execute(
        "SELECT id FROM records WHERE note IS NULL"
    ).fetchall() == [(1,), (2,)]


def test_explicit_null_row_shape_obeys_transaction_commit_and_rollback(
    tmp_path,
) -> None:
    database_path = tmp_path / "transaction.db"
    db = Database(str(database_path), enable_backups=False)
    _create_table(db)

    db.begin_transaction()
    db.execute("INSERT INTO records (id) VALUES (1)")
    assert db.transactions.get_current_state()["tables"]["records"]["rows"] == [
        {"id": 1, "note": None, "score": None}
    ]
    db.rollback_transaction()
    assert db.execute("SELECT id FROM records").fetchall() == []

    with db.transaction():
        db.execute("INSERT INTO records (id) VALUES (2)")

    reopened = Database(str(database_path), enable_backups=False)
    assert reopened.storage.tables["records"]["rows"] == [
        {"id": 2, "note": None, "score": None}
    ]


def test_prepare_payload_normalizes_a_disposable_copy_only() -> None:
    source = _payload({"id": 1})
    original = deepcopy(source)

    prepared = prepare_payload(source, "legacy.db")

    assert source == original
    assert prepared["tables"]["records"]["rows"] == [
        {"id": 1, "note": None, "score": None}
    ]


def test_current_payload_with_missing_nullable_keys_normalizes_on_load_and_save(
    tmp_path,
) -> None:
    database_path = tmp_path / "legacy-shape.db"
    database_path.write_bytes(msgpack.packb(_payload({"id": 1}), use_bin_type=True))

    db = Database(
        str(database_path),
        enable_checksums=False,
        enable_backups=False,
        auto_recover=False,
    )

    assert db.storage.tables["records"]["rows"] == [
        {"id": 1, "note": None, "score": None}
    ]
    db.execute("CREATE INDEX idx_records_note ON records (note)")
    persisted = msgpack.unpackb(
        database_path.read_bytes(),
        raw=False,
        strict_map_key=False,
    )
    assert persisted["tables"]["records"]["rows"] == [
        {"id": 1, "note": None, "score": None}
    ]
    assert db.storage.indexes["records"]["note"][None] == [0]


def test_missing_not_null_key_remains_invalid_after_normalization() -> None:
    source = _payload({"id": 1}, note_not_null=True)

    with pytest.raises(CorruptionError, match="records.note cannot be NULL"):
        prepare_payload(source, "invalid.db")
