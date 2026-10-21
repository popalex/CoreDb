"""Verify recovery generations and lock release after abrupt process exit."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from coredb import Database
from coredb.storage.backup_manager import BackupManager


_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_BOUNDARIES = [
    "corrupt_copy_partial", "corrupt_copy_returned", "temp_created",
    "partial_copy", "file_synced", "candidate_validated", "replaced",
    "directory_sync_returned", "acknowledged",
]
_RECOVER = r'''
import os
from pathlib import Path
import stat
import sys

from coredb import Database
from coredb.storage import backup_manager
from coredb.storage.backup_manager import BackupManager
from coredb.storage.recovery_manager import RecoveryManager

path, backup, boundary, mode = sys.argv[1:]

def stop(name):
    if boundary == name:
        os._exit(73)

copy = backup_manager.shutil.copy2
def preserve_corrupt(source, destination, *args, **kwargs):
    if boundary == "corrupt_copy_partial":
        content = Path(source).read_bytes()
        with open(destination, "wb") as output:
            output.write(content[:len(content) // 2])
            output.flush()
            stop("corrupt_copy_partial")
    result = copy(source, destination, *args, **kwargs)
    stop("corrupt_copy_returned")
    return result
backup_manager.shutil.copy2 = preserve_corrupt

mkstemp = backup_manager.tempfile.mkstemp
def create_temp(*args, **kwargs):
    result = mkstemp(*args, **kwargs)
    stop("temp_created")
    return result
backup_manager.tempfile.mkstemp = create_temp

copy_contents = backup_manager.shutil.copyfileobj
def restore_contents(source, destination, *args, **kwargs):
    if boundary == "partial_copy" and Path(source.name).resolve() == Path(backup).resolve():
        content = source.read()
        destination.write(content[:len(content) // 2])
        destination.flush()
        stop("partial_copy")
    return copy_contents(source, destination, *args, **kwargs)
backup_manager.shutil.copyfileobj = restore_contents

fsync = os.fsync
def sync_file(fd):
    fsync(fd)
    if stat.S_ISREG(os.fstat(fd).st_mode):
        stop("file_synced")
os.fsync = sync_file

validate = RecoveryManager.validate_database_file
def validate_candidate(self, filename):
    result = validate(self, filename)
    if str(filename).endswith(".recovery.tmp"):
        stop("candidate_validated")
    return result
RecoveryManager.validate_database_file = validate_candidate

replace = os.replace
def publish(source, destination):
    replace(source, destination)
    stop("replaced")
os.replace = publish

sync_directory = BackupManager._fsync_directory
def finish_sync(directory):
    sync_directory(directory)
    stop("directory_sync_returned")
BackupManager._fsync_directory = staticmethod(finish_sync)

manager = RecoveryManager()
if mode == "automatic":
    assert manager.auto_recover(path, lock_timeout=0)
elif mode == "manual":
    assert manager.restore_from_backup(backup, path, lock_timeout=0)
else:
    db = Database(path, enable_backups=False, auto_recover=True, lock_timeout=0)
    db.close()
stop("acknowledged")
raise AssertionError("recovery boundary was not reached")
'''

_READER = r'''
import json
from pathlib import Path
import sys

from coredb import Database
from coredb.storage.recovery_manager import RecoveryManager

path = sys.argv[1]
manager = RecoveryManager()
assert manager.auto_recover(path, lock_timeout=0)
content = Path(path).read_bytes()
assert manager.auto_recover(path, lock_timeout=0)
assert Path(path).read_bytes() == content
db = Database(path, enable_backups=False, auto_recover=False, lock_timeout=0)
snapshot = {
    "rows": db.execute("SELECT * FROM records ORDER BY id").fetchall(),
    "indexed_rows": db.execute("SELECT * FROM records WHERE label = 'latest'").fetchall(),
    "tables": sorted(db.tables()),
    "revision": db.storage.revision,
    "migration_history": db.storage.migration_history,
}
db.close()
reopened = Database(path, enable_backups=False, auto_recover=False, lock_timeout=0)
assert Path(path).read_bytes() == content
assert reopened.storage.revision == snapshot["revision"]
reopened.execute("INSERT INTO records VALUES (99, 'after-exit')")
reopened.close()
published = Path(path).read_bytes()
assert manager.auto_recover(path, lock_timeout=0)
assert Path(path).read_bytes() == published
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


@pytest.mark.parametrize("mode,target,boundary", [
    pytest.param(mode, target, boundary, id=f"{mode}-{target}-{boundary}")
    for mode, target in [
        ("automatic", "corrupt"), ("automatic", "missing"),
        ("manual", "corrupt"), ("manual", "missing"), ("open", "corrupt"),
    ]
    for boundary in _BOUNDARIES
    if target == "corrupt" or not boundary.startswith("corrupt_copy_")
])
def test_recovery_exit_preserves_backups_and_resumes_with_complete_state(
    tmp_path, mode, target, boundary
):
    path = tmp_path / "recovery-exit.db"
    db = Database(str(path), enable_backups=False, auto_recover=False)
    with db.transaction():
        db.execute("CREATE TABLE records (id int PRIMARY KEY, label str UNIQUE)")
        db.execute("INSERT INTO records VALUES (1, 'original')")
    manager = BackupManager()
    manager.create_backup(str(path))
    with db.transaction():
        db.execute("UPDATE records SET label = 'latest' WHERE id = 1")
        db.execute("INSERT INTO records VALUES (2, 'second')")
        db.execute("CREATE TABLE latest_generation (id int)")
    revision = db.storage.revision
    original = path.read_bytes()
    selected_backup = Path(manager.create_backup(str(path)))
    incomplete = Path(manager.create_backup(str(path)))
    incomplete.write_bytes(original[:len(original) // 2])
    backups = {Path(name): Path(name).read_bytes()
               for name in manager.list_backups(str(path))}
    assert manager.list_backups(str(path))[0] == str(incomplete)
    db.close()
    corrupt = b"\xc1confirmed corruption"
    if target == "corrupt":
        path.write_bytes(corrupt)
    else:
        path.unlink()

    recover = _run_worker(_RECOVER, path, selected_backup, boundary, mode)
    assert recover.returncode == 73, recover.stdout + recover.stderr
    published = boundary in {"replaced", "directory_sync_returned", "acknowledged"}
    if published:
        assert path.read_bytes() == original
    elif target == "corrupt":
        assert path.read_bytes() == corrupt
    else:
        assert not path.exists()
    temporary = list(tmp_path.glob("*.recovery.tmp"))
    if published or boundary.startswith("corrupt_copy_"):
        assert temporary == []
    else:
        candidate, = temporary
        expected = (b"" if boundary == "temp_created" else
                    original[:len(original) // 2] if boundary == "partial_copy"
                    else original)
        assert candidate.read_bytes() == expected
    evidence = list(tmp_path.glob("*.corrupted.*"))
    if target == "corrupt":
        saved_corrupt, = evidence
        assert saved_corrupt.read_bytes() == (
            corrupt[:len(corrupt) // 2] if boundary == "corrupt_copy_partial" else corrupt
        )
    else:
        assert evidence == []
    artifacts = {item: item.read_bytes() for item in temporary + evidence}

    reader = _run_worker(_READER, path)
    assert reader.returncode == 0, reader.stdout + reader.stderr
    assert json.loads(reader.stdout) == {
        "rows": [[1, "latest"], [2, "second"]],
        "indexed_rows": [[1, "latest"]],
        "tables": ["latest_generation", "records"],
        "revision": revision,
        "migration_history": [],
    }
    assert {Path(name): Path(name).read_bytes()
            for name in manager.list_backups(str(path))} == backups
    assert {item: item.read_bytes() for item in artifacts} == artifacts
