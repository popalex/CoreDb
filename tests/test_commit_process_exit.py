"""Check complete generations after abrupt writer exit at commit boundaries."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from coredb import Database


_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_EXIT_AT_BOUNDARY = 73
_WRITER = r'''
import os
import stat
import sys

from coredb import Database
from coredb.storage import storage_engine

path, boundary, mode = sys.argv[1:]
db = Database(path, enable_backups=False, auto_recover=False)

def stop(name):
    if boundary == name:
        os._exit(73)

mkstemp = storage_engine.tempfile.mkstemp
def create_temp(*args, **kwargs):
    result = mkstemp(*args, **kwargs)
    stop("temp_created")
    return result
storage_engine.tempfile.mkstemp = create_temp

fsync = os.fsync
def sync_file(fd):
    fsync(fd)
    if stat.S_ISREG(os.fstat(fd).st_mode):
        stop("file_synced")
storage_engine.os.fsync = sync_file

read = storage_engine.read_bounded_file
def read_candidate(filename, max_bytes):
    content = read(filename, max_bytes)
    if filename.endswith(".tmp"):
        stop("candidate_read")
    return content
storage_engine.read_bounded_file = read_candidate

replace = os.replace
def publish(source, destination):
    replace(source, destination)
    stop("replaced")
storage_engine.os.replace = publish

sync_directory = db.storage._fsync_directory
def finish_sync(directory):
    sync_directory(directory)
    stop("directory_sync_returned")
db.storage._fsync_directory = finish_sync

if mode == "explicit":
    with db.transaction():
        db.execute("UPDATE records SET label = 'updated' WHERE id = 1")
        db.execute("DELETE FROM records WHERE id = 2")
        db.execute("INSERT INTO records VALUES (3, 'new')")
        db.execute("CREATE TABLE committed (id int)")
else:
    db.execute("INSERT INTO records VALUES (3, 'new'), (4, 'last')")
stop("acknowledged")
raise AssertionError("commit boundary was not reached")
'''

_READER = r'''
import json
import sys

from coredb import Database

path = sys.argv[1]
db = Database(path, enable_backups=False, auto_recover=False, lock_timeout=0)
snapshot = {
    "rows": db.execute("SELECT * FROM records ORDER BY id").fetchall(),
    "indexed_rows": db.execute("SELECT * FROM records WHERE label = 'new'").fetchall(),
    "tables": sorted(db.tables()),
    "revision": db.storage.revision,
}
db.execute("INSERT INTO records VALUES (99, 'after-exit')")
db.close()
reopened = Database(path, enable_backups=False, auto_recover=False, lock_timeout=0)
assert reopened.execute("SELECT id FROM records WHERE label = 'after-exit'") == [(99,)]
assert reopened.storage.revision == snapshot["revision"] + 1
print(json.dumps(snapshot))
'''


def _run_worker(script, *args):
    return subprocess.run(
        [sys.executable, "-c", script, *map(str, args)],
        env={**os.environ, "PYTHONPATH": str(_PROJECT_ROOT)},
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.parametrize("mode", ["explicit", "autocommit"])
@pytest.mark.parametrize("boundary", [
    "temp_created", "file_synced", "candidate_read", "replaced",
    "directory_sync_returned", "acknowledged",
])
def test_process_exit_preserves_complete_generation_and_releases_lock(
    tmp_path, mode, boundary
):
    path = tmp_path / "process-exit.db"
    db = Database(str(path), enable_backups=False)
    with db.transaction():
        db.execute("CREATE TABLE records (id int PRIMARY KEY, label str UNIQUE)")
        db.execute("INSERT INTO records VALUES (1, 'original'), (2, 'removed')")
    revision = db.storage.revision
    original = path.read_bytes()
    db.close()

    writer = _run_worker(_WRITER, path, boundary, mode)
    assert writer.returncode == _EXIT_AT_BOUNDARY, writer.stdout + writer.stderr
    published = boundary in {"replaced", "directory_sync_returned", "acknowledged"}
    if not published:
        assert path.read_bytes() == original
        assert len(list(tmp_path.glob("*.tmp"))) == 1
    else:
        assert list(tmp_path.glob("*.tmp")) == []

    reader = _run_worker(_READER, path)
    assert reader.returncode == 0, reader.stdout + reader.stderr
    snapshot = json.loads(reader.stdout)
    expected_rows = [[1, "original"], [2, "removed"]]
    expected_tables = ["records"]
    if published:
        if mode == "explicit":
            expected_rows = [[1, "updated"], [3, "new"]]
            expected_tables = ["committed", "records"]
        else:
            expected_rows += [[3, "new"], [4, "last"]]
    assert snapshot == {
        "rows": expected_rows,
        "indexed_rows": [[3, "new"]] if published else [],
        "tables": expected_tables,
        "revision": revision + int(published),
    }
