"""
Storage Engine for CoreDb.

Handles database persistence using MessagePack serialization.
Includes cross-platform file locking for concurrent access protection.
Includes checksum verification and automatic backup/recovery.
"""

from datetime import datetime, timezone
from contextlib import contextmanager
import copy
import hashlib
import logging
import os
import tempfile
import threading
from typing import Iterator, Optional
import uuid

import msgpack

from ..config import (
    DEFAULT_AUTO_RECOVER,
    DEFAULT_BACKUP_RETENTION,
    DEFAULT_ENABLE_BACKUPS,
    DEFAULT_ENABLE_CHECKSUMS,
    DEFAULT_LOCK_TIMEOUT,
    DEFAULT_MAX_DATABASE_SIZE_BYTES,
    DEFAULT_MAX_TOTAL_ROWS,
    DEFAULT_USE_LOCKING,
)
from .file_lock import (FileLock, PathInput, canonical_database_path)
from .checksum_manager import ChecksumManager
from .backup_manager import BackupManager
from .recovery_manager import RecoveryManager
from .resource_limits import read_bounded_file, validate_positive_limit
from .payload_format import (CURRENT_PAYLOAD_VERSION, CURRENT_SCHEMA_VERSION,
                             PAYLOAD_VERSION_FIELD, SCHEMA_VERSION_FIELD,
                             prepare_payload, validate_payload_version,
                             validate_schema_version)
from ..exceptions import (
    ConcurrentWriteError,
    CorruptionError,
    DatabaseOwnershipError,
    DatabaseResourceLimitError,
    IndeterminateCommitError,
    RecoveryError,
)

logger = logging.getLogger(__name__)


