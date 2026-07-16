import pytest

from coredb import Database
from coredb.exceptions import InvalidSQLStatementError


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "direct_schema_cache.db"),
        enable_backups=False,
    )
    database.execute("CREATE TABLE records (id int, note str)")
    database.execute("INSERT INTO records VALUES (1, 'one')")
    return database


def _seed_select_plan(db: Database) -> tuple[int, int]:
    db.execute("SELECT id FROM records WHERE id=?", (1,))
    stats = db.query_cache.stats()
    assert stats["size"] > 0
    return stats["schema_version"], stats["size"]


def _assert_invalidated_once(db: Database, version: int) -> None:
    stats = db.query_cache.stats()
    assert stats["schema_version"] == version + 1
    assert stats["size"] == 0


def test_direct_create_table_invalidates_cached_plans(db: Database) -> None:
    version, _ = _seed_select_plan(db)

    db.create_table("other", [("id", int, False, False, False)])

    _assert_invalidated_once(db, version)


def test_direct_create_primary_key_invalidates_cached_plans(db: Database) -> None:
    version, _ = _seed_select_plan(db)

    db.create_primary_key("records", "id")

    _assert_invalidated_once(db, version)


def test_direct_create_index_invalidates_cached_plans(db: Database) -> None:
    version, _ = _seed_select_plan(db)

    db.create_index("records", "note", "note_idx")

    _assert_invalidated_once(db, version)


def test_direct_drop_index_invalidates_cached_plans(db: Database) -> None:
    db.execute("CREATE INDEX note_idx ON records (note)")
    version, _ = _seed_select_plan(db)

    db.drop_index("note_idx")

    _assert_invalidated_once(db, version)


def test_direct_drop_table_invalidates_cached_plans(db: Database) -> None:
    version, _ = _seed_select_plan(db)

    db.drop_table("records")

    _assert_invalidated_once(db, version)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda db: db.create_table(
            "records", [("id", int, False, False, False)]
        ),
        lambda db: db.create_primary_key("missing", "id"),
        lambda db: db.create_index("missing", "id", "bad_idx"),
        lambda db: db.drop_table("missing"),
        lambda db: db.drop_index("missing_idx"),
    ],
)
def test_failed_direct_schema_mutation_keeps_cache_generation(
    db: Database,
    mutation,
) -> None:
    version, size = _seed_select_plan(db)

    with pytest.raises(InvalidSQLStatementError):
        mutation(db)

    stats = db.query_cache.stats()
    assert stats["schema_version"] == version
    assert stats["size"] == size


def test_rolled_back_direct_schema_mutation_leaves_cache_safely_empty(
    db: Database,
) -> None:
    version, _ = _seed_select_plan(db)

    with pytest.raises(RuntimeError, match="rollback schema"):
        with db.transaction():
            db.create_index("records", "note", "note_idx")
            raise RuntimeError("rollback schema")

    _assert_invalidated_once(db, version)
    assert db.index_names() == []


def test_drop_recreate_cannot_reuse_plan_for_old_table_shape(
    db: Database,
) -> None:
    db.execute("SELECT id FROM records WHERE id=1")
    db.drop_table("records")
    db.create_table("records", [("value", str, False, False, False)])
    db.insert_row("records", values=["new shape"])

    with pytest.raises(InvalidSQLStatementError, match="Column 'id'"):
        db.execute("SELECT id FROM records WHERE id=1")

    assert db.execute("SELECT value FROM records") == [("new shape",)]
