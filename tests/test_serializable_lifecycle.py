"""Check exclusion cleanup at failed and abandoned transaction boundaries."""

import gc
import queue
import threading
import warnings
import weakref

import pytest

from coredb import Database, IndeterminateCommitError
from coredb.storage.file_lock import FileLock


@pytest.fixture
def seeded(tmp_path):
    path = tmp_path / "lease-lifecycle.db"
    db = Database(str(path), enable_backups=False, lock_timeout=0)
    with db.transaction():
        db.execute("CREATE TABLE records (id int PRIMARY KEY)")
        db.execute("INSERT INTO records VALUES (1)")
    yield path, db
    while db.transactions.is_in_transaction():
        db.rollback_transaction()
    db.close()


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
@pytest.mark.parametrize("direct_manager", [False, True])
def test_begin_refresh_failure_does_not_leave_a_lease(
    seeded, monkeypatch, error, direct_manager
):
    path, db = seeded

    def fail_refresh():
        raise error("refresh interrupted")

    with monkeypatch.context() as failure:
        failure.setattr(db.storage, "refresh", fail_refresh)
        with pytest.raises(error, match="refresh interrupted"):
            if direct_manager:
                db.transactions.begin_transaction()
            else:
                db.begin_transaction()
    db.close()
    reopened = Database(str(path), enable_backups=False, lock_timeout=0)
    assert reopened.execute("SELECT * FROM records") == [(1,)]
    reopened.close()


@pytest.mark.parametrize("mode", ["autocommit", "explicit"])
@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_lease_release_failure_after_publication_has_an_uncertain_outcome(
    seeded, monkeypatch, mode, error
):
    path, db = seeded
    if mode == "explicit":
        db.begin_transaction()
        db.execute("INSERT INTO records VALUES (2)")
    release = FileLock.release
    failed = False

    def fail_release(lock):
        nonlocal failed
        release(lock)
        if lock.filename == str(path) and not failed:
            failed = True
            raise error("lease release failed")

    with monkeypatch.context() as failure:
        failure.setattr(FileLock, "release", fail_release)
        with pytest.raises(IndeterminateCommitError) as uncertain:
            if mode == "explicit":
                db.commit_transaction()
            else:
                db.execute("INSERT INTO records VALUES (2)")
    assert isinstance(uncertain.value.__cause__, error)
    db.close()
    with pytest.raises(IndeterminateCommitError):
        db.execute("SELECT * FROM records")
    reopened = Database(str(path), enable_backups=False, lock_timeout=0)
    assert reopened.execute("SELECT * FROM records ORDER BY id") == [(1,), (2,)]
    reopened.execute("INSERT INTO records VALUES (3)")
    reopened.close()


@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_memory_publication_failure_releases_the_lease_and_disables_handle(
    seeded, monkeypatch, error
):
    path, db = seeded
    db.begin_transaction()
    db.execute("INSERT INTO records VALUES (2)")

    def fail_memory_publication(*args):
        raise error("memory publication failed")

    with monkeypatch.context() as failure:
        failure.setattr(db.transactions, "_apply_modifications_to_storage", fail_memory_publication)
        with pytest.raises(IndeterminateCommitError) as uncertain:
            db.commit_transaction()
    assert isinstance(uncertain.value.__cause__, error)
    db.close()
    with pytest.raises(IndeterminateCommitError):
        db.execute("SELECT * FROM records")
    reopened = Database(str(path), enable_backups=False, lock_timeout=0)
    assert reopened.execute("SELECT * FROM records ORDER BY id") == [(1,), (2,)]
    reopened.close()


def test_abandonment_releases_exclusion_even_if_resource_warnings_are_errors(seeded):
    path, db = seeded
    abandoned = Database(str(path), enable_backups=False, lock_timeout=0)
    abandoned.begin_transaction()
    abandoned.execute("INSERT INTO records VALUES (2)")
    reference = weakref.ref(abandoned)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ResourceWarning)
        del abandoned
        gc.collect()
    assert reference() is None
    assert db.execute("SELECT * FROM records") == [(1,)]
    db.execute("INSERT INTO records VALUES (3)")


def test_abandonment_from_another_thread_releases_exclusion(seeded):
    path, db = seeded
    transferred = queue.Queue()

    def create_pending_handle():
        try:
            owned = Database(str(path), enable_backups=False, lock_timeout=0)
            owned.begin_transaction()
            owned.execute("INSERT INTO records VALUES (2)")
            transferred.put(owned)
        except BaseException as exc:
            transferred.put(exc)

    worker = threading.Thread(target=create_pending_handle)
    worker.start()
    owned = transferred.get(timeout=10)
    worker.join(timeout=10)
    assert not worker.is_alive()
    assert isinstance(owned, Database), owned
    reference = weakref.ref(owned)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ResourceWarning)
        del owned
        gc.collect()
    assert reference() is None
    assert db.execute("SELECT * FROM records") == [(1,)]


def test_rollback_discards_staged_plans_without_resetting_cache_metrics(seeded):
    _, db = seeded
    db.execute("SELECT * FROM records")
    db.execute("SELECT * FROM records")
    original = db.query_cache.stats()
    db.begin_transaction()
    db.execute("CREATE TABLE staged (id int)")
    db.execute("SELECT * FROM staged")
    staged = db.query_cache.stats()
    assert staged["size"] > 0
    db.rollback_transaction()
    after = db.query_cache.stats()
    assert after["size"] == 0
    assert after["schema_version"] == staged["schema_version"]
    assert after["hits"] >= original["hits"]
    assert after["misses"] == staged["misses"]
    assert db.tables() == ["records"]
