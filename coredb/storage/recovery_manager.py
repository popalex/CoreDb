"""
RecoveryManager - Handles database corruption detection and recovery.

This module coordinates checksum verification and backup restoration.
"""

import os
import logging
import msgpack
from typing import Optional, Dict, List
from ..config import (DEFAULT_LOCK_TIMEOUT, DEFAULT_MAX_DATABASE_SIZE_BYTES,
                      DEFAULT_MAX_TOTAL_ROWS)
from .checksum_manager import ChecksumManager
from .backup_manager import BackupManager
from .file_lock import FileLock
from .payload_format import prepare_payload
from .resource_limits import read_bounded_file, validate_positive_limit
from ..exceptions import (DatabaseResourceLimitError,
                          UnsupportedDatabaseSchemaVersionError,
                          UnsupportedDatabaseVersionError)

logger = logging.getLogger(__name__)


class RecoveryManager:
    """Manages corruption detection and recovery operations."""
    
    def __init__(
        self,
        checksum_manager: ChecksumManager = None,
        backup_manager: BackupManager = None,
        max_database_size_bytes: int = DEFAULT_MAX_DATABASE_SIZE_BYTES,
        max_total_rows: int = DEFAULT_MAX_TOTAL_ROWS,
    ):
        """
        Initialize RecoveryManager.
        
        Args:
            checksum_manager: ChecksumManager instance (creates new if None)
            backup_manager: BackupManager instance (creates new if None)
            max_database_size_bytes: Maximum recovery-candidate size to read
            max_total_rows: Maximum rows allowed in a recovery candidate
        """
        self.checksum_manager = checksum_manager or ChecksumManager()
        self.backup_manager = backup_manager or BackupManager()
        self.max_database_size_bytes = validate_positive_limit(
            max_database_size_bytes, "max_database_size_bytes"
        )
        self.max_total_rows = validate_positive_limit(
            max_total_rows, "max_total_rows"
        )
    
    @staticmethod
    def _file_exists(file_path: str) -> bool:
        """Distinguish a missing path from a failed filesystem query."""
        try:
            os.stat(file_path)
        except FileNotFoundError:
            return False
        return True

    def detect_corruption(self, file_path: str) -> bool:
        """
        Check if database file is corrupted.
        
        Args:
            file_path: Path to database file
            
        Returns:
            True if corrupted, False if valid

        Raises:
            OSError: If metadata or file contents cannot be read
            DatabaseResourceLimitError: If validation exceeds a configured limit
            UnsupportedDatabaseVersionError: If the payload version is newer
            UnsupportedDatabaseSchemaVersionError: If the schema version is newer
        """
        if not self._file_exists(file_path):
            return False
        
        try:
            self.validate_database_file(file_path)
            return False
            
        except (OSError, DatabaseResourceLimitError, UnsupportedDatabaseVersionError,
                UnsupportedDatabaseSchemaVersionError):
            raise
        except Exception as e:
            logger.error(f"Error detecting corruption: {e}")
            return True
    
    def find_latest_valid_backup(self, db_file: str) -> Optional[str]:
        """
        Find the most recent backup with valid checksum.
        
        Args:
            db_file: Path to main database file
            
        Returns:
            Path to latest valid backup, or None if no valid backup found
        """
        backups = self.backup_manager.list_backups(db_file)
        
        for backup_file in backups:
            try:
                self.validate_database_file(backup_file)
                logger.info(f"Found valid backup: {backup_file}")
                return backup_file

            except OSError:
                # An unreadable newer backup must not authorize an older restore.
                raise
            except Exception as e:
                logger.warning(f"Error checking backup {backup_file}: {e}")
                continue
        
        logger.warning(f"No valid backup found for {db_file}")
        return None

    def validate_database_file(self, file_path: str) -> dict:
        """Read and fully validate one database or recovery candidate."""
        file_content = read_bounded_file(
            file_path, self.max_database_size_bytes
        )
        return self._validate_file_content(file_content, file_path)

    def _validate_file_content(self, file_content: bytes, file_path: str) -> dict:
        """Validate the checksum envelope and deserialize database state."""
        data = file_content
        if self.checksum_manager.has_checksum_header(file_content):
            data, is_valid = self.checksum_manager.extract_and_verify(file_content)
            if not is_valid:
                raise ValueError("checksum verification failed")

        state = msgpack.unpackb(data, raw=False, strict_map_key=False)
        if not isinstance(state, dict):
            raise ValueError("database payload must be a mapping")
        return prepare_payload(
            state,
            file_path,
            max_total_rows=self.max_total_rows,
        )
    
    def auto_recover(
        self,
        db_file: str,
        *,
        lock_timeout: Optional[float] = DEFAULT_LOCK_TIMEOUT,
        use_locking: bool = True,
    ) -> bool:
        """
        Attempt automatic recovery from corruption.
        
        Workflow:
        1. Detect corruption
        2. Find latest valid backup
        3. Restore from backup
        
        Args:
            db_file: Path to database file
            
        Returns:
            True if recovery successful, False otherwise
        """
        logger.info(f"Attempting auto-recovery for {db_file}")
        if use_locking:
            with FileLock(db_file, mode='exclusive', timeout=lock_timeout):
                return self._auto_recover_unlocked(db_file)
        return self._auto_recover_unlocked(db_file)

    def _auto_recover_unlocked(self, db_file: str) -> bool:
        """Recover while the caller owns the exclusive database lock."""
        # A competing recovery may have completed while this caller waited.
        # Treat the now-healthy file as success instead of restoring stale data.
        if self._file_exists(db_file) and not self.detect_corruption(db_file):
            logger.info("Database is already healthy; recovery is unnecessary")
            return True

        # Find valid backup
        valid_backup = self.find_latest_valid_backup(db_file)
        
        if not valid_backup:
            logger.error("Auto-recovery failed: no valid backup found")
            return False
        
        # Restore from backup
        try:
            self.restore_from_backup(
                valid_backup,
                db_file,
                use_locking=False,
            )
            logger.info(f"Auto-recovery successful from {valid_backup}")
            return True
            
        except OSError:
            raise
        except Exception as e:
            logger.error(f"Auto-recovery failed during restore: {e}")
            return False

    def restore_from_backup(
        self,
        backup_file: str,
        db_file: str,
        *,
        lock_timeout: Optional[float] = DEFAULT_LOCK_TIMEOUT,
        use_locking: bool = True,
    ) -> bool:
        """Validate and atomically restore one database backup."""
        self.validate_database_file(backup_file)
        return self.backup_manager.restore_from_backup(
            backup_file,
            db_file,
            lock_timeout=lock_timeout,
            use_locking=use_locking,
            validate_file=self.validate_database_file,
        )
    
    def corruption_report(self, db_file: str) -> Dict:
        """
        Generate detailed corruption report.
        
        Args:
            db_file: Path to database file
            
        Returns:
            Dictionary with corruption status and recovery options
        """
        report = {
            'file': db_file,
            'exists': self._file_exists(db_file),
            'is_corrupt': False,
            'has_checksum': False,
            'backups': [],
            'valid_backups': [],
            'can_recover': False
        }
        
        if not report['exists']:
            return report
        
        # Check corruption
        report['is_corrupt'] = self.detect_corruption(db_file)
        
        # Check if file has checksum
        try:
            file_content = read_bounded_file(
                db_file, self.max_database_size_bytes
            )
            report['has_checksum'] = self.checksum_manager.has_checksum_header(file_content)
        except OSError:
            raise
        except Exception as e:
            logger.error(f"Error reading file for report: {e}")
        
        # List all backups
        report['backups'] = self.backup_manager.list_backups(db_file)
        
        # Identify valid backups
        for backup in report['backups']:
            if not self.detect_corruption(backup):
                report['valid_backups'].append(backup)
        
        # Determine if recovery is possible
        report['can_recover'] = len(report['valid_backups']) > 0
        
        return report
    
    def manual_recovery_info(self, db_file: str) -> Dict:
        """
        Provide information for manual recovery.
        
        Args:
            db_file: Path to database file
            
        Returns:
            Dictionary with recovery instructions and options
        """
        report = self.corruption_report(db_file)
        
        info = {
            'status': 'unknown',
            'message': '',
            'recommended_action': '',
            'available_backups': report['valid_backups']
        }
        
        if not report['exists']:
            info['status'] = 'missing'
            info['message'] = f"Database file does not exist: {db_file}"
            info['recommended_action'] = "Create new database or restore from external backup"
            
        elif not report['is_corrupt']:
            info['status'] = 'healthy'
            info['message'] = f"Database is not corrupted: {db_file}"
            info['recommended_action'] = "No action needed"
            
        elif report['can_recover']:
            info['status'] = 'recoverable'
            info['message'] = (
                f"Database corrupted but {len(report['valid_backups'])} "
                f"valid backup(s) available"
            )
            info['recommended_action'] = (
                f"Use RecoveryManager.auto_recover() or manually restore from: "
                f"{report['valid_backups'][0]}"
            )
            
        else:
            info['status'] = 'unrecoverable'
            info['message'] = (
                f"Database corrupted and no valid backups found "
                f"({len(report['backups'])} corrupted backup(s) exist)"
            )
            info['recommended_action'] = (
                "Data may be lost. Options: 1) Restore from external backup, "
                "2) Attempt manual MessagePack repair, 3) Start fresh"
            )
        
        return info
    
    def list_available_backups(self, db_file: str) -> List[str]:
        """
        List all available backups (wrapper for BackupManager).
        
        Args:
            db_file: Path to main database file
            
        Returns:
            List of backup file paths
        """
        return self.backup_manager.list_backups(db_file)
