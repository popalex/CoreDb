"""
Tests for BackupManager - Automatic database backups with retention policy.
"""

import os
import tempfile
from datetime import datetime
from pathlib import Path

import pytest
import coredb.storage.backup_manager as backup_module
from coredb.storage.backup_manager import BackupManager
from coredb.storage.file_lock import FileLock, FileLockTimeoutError
from coredb.exceptions import BackupError


class TestBackupManager:
    """Test BackupManager functionality."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.manager = BackupManager(retention=3)
        self.temp_dir = tempfile.mkdtemp()
    
    def teardown_method(self):
        """Clean up test files."""
        for filename in os.listdir(self.temp_dir):
            filepath = os.path.join(self.temp_dir, filename)
            if os.path.isfile(filepath):
                os.remove(filepath)
        os.rmdir(self.temp_dir)
    
    def _create_test_file(self, content: bytes = b"Test data") -> str:
        """Helper to create a test database file."""
        filepath = os.path.join(self.temp_dir, "test.db")
        with open(filepath, 'wb') as f:
            f.write(content)
        return filepath
    
    def test_create_backup_success(self):
        """Test successful backup creation."""
        db_file = self._create_test_file(b"Original data")
        
        backup_file = self.manager.create_backup(db_file)
        
        assert os.path.exists(backup_file)
        assert backup_file.startswith(str(Path(db_file).resolve()) + ".backup.")
        
        with open(backup_file, 'rb') as f:
            backup_content = f.read()
        assert backup_content == b"Original data"
    
    def test_create_backup_nonexistent_file(self):
        """Test backup creation fails for nonexistent file."""
        nonexistent = os.path.join(self.temp_dir, "nonexistent.db")
        
        with pytest.raises(BackupError, match="Source file does not exist"):
            self.manager.create_backup(nonexistent)
    
    def test_create_backup_timestamped(self):
        """Test backup filenames include unique timestamps."""
        db_file = self._create_test_file()
        
        backup1 = self.manager.create_backup(db_file)
        backup2 = self.manager.create_backup(db_file)
        
        assert os.path.exists(backup1)
        assert os.path.exists(backup2)
        assert backup1 != backup2

    def test_repeated_clock_tick_still_creates_unique_backups(self, monkeypatch):
        """Coarse platform clocks must not overwrite rapid backups."""
        fixed_time = datetime(2026, 7, 16, 12, 0, 0)

        class FrozenDateTime:
            @classmethod
            def now(cls):
                return fixed_time

        monkeypatch.setattr(backup_module, "datetime", FrozenDateTime)
        db_file = self._create_test_file()

        backups = [self.manager.create_backup(db_file) for _ in range(3)]

        assert len(set(backups)) == 3
        assert [Path(path).name.rsplit("_", 1)[-1] for path in backups] == [
            "000000",
            "000001",
            "000002",
        ]
        assert self.manager.list_backups(db_file) == list(reversed(backups))
    
    def test_create_backup_preserves_content(self):
        """Test backup preserves exact file content."""
        content = b"Binary data: \x00\x01\x02\xFF\xFE"
        db_file = self._create_test_file(content)
        
        backup_file = self.manager.create_backup(db_file)
        
        with open(backup_file, 'rb') as f:
            backup_content = f.read()
        assert backup_content == content
    
    def test_list_backups_empty(self):
        """Test listing backups when none exist."""
        db_file = self._create_test_file()
        backups = self.manager.list_backups(db_file)
        assert backups == []
    
    def test_list_backups_single(self):
        """Test listing single backup."""
        db_file = self._create_test_file()
        backup1 = self.manager.create_backup(db_file)
        
        backups = self.manager.list_backups(db_file)
        assert len(backups) == 1
        assert backup1 in backups
    
    def test_list_backups_multiple(self):
        """Test listing multiple backups."""
        db_file = self._create_test_file()

        created_backups = []
        for i in range(3):
            backup = self.manager.create_backup(db_file)
            created_backups.append(backup)

        backups = self.manager.list_backups(db_file)
        assert len(backups) == 3
        for backup in created_backups:
            assert backup in backups
    
    def test_list_backups_sorted_newest_first(self):
        """Test backups are sorted with newest first."""
        db_file = self._create_test_file()
        
        backup1 = self.manager.create_backup(db_file)
        backup2 = self.manager.create_backup(db_file)
        backup3 = self.manager.create_backup(db_file)

        backups = self.manager.list_backups(db_file)
        assert backups[0] == backup3
        assert backups[1] == backup2
        assert backups[2] == backup1
    
    def test_list_backups_ignores_other_files(self):
        """Test listing ignores non-backup files."""
        db_file = self._create_test_file()
        backup1 = self.manager.create_backup(db_file)
        
        other_file = os.path.join(self.temp_dir, "other.db")
        with open(other_file, 'wb') as f:
            f.write(b"Other data")
        
        backups = self.manager.list_backups(db_file)
        assert len(backups) == 1
        assert backup1 in backups
        assert other_file not in backups

    def test_relative_database_path_discovers_backups(self, monkeypatch):
        """Relative paths should be matched against names in their directory."""
        self._create_test_file()
        monkeypatch.chdir(self.temp_dir)

        backup = self.manager.create_backup("test.db")

        assert os.path.isabs(backup)
        assert self.manager.list_backups("test.db") == [backup]

    def test_list_backups_ignores_similar_database_prefix(self):
        db_file = self._create_test_file()
        expected = self.manager.create_backup(db_file)
        similar = f"{db_file}2.backup.99999999_999999_999999"
        with open(similar, 'wb') as file:
            file.write(b"not a backup for test.db")

        assert self.manager.list_backups(db_file) == [expected]
    
    def test_cleanup_old_backups_no_cleanup_needed(self):
        """Test cleanup when backups are within retention limit."""
        db_file = self._create_test_file()
        
        self.manager.create_backup(db_file)
        self.manager.create_backup(db_file)

        deleted_count = self.manager.cleanup_old_backups(db_file)
        assert deleted_count == 0
        assert len(self.manager.list_backups(db_file)) == 2
    
    def test_cleanup_old_backups_deletes_excess(self):
        """Test cleanup deletes backups beyond retention limit."""
        db_file = self._create_test_file()
        
        for i in range(5):
            self.manager.create_backup(db_file)

        deleted_count = self.manager.cleanup_old_backups(db_file)
        assert deleted_count == 2
        assert len(self.manager.list_backups(db_file)) == 3
    
    def test_cleanup_old_backups_keeps_newest(self):
        """Test cleanup keeps the newest backups."""
        db_file = self._create_test_file()
        
        backups = []
        for i in range(5):
            backup = self.manager.create_backup(db_file)
            backups.append(backup)

        self.manager.cleanup_old_backups(db_file, keep=3)
        remaining = self.manager.list_backups(db_file)

        assert backups[4] in remaining  # Newest
        assert backups[3] in remaining
        assert backups[2] in remaining
        assert backups[1] not in remaining
        assert backups[0] not in remaining
    
    def test_cleanup_old_backups_custom_retention(self):
        """Test cleanup with custom retention count."""
        db_file = self._create_test_file()
        
        for i in range(5):
            self.manager.create_backup(db_file)

        deleted_count = self.manager.cleanup_old_backups(db_file, keep=2)
        assert deleted_count == 3
        assert len(self.manager.list_backups(db_file)) == 2

    def test_zero_retention_keeps_all_backups(self):
        db_file = self._create_test_file()
        manager = BackupManager(retention=0)
        created = [manager.create_backup(db_file) for _ in range(4)]

        assert manager.cleanup_old_backups(db_file) == 0
        assert manager.list_backups(db_file) == list(reversed(created))

    @pytest.mark.parametrize("retention", [-1, 1.5, True])
    def test_invalid_retention_is_rejected(self, retention):
        with pytest.raises(ValueError, match="non-negative integer"):
            BackupManager(retention=retention)

    def test_invalid_cleanup_override_is_rejected(self):
        db_file = self._create_test_file()

        with pytest.raises(ValueError, match="non-negative integer"):
            self.manager.cleanup_old_backups(db_file, keep=-1)
    
    def test_restore_from_backup_success(self):
        """Test successful restore from backup."""
        db_file = self._create_test_file(b"Original data")
        backup_file = self.manager.create_backup(db_file)
        
        with open(db_file, 'wb') as f:
            f.write(b"Modified data")
        
        success = self.manager.restore_from_backup(backup_file, db_file)
        assert success is True
        
        with open(db_file, 'rb') as f:
            restored_content = f.read()
        assert restored_content == b"Original data"
    
    def test_restore_from_backup_nonexistent_backup(self):
        """Test restore fails with nonexistent backup."""
        db_file = self._create_test_file()
        nonexistent = os.path.join(self.temp_dir, "nonexistent.backup")
        
        with pytest.raises(BackupError, match="Backup file does not exist"):
            self.manager.restore_from_backup(nonexistent, db_file)
    
    def test_restore_from_backup_preserves_corrupted(self):
        """Test restore saves corrupted file before restoring."""
        db_file = self._create_test_file(b"Original data")
        backup_file = self.manager.create_backup(db_file)
        
        with open(db_file, 'wb') as f:
            f.write(b"Corrupted data")
        
        self.manager.restore_from_backup(backup_file, db_file)
        
        corrupted_files = [
            f for f in os.listdir(self.temp_dir)
            if f.startswith("test.db.corrupted.")
        ]
        assert len(corrupted_files) == 1
        
        corrupted_path = os.path.join(self.temp_dir, corrupted_files[0])
        with open(corrupted_path, 'rb') as f:
            corrupted_content = f.read()
        assert corrupted_content == b"Corrupted data"
    
    def test_restore_from_backup_new_file(self):
        """Test restore when target file doesn't exist."""
        db_file = os.path.join(self.temp_dir, "test.db")
        temp_original = os.path.join(self.temp_dir, "temp.db")
        
        with open(temp_original, 'wb') as f:
            f.write(b"Backup data")
        backup_file = self.manager.create_backup(temp_original)
        
        os.remove(temp_original)
        
        success = self.manager.restore_from_backup(backup_file, db_file)
        assert success is True
        assert os.path.exists(db_file)
        
        with open(db_file, 'rb') as f:
            content = f.read()
        assert content == b"Backup data"

    def test_restore_failure_leaves_target_unchanged_and_cleans_temp(
        self, monkeypatch
    ):
        db_file = self._create_test_file(b"Original data")
        backup_file = self.manager.create_backup(db_file)
        with open(db_file, 'wb') as file:
            file.write(b"Current damaged data")

        def fail_replace(_source, _target):
            raise OSError("replace failed")

        monkeypatch.setattr("coredb.storage.backup_manager.os.replace", fail_replace)

        with pytest.raises(BackupError, match="replace failed"):
            self.manager.restore_from_backup(backup_file, db_file)

        with open(db_file, 'rb') as file:
            assert file.read() == b"Current damaged data"
        assert not any(
            filename.endswith(".recovery.tmp")
            for filename in os.listdir(self.temp_dir)
        )

    def test_restore_requires_exclusive_database_lock(self):
        db_file = self._create_test_file(b"Original data")
        backup_file = self.manager.create_backup(db_file)

        with FileLock(db_file, mode='exclusive', timeout=1):
            with pytest.raises(FileLockTimeoutError):
                self.manager.restore_from_backup(
                    backup_file,
                    db_file,
                    lock_timeout=0.01,
                )

    def test_restore_validation_failure_keeps_target_unchanged(self):
        db_file = self._create_test_file(b"Backup candidate")
        backup_file = self.manager.create_backup(db_file)
        with open(db_file, 'wb') as file:
            file.write(b"Current damaged data")

        def reject_candidate(_candidate_path):
            raise ValueError("candidate is invalid")

        with pytest.raises(BackupError, match="candidate is invalid"):
            self.manager.restore_from_backup(
                backup_file,
                db_file,
                validate_file=reject_candidate,
            )

        with open(db_file, 'rb') as file:
            assert file.read() == b"Current damaged data"
    
    def test_get_backup_size_no_backups(self):
        """Test backup size calculation with no backups."""
        db_file = self._create_test_file()
        total_size = self.manager.get_backup_size(db_file)
        assert total_size == 0
    
    def test_get_backup_size_single_backup(self):
        """Test backup size calculation for single backup."""
        content = b"Test data with some length"
        db_file = self._create_test_file(content)
        self.manager.create_backup(db_file)
        
        total_size = self.manager.get_backup_size(db_file)
        assert total_size == len(content)
    
    def test_get_backup_size_multiple_backups(self):
        """Test backup size calculation for multiple backups."""
        content = b"Test data"
        db_file = self._create_test_file(content)
        
        for i in range(3):
            self.manager.create_backup(db_file)

        total_size = self.manager.get_backup_size(db_file)
        assert total_size == len(content) * 3
    
    def test_retention_property(self):
        """Test retention property."""
        assert self.manager.retention == 3
        
        manager2 = BackupManager(retention=10)
        assert manager2.retention == 10
    
    def test_backup_naming_format(self):
        """Test backup naming format includes microseconds."""
        db_file = self._create_test_file()
        backup = self.manager.create_backup(db_file)
        
        assert ".backup." in backup
        # Format: filename.backup.YYYYMMDD_HHMMSS_ffffff
        backup_name = os.path.basename(backup)
        parts = backup_name.split(".backup.")
        assert len(parts) == 2
        assert parts[0] == "test.db"
        # Timestamp: YYYYMMDD_HHMMSS_ffffff = 22 characters
        assert len(parts[1]) == 22
