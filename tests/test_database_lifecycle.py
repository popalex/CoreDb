"""Database handle lifecycle safety regressions."""

import gc
import queue
import subprocess
import sys
import threading
import warnings
from pathlib import Path

import pytest

from coredb import ActiveTransactionError, Database, DatabaseOwnershipError


def test_close_without_transaction_is_reusable(tmp_path) -> None:
    db = Database(str(tmp_path / "reusable.db"), enable_backups=False)

    assert db.close() is None

    db.execute("CREATE TABLE records (id int PRIMARY KEY)")
    db.execute("INSERT INTO records VALUES (1)")
    db.close()

    assert db.execute("SELECT * FROM records") == [(1,)]


def test_close_rejects_nested_transactions_without_changing_them(tmp_path) -> None:
    path = tmp_path / "active.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int PRIMARY KEY)")
    revision = db.storage.revision

    db.begin_transaction()
    db.execute("INSERT INTO records VALUES (1)")
    db.begin_transaction()
    db.execute("INSERT INTO records VALUES (2)")

    with pytest.raises(ActiveTransactionError) as error:
        db.close()

    assert error.value.transaction_depth == 2
    assert "Commit or roll back" in str(error.value)
    assert db.transactions.transaction_depth() == 2
    assert db.execute("SELECT * FROM records ORDER BY id") == [(1,), (2,)]
    assert db.storage.revision == revision

    db.commit_transaction()
    with pytest.raises(ActiveTransactionError) as outer_error:
        db.close()
    assert outer_error.value.transaction_depth == 1

    db.rollback_transaction()
    db.close()

    reopened = Database(str(path), enable_backups=False)
    assert reopened.execute("SELECT * FROM records") == []


def test_close_after_transaction_context_completion_succeeds(tmp_path) -> None:
    db = Database(str(tmp_path / "context.db"), enable_backups=False)

    with db.transaction():
        db.execute("CREATE TABLE records (id int PRIMARY KEY)")

    db.close()


def test_abandoned_transaction_warns_and_discards_uncommitted_state(tmp_path) -> None:
    path = tmp_path / "abandoned.db"
    script = "\n".join(
        (
            "import sys",
            "from coredb import Database",
            "db = Database(sys.argv[1], enable_backups=False)",
            "db.execute('CREATE TABLE records (id int PRIMARY KEY)')",
            "db.begin_transaction()",
            "db.execute('INSERT INTO records VALUES (1)')",
        )
    )

    completed = subprocess.run(
        [
            sys.executable,
            "-W",
            "always::ResourceWarning",
            "-c",
            script,
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd=Path(__file__).resolve().parents[1],
    )

    assert completed.returncode == 0, completed.stderr
    assert "abandoned with 1 active transaction layer(s)" in completed.stderr
    assert "uncommitted changes were discarded" in completed.stderr
    reopened = Database(str(path), enable_backups=False)
    assert reopened.execute("SELECT * FROM records") == []


def test_finalized_idle_database_does_not_warn(tmp_path) -> None:
    db = Database(str(tmp_path / "idle.db"), enable_backups=False)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        del db
        gc.collect()

    assert [item for item in caught if item.category is ResourceWarning] == []


def test_close_is_rejected_outside_the_owning_thread(tmp_path) -> None:
    db = Database(str(tmp_path / "owned.db"), enable_backups=False)
    errors = queue.Queue()

    def close_from_non_owner() -> None:
        try:
            db.close()
        except BaseException as exc:
            errors.put(exc)

    worker = threading.Thread(target=close_from_non_owner)
    worker.start()
    worker.join(timeout=10)

    assert not worker.is_alive()
    assert isinstance(errors.get_nowait(), DatabaseOwnershipError)
    db.close()
