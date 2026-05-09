"""
BackupManager - Handles automatic database backups with retention policy.

This module manages timestamped backups and cleanup of old backups.
"""

import os
import shutil
import logging
from datetime import datetime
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
        self.retention = retention
    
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
        if not os.path.exists(source_file):
            raise BackupError(
                f"Source file does not exist: {source_file}",
                file_path=source_file
            )
        
        # Generate timestamped backup filename (microseconds for uniqueness)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup_file = f"{source_file}.backup.{timestamp}"
        
        try:
            shutil.copy2(source_file, backup_file)
            logger.info(f"Created backup: {backup_file}")
            return backup_file
            
        except Exception as e:
            raise BackupError(
                f"Failed to create backup: {e}",
                file_path=source_file
            )
    
    def list_backups(self, db_file: str) -> List[str]:
        """
        List all backup files for a database, sorted by timestamp (newest first).
        
        Args:
            db_file: Path to main database file
            
        Returns:
            List of backup file paths, sorted newest to oldest
        """
        backup_pattern = f"{db_file}.backup."
        directory = os.path.dirname(db_file) or '.'
        
        backups = []
        try:
            for filename in os.listdir(directory):
                full_path = os.path.join(directory, filename)
                if full_path.startswith(backup_pattern) and os.path.isfile(full_path):
                    backups.append(full_path)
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
