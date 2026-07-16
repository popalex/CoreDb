"""
BackupManager - Handles automatic database backups with retention policy.

This module manages timestamped backups and cleanup of old backups.
"""

import os
import shutil
import logging
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, List, Optional

from ..config import DEFAULT_BACKUP_RETENTION, DEFAULT_LOCK_TIMEOUT
from ..exceptions import BackupError
from .file_lock import FileLock

logger = logging.getLogger(__name__)


class BackupManager:
    """Manages database backups with automatic cleanup."""
    
    def __init__(self, retention: int = DEFAULT_BACKUP_RETENTION):
        """
        Initialize BackupManager.
        
        Args:
            retention: Number of backups to keep (default: 5)
        """
        self.retention = self._validate_retention(retention)
    
    def create_backup(self, source_file: str) -> str:
        """
        Create timestamped backup of database file.
        
        Args:
            source_file: Path to database file to backup
            
        Returns:
            Path to created backup file
            
        Raises:
            BackupError: If backup creation fails
        """
        source_path = Path(source_file).expanduser().resolve()
        if not source_path.exists():
            raise BackupError(
                f"Source file does not exist: {source_path}",
                file_path=str(source_path)
            )
        
        # Windows clocks can repeat microsecond-formatted timestamps across
        # rapid calls. Reserve a unique name atomically while preserving the
        # sortable timestamp-only backup format.
        base_timestamp = datetime.now()
        backup_path = None
        try:
            for offset in range(1_000_000):
                timestamp = (base_timestamp + timedelta(microseconds=offset)).strftime(
                    "%Y%m%d_%H%M%S_%f"
                )
                candidate = source_path.with_name(
                    f"{source_path.name}.backup.{timestamp}"
                )
                try:
                    descriptor = os.open(
                        candidate,
                        os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                        0o600,
                    )
                except FileExistsError:
                    continue
                else:
                    os.close(descriptor)
                    backup_path = candidate
                    break
            if backup_path is None:
                raise OSError("could not allocate a unique timestamped backup name")

            shutil.copy2(source_path, backup_path)
            logger.info(f"Created backup: {backup_path}")
            return str(backup_path)
            
        except Exception as e:
            if backup_path is not None:
                try:
                    backup_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise BackupError(
                f"Failed to create backup: {e}",
                file_path=str(source_path)
            )
    
    def list_backups(self, db_file: str) -> List[str]:
        """
        List all backup files for a database, sorted by timestamp (newest first).
        
        Args:
            db_file: Path to main database file
            
        Returns:
            List of backup file paths, sorted newest to oldest
        """
        db_path = Path(db_file).expanduser().resolve()
        backup_prefix = f"{db_path.name}.backup."
        
        backups = []
        try:
            for candidate in db_path.parent.iterdir():
                if candidate.name.startswith(backup_prefix) and candidate.is_file():
                    backups.append(str(candidate))
        except Exception as e:
            logger.warning(f"Error listing backups: {e}")
            return []
        
        # Sort by timestamp (newest first)
        backups.sort(reverse=True)
        return backups
    
    def cleanup_old_backups(self, db_file: str, keep: int = None) -> int:
        """
        Remove old backups, keeping only the most recent N backups.
        
        Args:
            db_file: Path to main database file
            keep: Number of backups to keep (uses self.retention if None)
            
        Returns:
            Number of backups deleted
        """
        if keep is None:
            keep = self.retention
        else:
            keep = self._validate_retention(keep)

        # Zero is the documented unlimited-retention mode.
        if keep == 0:
            logger.debug("Backup cleanup disabled because retention is unlimited")
            return 0
        
        backups = self.list_backups(db_file)
        
        if len(backups) <= keep:
            logger.debug(f"No cleanup needed: {len(backups)} backups <= {keep} retention")
            return 0
        
        # Delete old backups beyond retention limit
        to_delete = backups[keep:]
        deleted_count = 0
        
        for backup_file in to_delete:
            try:
                os.remove(backup_file)
                logger.debug(f"Deleted old backup: {backup_file}")
                deleted_count += 1
            except Exception as e:
                logger.warning(f"Failed to delete backup {backup_file}: {e}")
        
        if deleted_count > 0:
            logger.info(f"Cleaned up {deleted_count} old backup(s), kept {keep} most recent")
        
        return deleted_count
    
    def restore_from_backup(
        self,
        backup_file: str,
        target_file: str,
        *,
        lock_timeout: Optional[float] = DEFAULT_LOCK_TIMEOUT,
        use_locking: bool = True,
        validate_file: Optional[Callable[[str], object]] = None,
    ) -> bool:
        """
        Restore database from a backup file.
        
        Args:
            backup_file: Path to backup file
            target_file: Path to target database file
            
        Returns:
            True if restore successful, False otherwise
            
        Raises:
            BackupError: If restore fails
        """
        backup_path = Path(backup_file).expanduser().resolve()
        target_path = Path(target_file).expanduser().resolve()
        if not backup_path.exists():
            raise BackupError(
                f"Backup file does not exist: {backup_path}",
                file_path=str(backup_path)
            )

        if use_locking:
            with FileLock(
                str(target_path), mode='exclusive', timeout=lock_timeout
            ):
                return self._restore_unlocked(
                    backup_path, target_path, validate_file
                )
        return self._restore_unlocked(backup_path, target_path, validate_file)

    def _restore_unlocked(
        self,
        backup_path: Path,
        target_path: Path,
        validate_file: Optional[Callable[[str], object]],
    ) -> bool:
        """Restore through a durable same-directory temporary file."""
        temp_path = None
        try:
            with backup_path.open('rb') as source:
                # Create backup of current file if it exists
                if target_path.exists():
                    corrupted_backup = target_path.with_name(
                        f"{target_path.name}.corrupted."
                        f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
                    )

                    shutil.copy2(target_path, corrupted_backup)
                    logger.info(f"Saved corrupted file to: {corrupted_backup}")

                file_descriptor, temp_name = tempfile.mkstemp(
                    dir=target_path.parent,
                    prefix=f".{target_path.name}.",
                    suffix='.recovery.tmp',
                )
                temp_path = Path(temp_name)
                with os.fdopen(file_descriptor, 'wb') as destination:
                    shutil.copyfileobj(source, destination)
                    destination.flush()
                    os.fsync(destination.fileno())

            shutil.copystat(backup_path, temp_path)
            if validate_file is not None:
                validate_file(str(temp_path))
            os.replace(temp_path, target_path)
            temp_path = None
            self._fsync_directory(target_path.parent)
            logger.info(f"Restored database from backup: {backup_path}")
            return True

        except Exception as e:
            raise BackupError(
                f"Failed to restore from backup: {e}",
                file_path=str(backup_path)
            ) from e
        finally:
            if temp_path is not None and temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError as exc:
                    logger.warning(
                        "Unable to remove failed recovery file %s: %s",
                        temp_path,
                        exc,
                    )

    @staticmethod
    def _fsync_directory(directory: Path) -> None:
        """Best-effort durability after the atomic replacement is visible."""
        flags = os.O_RDONLY
        if hasattr(os, 'O_DIRECTORY'):
            flags |= os.O_DIRECTORY
        try:
            directory_fd = os.open(directory, flags)
        except OSError as exc:
            logger.warning("Unable to open recovery directory for fsync: %s", exc)
            return
        try:
            os.fsync(directory_fd)
        except OSError as exc:
            logger.warning("Unable to fsync recovery directory: %s", exc)
        finally:
            os.close(directory_fd)
    
    def get_backup_size(self, db_file: str) -> int:
        """
        Calculate total size of all backups in bytes.
        
        Args:
            db_file: Path to main database file
            
        Returns:
            Total size in bytes
        """
        backups = self.list_backups(db_file)
        total_size = 0
        
        for backup_file in backups:
            try:
                total_size += os.path.getsize(backup_file)
            except Exception as e:
                logger.warning(f"Could not get size of {backup_file}: {e}")
        
        return total_size

    @staticmethod
    def _validate_retention(retention: int) -> int:
        """Return a valid retention count; zero means unlimited."""
        if type(retention) is not int or retention < 0:
            raise ValueError("Backup retention must be a non-negative integer")
        return retention
