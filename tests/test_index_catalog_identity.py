"""Index name and physical-index identity regressions."""

from copy import deepcopy

import pytest

from coredb import Database
from coredb.exceptions import InvalidSQLStatementError


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "index_identity.db"),
        enable_backups=False,
    )
    database.execute("CREATE TABLE records (id int, note str)")
    database.execute("CREATE TABLE other (id int, note str)")
    database.execute("INSERT INTO records VALUES (1, 'one')")
    database.execute("CREATE INDEX first_note ON records (note)")
    return database


@pytest.mark.parametrize(
    "duplicate",
    [
        lambda db: db.execute(
            "CREATE INDEX second_note ON records (note)"
        ),
        lambda db: db.execute(
            "CREATE INDEX first_note ON records (id)"
        ),
        lambda db: db.execute(
            "CREATE INDEX first_note ON other (note)"
        ),
        lambda db: db.create_index("records", "note", "second_note"),
        lambda db: db.create_index("records", "id", "first_note"),
    ],
    ids=(
        "sql-column-target",
        "sql-name-same-table",
        "sql-name-other-table",
        "direct-column-target",
        "direct-name",
    ),
)
def test_duplicate_index_identity_is_failure_atomic_and_keeps_cache(
    db: Database,
    duplicate,
) -> None:
    db.execute("SELECT id FROM records WHERE note='one'")
    cache_before = db.query_cache.stats()
    state_before = deepcopy(db.storage.get_state())
    revision_before = db.storage.revision

    with pytest.raises(InvalidSQLStatementError, match="already exists"):
        duplicate(db)

    assert db.storage.get_state() == state_before
    assert db.storage.revision == revision_before
    assert db.transactions.transaction_depth() == 0
    cache_after = db.query_cache.stats()
    assert cache_after["schema_version"] == cache_before["schema_version"]
    assert cache_after["size"] == cache_before["size"]


def test_drop_index_rejects_a_different_table_qualifier_without_mutation(
    db: Database,
) -> None:
    revision = db.storage.revision

    with pytest.raises(
        InvalidSQLStatementError,
        match="belongs to table records, not other",
    ):
        db.execute("DROP INDEX first_note ON other")

    assert db.index_names() == ["first_note"]
    assert db.indexes("records") == ["note"]
    assert db.storage.revision == revision


def test_transaction_sees_duplicate_identity_and_preserves_valid_work(
    db: Database,
) -> None:
    with db.transaction():
        db.execute("CREATE INDEX records_id ON records (id)")

        with pytest.raises(InvalidSQLStatementError, match="already exists"):
            db.execute("CREATE INDEX other_id ON records (id)")
        with pytest.raises(InvalidSQLStatementError, match="already exists"):
            db.execute("CREATE INDEX records_id ON other (id)")

        assert db.transactions.transaction_depth() == 1
        assert db.index_names() == ["first_note", "records_id"]

    reopened = Database(db.storage.filename, enable_backups=False)
    assert reopened.index_names() == ["first_note", "records_id"]
    assert set(reopened.indexes("records")) == {"id", "note"}
    assert reopened.indexes("other") == []


def test_legacy_duplicate_aliases_drop_safely_across_reopen(tmp_path) -> None:
    path = tmp_path / "legacy_aliases.db"
    original = Database(str(path), enable_backups=False)
    original.execute("CREATE TABLE records (id int, note str)")
    original.execute("INSERT INTO records VALUES (1, 'one')")
    original.execute("CREATE INDEX first_note ON records (note)")
    original.storage._index_names["legacy_note"] = ("records", "note")
    original.storage.save()

    reopened = Database(str(path), enable_backups=False)
    assert reopened.index_names() == ["first_note", "legacy_note"]
    assert reopened.indexes("records") == ["note"]

    reopened.execute("DROP INDEX first_note ON records")
    assert reopened.index_names() == ["legacy_note"]
    assert reopened.indexes("records") == ["note"]
    reopened.execute("INSERT INTO records VALUES (2, 'two')")
    assert reopened.execute(
        "SELECT id FROM records WHERE note='two'"
    ) == [(2,)]

    final = Database(str(path), enable_backups=False)
    assert final.index_names() == ["legacy_note"]
    assert final.indexes("records") == ["note"]
    final.drop_index("legacy_note")

    without_index = Database(str(path), enable_backups=False)
    assert without_index.index_names() == []
    assert without_index.indexes("records") == []


def test_legacy_alias_drop_obeys_transaction_rollback_and_commit(
    db: Database,
) -> None:
    db.storage._index_names["legacy_note"] = ("records", "note")

    db.begin_transaction()
    db.drop_index("first_note")
    assert db.index_names() == ["legacy_note"]
    assert db.indexes("records") == ["note"]
    db.rollback_transaction()

    assert db.index_names() == ["first_note", "legacy_note"]
    assert db.indexes("records") == ["note"]

    db.begin_transaction()
    db.drop_index("first_note")
    db.commit_transaction()

    assert db.index_names() == ["legacy_note"]
    assert db.indexes("records") == ["note"]


def test_drop_repairs_a_dangling_legacy_catalog_name(db: Database) -> None:
    del db.storage._indexes["records"]["note"]
    del db.storage._indexes["records"]

    db.drop_index("first_note")

    assert db.index_names() == []
    assert db.indexes("records") == []
    reopened = Database(db.storage.filename, enable_backups=False)
    assert reopened.index_names() == []
    assert reopened.indexes("records") == []
