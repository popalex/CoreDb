"""Verify live state and recovery after abrupt exit during backup copying."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from coredb import Database
from coredb.storage.backup_manager import BackupManager


_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_WRITER = r'''
import os
from pathlib import Path
import sys

from coredb import Database
from coredb.storage import backup_manager

path, boundary, mode = sys.argv[1:]
db = Database(path, enable_backups=True, backup_retention=1,
              auto_recover=False, lock_timeout=0)

def stop(name):
    if boundary == name:
        os._exit(73)

copy = backup_manager.shutil.copy2
def copy_backup(source, destination, *args, **kwargs):
    stop("reserved")
    if boundary == "partial_copy":
        content = Path(source).read_bytes()
        with open(destination, "wb") as output:
            output.write(content[:len(content) // 2])
            output.flush()
            stop("partial_copy")
    result = copy(source, destination, *args, **kwargs)
    stop("copied")
    return result
backup_manager.shutil.copy2 = copy_backup

backup = db.storage.backup_manager.create_backup
def create_backup(filename):
    result = backup(filename)
    stop("backup_returned")
    return result
db.storage.backup_manager.create_backup = create_backup

if mode == "explicit":
    with db.transaction():
        db.execute("UPDATE records SET label = 'unpublished' WHERE id = 1")
        db.execute("DELETE FROM records WHERE id = 2")
        db.execute("CREATE TABLE unpublished (id int)")
else:
    db.execute("INSERT INTO records VALUES (3, 'unpublished')")
raise AssertionError("backup boundary was not reached")
'''

_READER = r'''
import json
from pathlib import Path
import sys

from coredb import Database
from coredb.storage.recovery_manager import RecoveryManager

path = sys.argv[1]
db = Database(path, enable_backups=False, auto_recover=True, lock_timeout=0)
snapshot = {
    "rows": db.execute("SELECT * FROM records ORDER BY id").fetchall(),
    "indexed_rows": db.execute("SELECT * FROM records WHERE label = 'current'").fetchall(),
    "tables": sorted(db.tables()),
    "revision": db.storage.revision,
}
content = Path(path).read_bytes()
db.close()
manager = RecoveryManager()
assert manager.auto_recover(path, lock_timeout=0)
assert Path(path).read_bytes() == content
reopened = Database(path, enable_backups=False, auto_recover=False, lock_timeout=0)
assert reopened.storage.revision == snapshot["revision"]
reopened.execute("INSERT INTO records VALUES (99, 'after-exit')")
reopened.close()
final = Database(path, enable_backups=False, auto_recover=False, lock_timeout=0)
assert final.execute("SELECT id FROM records WHERE label = 'after-exit'") == [(99,)]
assert final.storage.revision == snapshot["revision"] + 1
final.close()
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
    "reserved", "partial_copy", "copied", "backup_returned",
])
def test_backup_exit_preserves_live_state_and_recoverable_generations(
    tmp_path, mode, boundary
):
    path = tmp_path / "backup-exit.db"
    db = Database(str(path), enable_backups=False, auto_recover=False)
    with db.transaction():
        db.execute("CREATE TABLE records (id int PRIMARY KEY, label str)")
        db.execute("CREATE INDEX label_index ON records (label)")
        db.execute("INSERT INTO records VALUES (1, 'original')")
    older_revision = db.storage.revision
    older = path.read_bytes()
    manager = BackupManager()
    older_backup = Path(manager.create_backup(str(path)))
    with db.transaction():
        db.execute("INSERT INTO records VALUES (2, 'current')")
        db.execute("CREATE TABLE current_generation (id int)")
    revision = db.storage.revision
    original = path.read_bytes()
    db.close()

    writer = _run_worker(_WRITER, path, boundary, mode)
    assert writer.returncode == 73, writer.stdout + writer.stderr
    assert path.read_bytes() == original
    backups = {Path(name): Path(name).read_bytes()
               for name in manager.list_backups(str(path))}
    assert len(backups) == 2
    assert backups[older_backup] == older
    interrupted_backup, = backups.keys() - {older_backup}
    assert manager.list_backups(str(path))[0] == str(interrupted_backup)
    complete = boundary in {"copied", "backup_returned"}
    assert backups[interrupted_backup] == (
        original if complete else
        original[:len(original) // 2] if boundary == "partial_copy" else b""
    )

    reader = _run_worker(_READER, path)
    assert reader.returncode == 0, reader.stdout + reader.stderr
    assert json.loads(reader.stdout) == {
        "rows": [[1, "original"], [2, "current"]],
        "indexed_rows": [[2, "current"]],
        "tables": ["current_generation", "records"],
        "revision": revision,
    }

    path.write_bytes(b"\xc1confirmed corruption")
    reader = _run_worker(_READER, path)
    assert reader.returncode == 0, reader.stdout + reader.stderr
    assert json.loads(reader.stdout) == {
        "rows": [[1, "original"], [2, "current"]] if complete else [[1, "original"]],
        "indexed_rows": [[2, "current"]] if complete else [],
        "tables": ["current_generation", "records"] if complete else ["records"],
        "revision": revision if complete else older_revision,
    }
    assert {Path(name): Path(name).read_bytes()
            for name in manager.list_backups(str(path))} == backups
