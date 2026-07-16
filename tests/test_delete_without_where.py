import pytest

from coredb import Database


@pytest.fixture
def database_path(tmp_path):
    return tmp_path / "delete_without_where.db"


@pytest.fixture
def db(database_path) -> Database:
    database = Database(str(database_path), enable_backups=False)
    database.execute(
        "CREATE TABLE records (id int PRIMARY KEY, note str)"
    )
    database.execute("INSERT INTO records VALUES (1, 'one')")
    database.execute("INSERT INTO records VALUES (2, 'two')")
    database.execute("INSERT INTO records VALUES (3, 'three')")
    return database


def test_sql_delete_without_where_deletes_and_persists_every_row(
    db: Database,
    database_path,
) -> None:
    result = db.execute("DELETE FROM records")

    assert result.rows_affected == 3
    assert db.execute("SELECT * FROM records") == []

    reopened = Database(str(database_path), enable_backups=False)
    assert reopened.execute("SELECT * FROM records") == []


def test_direct_delete_without_filter_deletes_every_row(db: Database) -> None:
    result = db.delete("records")

    assert result.rows_affected == 3
    assert db.execute("SELECT * FROM records") == []


def test_delete_without_where_clears_secondary_index(db: Database) -> None:
    db.execute("CREATE INDEX note_idx ON records (note)")

    result = db.execute("DELETE FROM records")

    assert result.rows_affected == 3
    assert db.storage.get_state()["indexes"]["records"]["note"] == {}

    db.execute("INSERT INTO records VALUES (4, 'four')")
    assert db.storage.get_state()["indexes"]["records"]["note"] == {
        "four": [0]
    }


def test_delete_without_where_commits_explicit_transaction(
    db: Database,
    database_path,
) -> None:
    with db.transaction():
        result = db.execute("DELETE FROM records")
        assert result.rows_affected == 3
        assert db.execute("SELECT * FROM records") == []

    reopened = Database(str(database_path), enable_backups=False)
    assert reopened.execute("SELECT * FROM records") == []


def test_delete_without_where_rolls_back_explicit_transaction(
    db: Database,
) -> None:
    with pytest.raises(RuntimeError, match="keep rows"):
        with db.transaction():
            db.execute("DELETE FROM records")
            assert db.execute("SELECT * FROM records") == []
            raise RuntimeError("keep rows")

    assert db.execute("SELECT * FROM records") == [
        (1, "one"),
        (2, "two"),
        (3, "three"),
    ]


def test_delete_without_where_on_empty_table_reports_zero(db: Database) -> None:
    db.execute("DELETE FROM records")

    result = db.execute("DELETE FROM records")

    assert result.rows_affected == 0
    assert db.execute("SELECT * FROM records") == []
