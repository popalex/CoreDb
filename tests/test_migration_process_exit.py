"""Verify migration publication and rollback after abrupt process exit."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import msgpack
import pytest

from coredb.storage.backup_manager import BackupManager
from coredb.storage.checksum_manager import ChecksumManager
from coredb.storage.payload_format import CURRENT_PAYLOAD_VERSION


_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_WRITER = r'''
import os
from pathlib import Path
import stat
import sys

from coredb import Database
from coredb.exceptions import CorruptionError
from coredb.storage import backup_manager, storage_engine
from coredb.storage.backup_manager import BackupManager
from coredb.storage.recovery_manager import RecoveryManager

path, boundary = sys.argv[1:]
rolling_back = False

def stop(name):
    if boundary == name:
        os._exit(73)

copy = backup_manager.shutil.copy2
def copy_backup(source, destination, *args, **kwargs):
    stop("backup_reserved")
    if boundary == "backup_partial_copy":
        content = Path(source).read_bytes()
        with open(destination, "wb") as output:
            output.write(content[:len(content) // 2])
            output.flush()
            stop("backup_partial_copy")
    return copy(source, destination, *args, **kwargs)
backup_manager.shutil.copy2 = copy_backup

backup = BackupManager.create_backup
def create_backup(self, filename):
    result = backup(self, filename)
    stop("backup_created")
    return result
BackupManager.create_backup = create_backup

validate = RecoveryManager.validate_database_file
def validate_file(self, filename):
    global rolling_back
    result = validate(self, filename)
    if filename == path:
        stop("reopened_validated")
        if boundary.startswith("rollback_"):
            rolling_back = True
            raise CorruptionError("injected migration validation failure", file_path=path)
    elif filename.endswith(".recovery.tmp"):
        stop("rollback_verified")
    elif not rolling_back:
        stop("backup_verified")
    return result
RecoveryManager.validate_database_file = validate_file

mkstemp = storage_engine.tempfile.mkstemp
def create_temp(*args, **kwargs):
    result = mkstemp(*args, **kwargs)
    stop("rollback_temp_created" if rolling_back else "temp_created")
    return result
storage_engine.tempfile.mkstemp = create_temp

fsync = os.fsync
def sync_file(fd):
    fsync(fd)
    if stat.S_ISREG(os.fstat(fd).st_mode):
        stop("rollback_file_synced" if rolling_back else "file_synced")
os.fsync = sync_file

read = storage_engine.read_bounded_file
def read_candidate(filename, max_bytes):
    result = read(filename, max_bytes)
    if filename.endswith(".tmp"):
        stop("candidate_read")
    return result
storage_engine.read_bounded_file = read_candidate

replace = os.replace
def publish(source, destination):
    replace(source, destination)
    stop("rollback_replaced" if rolling_back else "replaced")
os.replace = publish

sync_migration = storage_engine.StorageEngine._fsync_directory
def sync_migration_directory(directory):
    sync_migration(directory)
    stop("directory_sync_returned")
storage_engine.StorageEngine._fsync_directory = staticmethod(sync_migration_directory)

sync_restore = BackupManager._fsync_directory
def sync_restore_directory(directory):
    sync_restore(directory)
    stop("rollback_directory_sync_returned")
BackupManager._fsync_directory = staticmethod(sync_restore_directory)

restore = RecoveryManager.restore_from_backup
def restore_backup(self, *args, **kwargs):
    result = restore(self, *args, **kwargs)
    stop("rollback_returned")
    return result
RecoveryManager.restore_from_backup = restore_backup

Database(path, enable_backups=False, auto_recover=False, lock_timeout=0)
stop("acknowledged")
raise AssertionError("migration boundary was not reached")
'''

_READER = r'''
import hashlib
import json
from pathlib import Path
import sys

from coredb import Database

path = sys.argv[1]
db = Database(path, enable_backups=False, auto_recover=False, lock_timeout=0)
published = Path(path).read_bytes()
snapshot = {
    "rows": db.execute("SELECT * FROM records").fetchall(),
    "indexed_rows": db.execute("SELECT * FROM records WHERE id = 1").fetchall(),
    "revision": db.storage.revision,
    "history": db.storage.migration_history,
    "sha256": hashlib.sha256(published).hexdigest(),
}
db.close()
reopened = Database(path, enable_backups=False, auto_recover=False, lock_timeout=0)
assert Path(path).read_bytes() == published
assert reopened.storage.revision == snapshot["revision"]
assert reopened.storage.migration_history == snapshot["history"]
reopened.execute("INSERT INTO records VALUES (2)")
reopened.close()
final = Database(path, enable_backups=False, auto_recover=False, lock_timeout=0)
assert final.execute("SELECT * FROM records ORDER BY id") == [(1,), (2,)]
assert final.storage.revision == snapshot["revision"] + 1
assert final.storage.migration_history == snapshot["history"]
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


def _write_legacy(path, version):
    state = {
        "tables": {
            "records": {
                "columns": [{"name": "id", "type": "int", "primary_key": True,
                             "not_null": False, "unique": False}],
                "rows": [{"id": 1}],
            },
        },
        "indexes": {},
        "index_names": {"records_id": ["records", "id"]},
        "primary_keys": {"records": "id"},
        "revision": 5,
    }
    if version:
        state["payload_version"] = version
    if version == 2:
        state["migration_history"] = []
    original = msgpack.packb(state, use_bin_type=True)
    path.write_bytes(original)
    return original


def _decode(content):
    checksum = ChecksumManager()
    if checksum.has_checksum_header(content):
        content, valid = checksum.extract_and_verify(content)
        assert valid
    return msgpack.unpackb(content, raw=False, strict_map_key=False)


@pytest.mark.parametrize("version", [0, 1, 2])
@pytest.mark.parametrize("boundary", [
    "backup_reserved", "backup_partial_copy", "backup_created", "backup_verified",
    "temp_created", "file_synced",
    "candidate_read", "replaced", "directory_sync_returned",
    "reopened_validated", "acknowledged", "rollback_temp_created",
    "rollback_file_synced", "rollback_verified", "rollback_replaced",
    "rollback_directory_sync_returned", "rollback_returned",
])
def test_migration_exit_preserves_generation_backup_and_single_audit(
    tmp_path, version, boundary
):
    path = tmp_path / "migration-exit.db"
    original = _write_legacy(path, version)
    original_sha = hashlib.sha256(original).hexdigest()

    writer = _run_worker(_WRITER, path, boundary)
    assert writer.returncode == 73, writer.stdout + writer.stderr
    after_exit = path.read_bytes()
    remains_migrated = boundary in {
        "replaced", "directory_sync_returned", "reopened_validated",
        "acknowledged", "rollback_temp_created", "rollback_file_synced",
        "rollback_verified",
    }
    if remains_migrated:
        migrated = _decode(after_exit)
        assert migrated["payload_version"] == CURRENT_PAYLOAD_VERSION
        assert migrated["revision"] == 6
        assert len(migrated["migration_history"]) == 1
    else:
        assert after_exit == original
    backups = BackupManager().list_backups(str(path))
    assert len(backups) == 1
    interrupted_copy = boundary in {"backup_reserved", "backup_partial_copy"}
    backup_bytes = (b"" if boundary == "backup_reserved" else
                    original[:len(original) // 2] if interrupted_copy else original)
    interrupted_backup = Path(backups[0])
    assert interrupted_backup.read_bytes() == backup_bytes

    reader = _run_worker(_READER, path)
    assert reader.returncode == 0, reader.stdout + reader.stderr
    snapshot = json.loads(reader.stdout)
    assert snapshot["rows"] == [[1]]
    assert snapshot["indexed_rows"] == [[1]]
    assert snapshot["revision"] == 6
    assert len(snapshot["history"]) == 1
    audit = snapshot["history"][0]
    assert audit["source_version"] == version
    assert audit["target_version"] == CURRENT_PAYLOAD_VERSION
    assert audit["source_revision"] == 5
    assert audit["target_revision"] == 6
    assert audit["rollback_sha256"] == original_sha
    assert (tmp_path / audit["rollback_backup"]).read_bytes() == original
    if remains_migrated:
        assert snapshot["sha256"] == hashlib.sha256(after_exit).hexdigest()
        assert snapshot["history"] == migrated["migration_history"]
    backups = BackupManager().list_backups(str(path))
    assert len(backups) == (1 if remains_migrated else 2)
    assert interrupted_backup.read_bytes() == backup_bytes
    assert all(Path(backup).read_bytes() == original for backup in backups
               if not interrupted_copy or Path(backup) != interrupted_backup)