class StorageEngine:
    """
    Manages database state persistence to/from MessagePack files.
    
    Uses cross-platform file locking to prevent database corruption
    from concurrent access. Supports both Windows and Unix-like systems.
    Includes checksum verification and automatic backup/recovery.
    """
    
    def __init__(
        self, 
        filename: PathInput,
        lock_timeout: Optional[float] = DEFAULT_LOCK_TIMEOUT,
        use_locking: bool = DEFAULT_USE_LOCKING,
        enable_backups: bool = DEFAULT_ENABLE_BACKUPS,
        backup_retention: int = DEFAULT_BACKUP_RETENTION,
        enable_checksums: bool = DEFAULT_ENABLE_CHECKSUMS,
        auto_recover: bool = DEFAULT_AUTO_RECOVER,
        max_database_size_bytes: int = DEFAULT_MAX_DATABASE_SIZE_BYTES,
        max_total_rows: int = DEFAULT_MAX_TOTAL_ROWS,
    ):
        """
        Initialize storage engine.
        
        Args:
            filename: Path to the database file
            lock_timeout: Maximum time to wait for file lock (None for infinite, 0 for non-blocking)
            use_locking: Whether to use file locking (can be disabled for testing)
            enable_backups: Create backups before writes
            backup_retention: Number of backups to keep
            enable_checksums: Add/verify checksums for integrity
            auto_recover: Attempt auto-recovery on corruption detection
            max_database_size_bytes: Maximum persisted file size to read/write
            max_total_rows: Maximum persisted rows across all tables
        """
        # All persistence and locking paths use the same canonical identity.
        self.filename = canonical_database_path(filename)
        self.lock_timeout = lock_timeout
        self.use_locking = use_locking
        self.enable_backups = enable_backups
        self.backup_retention = backup_retention
        self.enable_checksums = enable_checksums
        self.auto_recover = auto_recover
        self.max_database_size_bytes = validate_positive_limit(
            max_database_size_bytes, "max_database_size_bytes"
        )
        self.max_total_rows = validate_positive_limit(
            max_total_rows, "max_total_rows"
        )
        self._owner_pid = os.getpid()
        self._owner_thread_id = threading.get_ident()
        self._indeterminate_commit: Optional[tuple[int, int]] = None
        self._file_lock = None
        self._file_lock_depth = 0
        self._lease_publication = None
        self._refresh_required = False
        self._loaded_fingerprint = None
        self._observed_fingerprint = None
        
        # Initialize state
        self._tables = {}
        self._indexes = {}
        self._index_names = {}
        self._primary_keys = {}
        self._migration_history = []
        self._schema_version = CURRENT_SCHEMA_VERSION
        self._revision = 0
        self._loaded_payload_version = CURRENT_PAYLOAD_VERSION
        
        # Initialize corruption detection managers
        self.checksum_manager = ChecksumManager()
        self.backup_manager = BackupManager(retention=backup_retention)
        self.recovery_manager = RecoveryManager(
            checksum_manager=self.checksum_manager,
            backup_manager=self.backup_manager,
            max_database_size_bytes=self.max_database_size_bytes,
            max_total_rows=self.max_total_rows,
        )

    def assert_owner(self) -> None:
        """Reject storage access from a different process or thread."""
        current_pid = os.getpid()
        current_thread_id = threading.get_ident()
        if (current_pid != self._owner_pid or
                current_thread_id != self._owner_thread_id):
            raise DatabaseOwnershipError(
                owner_pid=self._owner_pid,
                owner_thread_id=self._owner_thread_id,
                current_pid=current_pid,
                current_thread_id=current_thread_id,
            )
    
    def assert_usable(self) -> None:
        """Require a new handle after an uncertain publication."""
        self.assert_owner()
        if self._indeterminate_commit is not None:
            previous_revision, attempted_revision = self._indeterminate_commit
            raise IndeterminateCommitError(
                self.filename, previous_revision, attempted_revision
            )

    def _acquire_file_lock(self, mode: str = "exclusive") -> None:
        """Reuse an owned exclusive lock across nested storage operations."""
        self.assert_owner()
        if not self.use_locking:
            return
        if self._file_lock is not None:
            if self._file_lock.mode == "shared" and mode == "exclusive":
                raise RuntimeError("Cannot upgrade an active shared database lock")
            self._file_lock_depth += 1
            return
        lock = FileLock(self.filename, mode=mode, timeout=self.lock_timeout)
        try:
            lock.acquire()
            self._file_lock_depth = 1
            self._file_lock = lock
            self._lease_publication = None
        except BaseException:
            self._file_lock = None
            self._file_lock_depth = 0
            lock.release()
            raise

    def _release_file_lock(self) -> None:
        """Release the final lease, including during handle finalization."""
        if self._file_lock is None:
            return
        self._file_lock_depth -= 1
        if self._file_lock_depth == 0:
            lock = self._file_lock
            self._file_lock = None
            publication = self._lease_publication
            self._lease_publication = None
            try:
                lock.release()
            except BaseException as exc:
                if publication is not None:
                    self._indeterminate_commit = publication
                    raise IndeterminateCommitError(self.filename, *publication) from exc
                raise

    @contextmanager
    def _locked(self, mode: str = "exclusive") -> Iterator[None]:
        self._acquire_file_lock(mode)
        try:
            yield
        finally:
            self._release_file_lock()

    def refresh(self) -> bool:
        """Refresh a changed revision while the caller owns the exclusive lease."""
        self.assert_usable()
        if not self.use_locking:
            return False
        if self._file_lock is None or self._file_lock.mode != "exclusive":
            raise RuntimeError("Refreshing requires an exclusive database lock")
        try:
            changed = self._read_persisted_revision() != self._revision
            changed = changed or self._observed_fingerprint != self._loaded_fingerprint
        except CorruptionError:
            changed = True
        if changed or self._refresh_required:
            self.load()
            return True
        return False

    def load(self):
        """
        Load database state from MessagePack file with corruption detection.
        
        If file doesn't exist, initializes empty database state.
        Uses shared (read) lock to allow concurrent reads.
        Verifies checksums and attempts auto-recovery if corruption detected.
        
        Raises:
            FileLockTimeoutError: If lock cannot be acquired within timeout
            FileLockError: If locking fails for other reasons
            CorruptionError: If corruption detected and recovery fails
        """
        self.assert_usable()
        self._refresh_required = True
        try:
            self._load_once()
        except FileNotFoundError:
            logger.debug(f"Database file {self.filename} not found, initializing empty database")
            self._initialize_empty_state()
        except CorruptionError as original_error:
            if not self.auto_recover:
                raise

            # Standalone loads release their shared lock before recovery.
            # An existing exclusive lease also covers restoration.
            logger.info("Attempting automatic recovery for %s", self.filename)
            recovered = self.recovery_manager.auto_recover(
                self.filename,
                lock_timeout=self.lock_timeout,
                use_locking=self.use_locking and self._file_lock is None,
            )
            if not recovered:
                backups = self.backup_manager.list_backups(self.filename)
                raise CorruptionError(
                    f"Database corrupted and recovery failed: {self.filename}",
                    file_path=self.filename,
                    backup_available=bool(backups),
                ) from original_error

            logger.info("Recovery successful, retrying load")
            self._load_once()

        self._publish_pending_migration()
        self._refresh_required = False

    def _load_once(self) -> None:
        """Load once while holding the configured shared lock."""
        with self._locked("shared"):
            self._load_from_file()
    
    def _initialize_empty_state(self):
        """Initialize empty database state."""
        self._tables = {}
        self._indexes = {}
        self._index_names = {}
        self._primary_keys = {}
        self._migration_history = []
        self._schema_version = CURRENT_SCHEMA_VERSION
        self._revision = 0
        self._loaded_payload_version = CURRENT_PAYLOAD_VERSION
        self._loaded_fingerprint = None
    
    def _load_from_file(self):
        """
        Internal method to load data from file with corruption detection.
        
        Raises:
            CorruptionError: If corruption detected and recovery fails
        """
        if not os.path.exists(self.filename):
            raise FileNotFoundError(f"Database file not found: {self.filename}")
        
        try:
            file_content = read_bounded_file(
                self.filename, self.max_database_size_bytes
            )
            
            # Verify checksum if enabled
            if self.enable_checksums:
                if self.checksum_manager.has_checksum_header(file_content):
                    # New format with checksum
                    try:
                        data, is_valid = self.checksum_manager.extract_and_verify(file_content)
                        
                        if not is_valid:
                            logger.warning(f"Checksum verification failed for {self.filename}")
                            backups = self.backup_manager.list_backups(self.filename)
                            raise CorruptionError(
                                f"Database corruption detected: {self.filename}",
                                file_path=self.filename,
                                backup_available=bool(backups),
                            )
                    except ValueError as e:
                        # Invalid header format
                        logger.error(f"Invalid checksum header: {e}")
                        raise CorruptionError(
                            f"Invalid database format: {e}",
                            file_path=self.filename
                        )
                else:
                    # Old format without checksum
                    logger.debug(f"Loading old format file (no checksum): {self.filename}")
                    data = file_content
            else:
                # Checksums disabled
                data = file_content
            
            # Deserialize MessagePack
            # Legacy files persisted index values as MessagePack map keys.  Those
            # keys may be integers, floats, booleans, or None, so they cannot be
            # decoded with msgpack's default strict_map_key=True setting.  Index
            # contents are derived data and are rebuilt below from rows and
            # index_names rather than trusted from the file.
            state = msgpack.unpackb(data, raw=False, strict_map_key=False)
            if not isinstance(state, dict):
                raise CorruptionError(
                    "Database payload must be a mapping",
                    file_path=self.filename,
                )
            loaded_version = validate_payload_version(state, self.filename)
            state = prepare_payload(
                state,
                self.filename,
                max_total_rows=self.max_total_rows,
            )
            self._tables = state.get('tables', {})
            self._index_names = state.get('index_names', {})
            self._primary_keys = state.get('primary_keys', {})
            self._migration_history = state['migration_history']
            self._schema_version = state[SCHEMA_VERSION_FIELD]
            self._revision = self._validate_revision(state.get('revision', 0))
            self._indexes = self._rebuild_indexes(state.get('indexes', {}))
            self._loaded_payload_version = loaded_version
            self._loaded_fingerprint = hashlib.sha256(file_content).digest()
            logger.debug(f"Database loaded from {self.filename}")
            
        except (ValueError, TypeError, msgpack.exceptions.ExtraData) as e:
            logger.error(f"MessagePack deserialization failed: {e}")
            raise CorruptionError(
                f"Database file corrupted (invalid MessagePack data): {self.filename}",
                file_path=self.filename
            )
        except Exception as e:
            if isinstance(e, CorruptionError):
                raise
            logger.error(f"Failed to load database: {e}")
            raise
    
    def save(self):
        """
        Save current database state to MessagePack file with backup and checksum.
        
        Uses exclusive (write) lock to prevent concurrent writes
        and ensure data integrity. Creates backup before writing.
        
        Raises:
            FileLockTimeoutError: If lock cannot be acquired within timeout
            FileLockError: If locking fails for other reasons
        """
        self.assert_usable()
        with self._locked():
            self._save_to_file()

    def save_state(self, state: dict) -> None:
        """Durably persist a candidate state without publishing it in memory."""
        self.assert_usable()
        with self._locked():
            self._save_to_file(state)

    def _save_to_file(
        self,
        state: Optional[dict] = None,
        *,
        create_backup: bool = True,
    ):
        """
        Internal method to save data to file with backup and checksum.
        
        Uses atomic write pattern: write to temp file, then rename.
        This prevents partial writes from corrupting the database.
        """
        persisted_revision = self._read_persisted_revision()
        if persisted_revision != self._revision:
            raise ConcurrentWriteError(
                self.filename,
                expected_revision=self._revision,
                actual_revision=persisted_revision,
            )
        previous_revision = self._revision
        next_revision = previous_revision + 1

        # Create backup before save if enabled
        if create_backup and self.enable_backups and os.path.exists(self.filename):
            # Enabling backups is a durability policy, not a best-effort hint.
            # A failed pre-write copy must abort before serialization or
            # publication so callers never receive a successful write without
            # the recovery point they configured.
            self.backup_manager.create_backup(self.filename)
            try:
                self.backup_manager.cleanup_old_backups(self.filename, self.backup_retention)
            except Exception as e:
                # Retention cleanup does not invalidate the backup that was
                # just created, so it remains safe to continue the save.
                logger.warning("Backup retention cleanup failed: %s", e)
        
        # Serialize to MessagePack
        source = state if state is not None else self._get_state()
        data = {
            PAYLOAD_VERSION_FIELD: CURRENT_PAYLOAD_VERSION,
            SCHEMA_VERSION_FIELD: self._schema_version,
            'tables': source.get('tables', {}),
            # Index contents are derived from rows and index_names.  Persisting
            # them duplicated data, coupled the format to row positions, and
            # made numeric index keys impossible to load with safe MessagePack
            # defaults.  Keep the field for backward-compatible payload shape.
            'indexes': {},
            'index_names': source.get('index_names', {}),
            'primary_keys': source.get('primary_keys', {}),
            'migration_history': source.get(
                'migration_history', self._migration_history
            ),
            'revision': next_revision,
        }
        data = prepare_payload(
            data,
            self.filename,
            max_total_rows=self.max_total_rows,
        )
        msgpack_data = msgpack.packb(data, use_bin_type=True)
        
        # Add checksum if enabled
        if self.enable_checksums:
            file_content = self.checksum_manager.add_checksum_header(msgpack_data)
        else:
            file_content = msgpack_data
        if len(file_content) > self.max_database_size_bytes:
            raise DatabaseResourceLimitError(
                "file size",
                self.max_database_size_bytes,
                len(file_content),
                self.filename,
            )
        
        # Get directory of the database file
        dir_path = os.path.dirname(os.path.abspath(self.filename)) or '.'
        
        # Write to temporary file first (atomic write)
        fd, temp_path = tempfile.mkstemp(dir=dir_path, suffix='.tmp')
        replaced = False
        try:
            with os.fdopen(fd, 'wb') as file:
                if file.write(file_content) != len(file_content):
                    raise OSError("Incomplete database candidate write")
                file.flush()
                os.fsync(file.fileno())

            # The payload is already validated. Require its exact serialized bytes.
            if read_bounded_file(temp_path, self.max_database_size_bytes) != file_content:
                raise CorruptionError(
                    "Written database candidate differs from the validated state",
                    file_path=self.filename,
                )

            os.replace(temp_path, self.filename)
            replaced = True
            if self._file_lock is not None:
                self._lease_publication = (previous_revision, next_revision)

            self._fsync_directory(dir_path)
            self._revision = next_revision
            self._loaded_payload_version = CURRENT_PAYLOAD_VERSION
            self._loaded_fingerprint = hashlib.sha256(file_content).digest()

            logger.debug(f"Database saved to {self.filename}")
        except BaseException as exc:
            if replaced:
                self._indeterminate_commit = (previous_revision, next_revision)
                raise IndeterminateCommitError(
                    self.filename, previous_revision, next_revision
                ) from exc
            # Clean up temp file on error
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            raise

    def _publish_pending_migration(self) -> None:
        """Durably publish a validated legacy candidate under exclusive lock."""
        if self._loaded_payload_version >= CURRENT_PAYLOAD_VERSION:
            return

        def publish() -> None:
            persisted_version = self._read_persisted_payload_version()
            if persisted_version == CURRENT_PAYLOAD_VERSION:
                self._load_from_file()
                return
            persisted_revision = self._read_persisted_revision()
            if persisted_revision != self._revision:
                raise ConcurrentWriteError(
                    self.filename,
                    expected_revision=self._revision,
                    actual_revision=persisted_revision,
                )
            backup = self.backup_manager.create_backup(self.filename)
            self.recovery_manager.validate_database_file(backup)
            original_revision = self._revision
            with open(backup, "rb") as backup_file:
                rollback_sha256 = hashlib.sha256(backup_file.read()).hexdigest()
            migration_history = [
                *self._migration_history,
                {
                    "migration_id": uuid.uuid4().hex,
                    "source_version": persisted_version,
                    "target_version": CURRENT_PAYLOAD_VERSION,
                    "source_revision": original_revision,
                    "target_revision": original_revision + 1,
                    "migrated_at": datetime.now(timezone.utc).isoformat(),
                    "rollback_backup": os.path.basename(backup),
                    "rollback_sha256": rollback_sha256,
                },
            ]
            expected = {
                PAYLOAD_VERSION_FIELD: CURRENT_PAYLOAD_VERSION,
                SCHEMA_VERSION_FIELD: CURRENT_SCHEMA_VERSION,
                "tables": self._tables,
                "indexes": {},
                "index_names": self._index_names,
                "primary_keys": self._primary_keys,
                "migration_history": migration_history,
                "revision": original_revision + 1,
            }
            expected = msgpack.unpackb(
                msgpack.packb(expected, use_bin_type=True),
                raw=False,
                strict_map_key=False,
            )
            try:
                migration_state = {
                    **self._get_state(),
                    "migration_history": migration_history,
                }
                self._save_to_file(migration_state, create_backup=False)
                reopened = self.recovery_manager.validate_database_file(self.filename)
                if reopened != expected:
                    raise CorruptionError(
                        "Migrated database did not reopen with the expected state",
                        file_path=self.filename,
                    )
                self._migration_history = migration_history
            except IndeterminateCommitError:
                # The new generation may be committed. Preserve it and its backup.
                raise
            except Exception as migration_error:
                try:
                    self.recovery_manager.restore_from_backup(
                        backup,
                        self.filename,
                        use_locking=False,
                    )
                    self._revision = original_revision
                    self._loaded_payload_version = persisted_version
                except Exception as restore_error:
                    raise RecoveryError(
                        "Payload migration failed and the verified original "
                        f"generation could not be restored: {restore_error}",
                        file_path=self.filename,
                        attempted_backups=1,
                    ) from migration_error
                raise

        with self._locked():
            publish()

    def _read_persisted_payload_version(self) -> int:
        """Read the on-disk payload version while holding the write lock."""
        state = self._read_persisted_state_metadata()
        if state is None:
            return CURRENT_PAYLOAD_VERSION
        return validate_payload_version(state, self.filename)

    @staticmethod
    def _fsync_directory(dir_path: str) -> None:
        """Require directory sync on POSIX; Windows has no equivalent here."""
        if os.name == 'nt':
            return
        flags = os.O_RDONLY
        if hasattr(os, 'O_DIRECTORY'):
            flags |= os.O_DIRECTORY
        directory_fd = os.open(dir_path, flags)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)

    @property
    def revision(self) -> int:
        """Return the loaded revision for diagnostics in the owning context."""
        self.assert_owner()
        return self._revision

    @property
    def schema_version(self) -> int:
        """Return the loaded schema version in the owning context."""
        self.assert_owner()
        return self._schema_version

    @property
    def tables(self) -> dict:
        """Return a detached copy of loaded tables."""
        self.assert_usable()
        return copy.deepcopy(self._tables)

    @property
    def indexes(self) -> dict:
        """Return a detached copy of loaded indexes."""
        self.assert_usable()
        return copy.deepcopy(self._indexes)

    @property
    def index_names(self) -> dict:
        """Return a detached copy of loaded index names."""
        self.assert_usable()
        return copy.deepcopy(self._index_names)

    @property
    def primary_keys(self) -> dict:
        """Return a detached copy of loaded primary keys."""
        self.assert_usable()
        return copy.deepcopy(self._primary_keys)

    @property
    def migration_history(self) -> list:
        """Return a detached copy of loaded migration history."""
        self.assert_usable()
        return copy.deepcopy(self._migration_history)

    def get_state(self) -> dict:
        """Return a detached snapshot of loaded storage state."""
        return copy.deepcopy(self._get_state())

    def _get_state(self) -> dict:
        """
        Get current database state as a dictionary.
        
        Returns:
            Dictionary containing tables, indexes, index_names, and primary_keys
        """
        self.assert_usable()
        return {
            'tables': self._tables,
            'indexes': self._indexes,
            'index_names': self._index_names,
            'primary_keys': self._primary_keys,
            'migration_history': self._migration_history,
            'schema_version': self._schema_version,
            'revision': self._revision,
        }
    
    def set_state(self, state: dict):
        """
        Adopt an independent copy of loaded state without writing a file.

        This low-level helper does not validate a full candidate or provide
        Database transaction semantics.
        
        Args:
            state: Dictionary containing tables, indexes, index_names, and primary_keys
        """
        self.assert_usable()
        state = copy.deepcopy(state)
        revision = self._validate_revision(state.get('revision', self._revision))
        schema_version = validate_schema_version(
            {SCHEMA_VERSION_FIELD: state.get(SCHEMA_VERSION_FIELD, self._schema_version)},
            self.filename,
        )
        self._tables = state.get('tables', {})
        self._indexes = state.get('indexes', {})
        self._index_names = state.get('index_names', {})
        self._primary_keys = state.get('primary_keys', {})
        self._migration_history = state.get(
            'migration_history', self._migration_history
        )
        self._schema_version = schema_version
        self._revision = revision

    def _read_persisted_revision(self) -> int:
        """Read the current on-disk revision while the caller owns the write lock."""
        state = self._read_persisted_state_metadata()
        if state is None:
            return 0
        payload_version = validate_payload_version(state, self.filename)
        if payload_version == CURRENT_PAYLOAD_VERSION:
            validate_schema_version(state, self.filename)
        return self._validate_revision(state.get('revision', 0))

    def _read_persisted_state_metadata(self) -> Optional[dict]:
        """Decode persisted metadata while the caller owns the write lock."""
        if not os.path.exists(self.filename):
            self._observed_fingerprint = None
            return None

        file_content = read_bounded_file(
            self.filename, self.max_database_size_bytes
        )
        self._observed_fingerprint = hashlib.sha256(file_content).digest()

        # An empty path created by tempfile is equivalent to a not-yet-created
        # database for a fresh StorageEngine. A previously loaded engine has a
        # non-zero revision and will still detect truncation as a conflict.
        if not file_content:
            return None

        data = file_content
        if self.checksum_manager.has_checksum_header(file_content):
            data, is_valid = self.checksum_manager.extract_and_verify(file_content)
            if not is_valid:
                raise CorruptionError(
                    f"Database corruption detected: {self.filename}",
                    file_path=self.filename,
                )

        try:
            state = msgpack.unpackb(data, raw=False, strict_map_key=False)
        except (ValueError, msgpack.exceptions.ExtraData) as exc:
            raise CorruptionError(
                f"Cannot read database revision: {exc}",
                file_path=self.filename,
            ) from exc
        if not isinstance(state, dict):
            raise CorruptionError(
                "Database payload must be a mapping",
                file_path=self.filename,
            )
        return state

    def _validate_revision(self, revision: object) -> int:
        """Validate persisted optimistic-concurrency metadata."""
        if type(revision) is not int or revision < 0:
            raise CorruptionError(
                f"Invalid database revision: {revision!r}",
                file_path=self.filename,
            )
        return revision

    def _rebuild_indexes(self, legacy_indexes: dict) -> dict:
        """Rebuild persisted indexes from authoritative rows and definitions.

        Older files may not contain ``index_names``.  In that case retain their
        decoded index data so they remain readable; the next schema operation
        can register definitions and future saves will omit derived contents.
        """
        if not self._index_names:
            return legacy_indexes

        rebuilt = {}
        for index_name, index_info in self._index_names.items():
            if not isinstance(index_info, (list, tuple)) or len(index_info) != 2:
                raise CorruptionError(
                    f"Invalid index definition for {index_name}: {index_info!r}",
                    file_path=self.filename,
                )

            table_name, column_name = index_info
            table = self._tables.get(table_name)
            if table is None:
                raise CorruptionError(
                    f"Index {index_name} references missing table {table_name}",
                    file_path=self.filename,
                )

            columns = {column.get('name') for column in table.get('columns', [])}
            if column_name not in columns:
                raise CorruptionError(
                    f"Index {index_name} references missing column "
                    f"{table_name}.{column_name}",
                    file_path=self.filename,
                )

            column_index = rebuilt.setdefault(table_name, {}).setdefault(column_name, {})
            for row_position, row in enumerate(table.get('rows', [])):
                value = row.get(column_name)
                column_index.setdefault(value, []).append(row_position)

        return rebuilt
