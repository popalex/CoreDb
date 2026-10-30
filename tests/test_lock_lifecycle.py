"""Check nested leases, cancellation, and inherited lock descriptors."""

import multiprocessing
import os
from pathlib import Path
import subprocess
import sys

import pytest

from coredb import DatabaseLockError
from coredb.storage import file_lock
from coredb.storage.file_lock import FileLock
from coredb.storage.storage_engine import StorageEngine


def test_storage_operations_reuse_the_outer_lease(tmp_path):
    path = str(tmp_path / "nested-lease.db")
    storage = StorageEngine(path, enable_backups=False, lock_timeout=0)
    with storage._locked():
        storage.load()
        with storage._locked():
            storage.save()
            storage.load()
        with pytest.raises(DatabaseLockError):
            FileLock(path, timeout=0).acquire()
        storage.save_state(storage.get_state())
    with FileLock(path, timeout=0):
        pass


def test_shared_storage_lease_cannot_be_upgraded(tmp_path):
    path = str(tmp_path / "shared-lease.db")
    storage = StorageEngine(path, lock_timeout=0)
    with storage._locked("shared"):
        with pytest.raises(RuntimeError, match="upgrade"):
            with storage._locked():
                pytest.fail("shared lock was upgraded")
    with FileLock(path, timeout=0):
        pass


@pytest.mark.parametrize("stage", ["before_lock", "after_lock", "after_marked"])
def test_acquisition_interrupt_releases_the_descriptor(tmp_path, monkeypatch, stage):
    path = str(tmp_path / "interrupt.db")
    lock = FileLock(path, timeout=0)
    acquire = lock._try_lock

    def interrupt_acquire():
        if stage == "after_lock":
            assert acquire()
        raise KeyboardInterrupt("cancel acquisition")

    def interrupt_log(message):
        if message.startswith("Acquired "):
            raise KeyboardInterrupt("cancel acquisition")

    with monkeypatch.context() as failure:
        if stage == "after_marked":
            failure.setattr(file_lock.logger, "debug", interrupt_log)
        else:
            failure.setattr(lock, "_try_lock", interrupt_acquire)
        with pytest.raises(KeyboardInterrupt, match="cancel acquisition"):
            lock.acquire()
    assert lock._lock_file_handle is None
    assert not lock._is_locked
    with FileLock(path, timeout=0):
        pass


def _release_inherited(lock, result):
    lock.release()
    result.send("released-child-copy")
    result.close()


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods(),
    reason="Fork descriptor inheritance is not available on this platform",
)
def test_fork_child_release_does_not_unlock_the_parent(tmp_path):
    path = str(tmp_path / "parent-lock.db")
    context = multiprocessing.get_context("fork")
    receiver, sender = context.Pipe(duplex=False)
    lock = FileLock(path, timeout=0)
    lock.acquire()
    worker = context.Process(target=_release_inherited, args=(lock, sender))
    try:
        worker.start()
        sender.close()
        assert receiver.poll(10)
        assert receiver.recv() == "released-child-copy"
        worker.join(10)
        assert worker.exitcode == 0
        with pytest.raises(DatabaseLockError):
            FileLock(path, timeout=0).acquire()
    finally:
        if worker.is_alive():
            worker.terminate()
            worker.join(10)
        receiver.close()
        sender.close()
        lock.release()
    with FileLock(path, timeout=0):
        pass


_FORK_HOLDER = r'''
import os
import sys

from coredb.storage.file_lock import FileLock

lock = FileLock(sys.argv[1], timeout=0)
lock.acquire()
ready, signal = os.pipe()
child = os.fork()
if child == 0:
    os.close(ready)
    os.write(signal, b"ready")
    os.close(signal)
    sys.stdin.buffer.read(1)
    print("child-exited", flush=True)
    os._exit(0)
os.close(signal)
assert os.read(ready, 5) == b"ready"
os.close(ready)
os._exit(73)
'''


@pytest.mark.skipif(not hasattr(os, "fork"), reason="Requires POSIX fork")
def test_fork_child_does_not_retain_a_dead_parents_lock(tmp_path):
    path = str(tmp_path / "dead-parent.db")
    project = Path(__file__).resolve().parents[1]
    worker = subprocess.Popen(
        [sys.executable, "-c", _FORK_HOLDER, path],
        env={**os.environ, "PYTHONPATH": str(project)},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        worker.wait(timeout=10)
        assert worker.returncode == 73
        with FileLock(path, timeout=0):
            pass
    finally:
        output, error = worker.communicate(b"x", timeout=10)
    assert output == b"child-exited\n", error.decode()
