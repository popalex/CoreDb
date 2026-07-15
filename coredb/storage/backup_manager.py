"""
BackupManager - Handles automatic database backups with retention policy.

This module manages timestamped backups and cleanup of old backups.
"""

import os
import shutil
import logging
from datetime import datetime
from pathlib import Path
from typing import List

from ..config import DEFAULT_BACKUP_RETENTION
from ..exceptions import BackupError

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
        
        # Generate timestamped backup filename (microseconds for uniqueness)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup_path = source_path.with_name(
            f"{source_path.name}.backup.{timestamp}"
        )
        
        try:
            shutil.copy2(source_path, backup_path)
            logger.info(f"Created backup: {backup_path}")
            return str(backup_path)
            
        except Exception as e:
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
    
    def restore_from_backup(self, backup_file: str, target_file: str) -> bool:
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
        if not os.path.exists(backup_file):
            raise BackupError(
                f"Backup file does not exist: {backup_file}",
                file_path=backup_file
            )
        
        try:
            # Create backup of current file if it exists
            if os.path.exists(target_file):
                corrupted_backup = f"{target_file}.corrupted.{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"

                shutil.copy2(target_file, corrupted_backup)
                logger.info(f"Saved corrupted file to: {corrupted_backup}")
            
            # Restore from backup
            shutil.copy2(backup_file, target_file)
            logger.info(f"Restored database from backup: {backup_file}")
            return True
            
        except Exception as e:
            raise BackupError(
                f"Failed to restore from backup: {e}",
                file_path=backup_file
            )
    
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
