import pytest

from coredb import Database
from coredb.exceptions import IntegrityError, InvalidSQLStatementError


def test_sql_null_string_is_distinct_from_null_and_survives_reopen(
    tmp_path,
) -> None:
    path = tmp_path / "null_string.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int PRIMARY KEY, value str)")
    db.execute("INSERT INTO records VALUES (1, 'NULL'), (2, NULL)")

    assert db.execute(
        "SELECT id FROM records WHERE value='NULL'"
    ) == [(1,)]
    assert db.execute(
        "SELECT id FROM records WHERE value IS NULL"
    ) == [(2,)]

    reopened = Database(str(path), enable_backups=False)
    assert reopened.execute("SELECT * FROM records ORDER BY id") == [
        (1, "NULL"),
        (2, None),
    ]


def test_direct_and_bound_strings_are_preserved_exactly(tmp_path) -> None:
    db = Database(str(tmp_path / "direct.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, value str)")

    db.insert_row("records", values=[1, "NULL"])
    db.execute("INSERT INTO records VALUES (?, ?)", (2, " NULL "))
    db.insert_row("records", values=[3, "'NULL'"])

    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "NULL"),
        (2, " NULL "),
        (3, "'NULL'"),
    ]


def test_literal_and_bound_updates_preserve_null_strings(tmp_path) -> None:
    db = Database(str(tmp_path / "update.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, value str)")
    db.execute("INSERT INTO records VALUES (1, NULL), (2, NULL)")

    db.execute("UPDATE records SET value='NULL' WHERE id=1")
    db.execute("UPDATE records SET value=? WHERE id=2", ("null",))

    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "NULL"),
        (2, "null"),
    ]


def test_null_string_satisfies_not_null_and_unique(tmp_path) -> None:
    db = Database(str(tmp_path / "constraints.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, value str NOT NULL UNIQUE)")

    db.execute("INSERT INTO records VALUES (1, 'NULL')")
    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO records VALUES (2, NULL)")
    with pytest.raises(IntegrityError):
        db.execute("INSERT INTO records VALUES (3, 'NULL')")


def test_null_string_is_not_accepted_as_numeric_null(tmp_path) -> None:
    db = Database(str(tmp_path / "numeric.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, value int)")

    with pytest.raises(InvalidSQLStatementError):
        db.execute("INSERT INTO records VALUES (1, 'NULL')")

    assert db.execute("SELECT * FROM records") == []
