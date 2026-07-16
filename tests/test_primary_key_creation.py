from copy import deepcopy

import pytest

from coredb import Database
from coredb.exceptions import IntegrityError, InvalidSQLStatementError


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "primary_key_creation.db"),
        enable_backups=False,
    )
    database.execute("CREATE TABLE records (id int, note str)")
    return database


def test_create_primary_key_validates_sorts_persists_and_reopens(
    db: Database,
) -> None:
    db.execute("INSERT INTO records VALUES (3, 'three')")
    db.execute("INSERT INTO records VALUES (1, 'one')")
    db.execute("INSERT INTO records VALUES (2, 'two')")

    db.create_primary_key("records", "id")

    assert db.primary_key("records") == "id"
    assert db.storage.tables["records"]["columns"][0]["primary_key"] is True
    assert db.execute("SELECT * FROM records") == [
        (1, "one"),
        (2, "two"),
        (3, "three"),
    ]
    reopened = Database(db.storage.filename, enable_backups=False)
    assert reopened.primary_key("records") == "id"
    assert reopened.execute("SELECT * FROM records") == [
        (1, "one"),
        (2, "two"),
        (3, "three"),
    ]


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ([1, 1], "duplicate"),
        ([1, None], "NULL"),
    ],
)
def test_invalid_existing_values_leave_every_generation_unchanged(
    db: Database,
    values,
    message: str,
) -> None:
    for position, value in enumerate(values):
        db.execute(
            "INSERT INTO records VALUES (?, ?)",
            (value, f"row {position}"),
        )
    original_state = deepcopy(db.storage.get_state())
    with open(db.storage.filename, "rb") as file:
        original_bytes = file.read()
    revision = db.storage.revision

    with pytest.raises(IntegrityError, match=message):
        db.create_primary_key("records", "id")

    assert db.storage.get_state() == original_state
    assert db.storage.revision == revision
    with open(db.storage.filename, "rb") as file:
        assert file.read() == original_bytes
    assert not db.transactions.is_in_transaction()


def test_create_primary_key_rebuilds_indexes_after_sort(db: Database) -> None:
    db.execute("INSERT INTO records VALUES (2, 'first')")
    db.execute("INSERT INTO records VALUES (1, 'second')")
    db.execute("CREATE INDEX note_idx ON records (note)")

    db.create_primary_key("records", "id")

    assert db.storage.indexes["records"]["note"] == {
        "second": [0],
        "first": [1],
    }
    assert db.execute("SELECT id FROM records WHERE note='first'") == [(2,)]
    assert db.execute("SELECT id FROM records WHERE note='second'") == [(1,)]


def test_existing_primary_key_is_rejected_without_mutation(tmp_path) -> None:
    db = Database(str(tmp_path / "existing.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int PRIMARY KEY, note str)")
    original = deepcopy(db.storage.get_state())

    with pytest.raises(InvalidSQLStatementError, match="already has"):
        db.create_primary_key("records", "note")

    assert db.storage.get_state() == original


def test_outer_transaction_rollback_discards_primary_key_creation(
    db: Database,
) -> None:
    db.execute("INSERT INTO records VALUES (2, 'two')")
    db.execute("INSERT INTO records VALUES (1, 'one')")
    original = deepcopy(db.storage.get_state())

    with pytest.raises(RuntimeError, match="rollback schema"):
        with db.transaction():
            db.create_primary_key("records", "id")
            assert db.primary_key("records") == "id"
            raise RuntimeError("rollback schema")

    assert db.storage.get_state() == original
    assert db.primary_key("records") is None
