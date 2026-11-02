import pytest

from coredb import Database


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "transaction_context.db"),
        enable_backups=False,
    )
    database.execute("CREATE TABLE records (id int PRIMARY KEY, note str)")
    return database


def test_transaction_context_commits_once_and_reopens(db: Database) -> None:
    revision = db.storage.revision

    with db.transaction() as active:
        assert active is db
        db.execute("INSERT INTO records VALUES (1, 'committed')")
        db.execute("INSERT INTO records VALUES (2, 'together')")

    assert not db.transactions.is_in_transaction()
    assert db.storage.revision == revision + 1
    reopened = Database(db.storage.filename, enable_backups=False)
    assert reopened.execute("SELECT * FROM records ORDER BY id") == [
        (1, "committed"),
        (2, "together"),
    ]


def test_transaction_context_rolls_back_body_exception(db: Database) -> None:
    revision = db.storage.revision
    with open(db.storage.filename, "rb") as file:
        original = file.read()

    with pytest.raises(RuntimeError, match="abort body"):
        with db.transaction():
            db.execute("INSERT INTO records VALUES (1, 'discarded')")
            raise RuntimeError("abort body")

    assert not db.transactions.is_in_transaction()
    assert db.execute("SELECT * FROM records") == []
    assert db.storage.revision == revision
    with open(db.storage.filename, "rb") as file:
        assert file.read() == original


def test_transaction_context_rolls_back_base_exception(db: Database) -> None:
    with pytest.raises(KeyboardInterrupt):
        with db.transaction():
            db.execute("INSERT INTO records VALUES (1, 'discarded')")
            raise KeyboardInterrupt

    assert not db.transactions.is_in_transaction()
    assert db.execute("SELECT * FROM records") == []


def test_nested_context_success_publishes_only_at_outer_exit(db: Database) -> None:
    revision = db.storage.revision

    with db.transaction():
        db.execute("INSERT INTO records VALUES (1, 'outer')")
        with db.transaction():
            db.execute("INSERT INTO records VALUES (2, 'inner')")
        assert db.storage.revision == revision
        assert db.transactions.transaction_depth() == 1

    assert db.storage.revision == revision + 1
    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "outer"),
        (2, "inner"),
    ]


def test_nested_context_failure_is_an_unnamed_savepoint(db: Database) -> None:
    with db.transaction():
        db.execute("INSERT INTO records VALUES (1, 'outer')")
        with pytest.raises(ValueError, match="inner failure"):
            with db.transaction():
                db.execute("INSERT INTO records VALUES (2, 'inner')")
                raise ValueError("inner failure")
        db.execute("INSERT INTO records VALUES (3, 'after')")

    assert db.execute("SELECT * FROM records ORDER BY id") == [
        (1, "outer"),
        (3, "after"),
    ]


def test_body_failure_unwinds_additional_component_layers(db: Database) -> None:
    with pytest.raises(RuntimeError, match="outer failure"):
        with db.transaction():
            db.execute("INSERT INTO records VALUES (1, 'outer')")
            db.transactions.begin_transaction()
            db.execute("INSERT INTO records VALUES (2, 'manual inner')")
            raise RuntimeError("outer failure")

    assert db.transactions.transaction_depth() == 0
    assert db.execute("SELECT * FROM records") == []


def test_commit_failure_leaves_context_transaction_retryable(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    save = db.storage._save_to_file

    def fail_save(*_args, **_kwargs):
        raise OSError("synthetic context commit failure")

    monkeypatch.setattr(db.storage, "_save_to_file", fail_save)

    with pytest.raises(OSError, match="synthetic context commit failure"):
        with db.transaction():
            db.execute("INSERT INTO records VALUES (1, 'retryable')")

    assert db.transactions.transaction_depth() == 1
    assert db.execute("SELECT * FROM records") == [(1, "retryable")]
    assert db.storage.tables["records"]["rows"] == []

    monkeypatch.setattr(db.storage, "_save_to_file", save)
    db.commit_transaction()

    assert not db.transactions.is_in_transaction()
    assert db.execute("SELECT * FROM records") == [(1, "retryable")]
