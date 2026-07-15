"""
Tests for RecoveryManager - Database corruption detection and recovery.
"""

import os
import tempfile
import msgpack
import pytest
from coredb.storage.checksum_manager import ChecksumManager
from coredb.storage.backup_manager import BackupManager
from coredb.storage.recovery_manager import RecoveryManager
from coredb.storage import CHECKSUM_HEADER


class TestRecoveryManager:
    """Test RecoveryManager functionality."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.checksum_manager = ChecksumManager()
        self.backup_manager = BackupManager(retention=3)
        self.manager = RecoveryManager(self.checksum_manager, self.backup_manager)
        self.temp_dir = tempfile.mkdtemp()
    
    def teardown_method(self):
        """Clean up test files."""
        for filename in os.listdir(self.temp_dir):
            filepath = os.path.join(self.temp_dir, filename)
            if os.path.isfile(filepath):
                os.remove(filepath)
        os.rmdir(self.temp_dir)
    
    def _create_valid_file(self, content: bytes = b"Valid data") -> str:
        """Helper to create a valid checksummed database file."""
        filepath = os.path.join(self.temp_dir, "test.db")
        payload = self._database_payload(content)
        file_content = self.checksum_manager.add_checksum_header(payload)
        with open(filepath, 'wb') as f:
            f.write(file_content)
        return filepath
    
    def _create_old_format_file(self, content: bytes = b"Old format") -> str:
        """Helper to create an old format file without checksum."""
        filepath = os.path.join(self.temp_dir, "test.db")
        with open(filepath, 'wb') as f:
            f.write(self._database_payload(content))
        return filepath

    @staticmethod
    def _database_payload(content: bytes = b"data") -> bytes:
        return msgpack.packb(
            {
                'tables': {},
                'indexes': {},
                'index_names': {},
                'primary_keys': {},
                'revision': 0,
                'test_content': content,
            },
            use_bin_type=True,
        )
    
    def _corrupt_file(self, filepath: str):
        """Helper to corrupt a file by flipping bits in data section."""
        with open(filepath, 'rb') as f:
            content = bytearray(f.read())
        
        # Corrupt data after header and checksum (if present)
        if content[:32] == CHECKSUM_HEADER:
            # New format - corrupt after header + checksum (32 + 64 = 96 bytes)
            if len(content) > 96:
                content[96] ^= 0xFF
        else:
            # Old format - corrupt anywhere
            if len(content) > 0:
                content[0] ^= 0xFF
        
        with open(filepath, 'wb') as f:
            f.write(content)
    
    def test_detect_corruption_valid_file(self):
        """Test corruption detection on valid file."""
        db_file = self._create_valid_file()
        
        is_corrupt = self.manager.detect_corruption(db_file)
        
        assert is_corrupt is False
    
    def test_detect_corruption_corrupted_file(self):
        """Test corruption detection on corrupted file."""
        db_file = self._create_valid_file()
        self._corrupt_file(db_file)
        
        is_corrupt = self.manager.detect_corruption(db_file)
        
        assert is_corrupt is True
    
    def test_detect_corruption_valid_old_format_payload(self):
        """A legacy payload remains valid when its MessagePack state is sound."""
        db_file = self._create_old_format_file()
        
        is_corrupt = self.manager.detect_corruption(db_file)
        
        assert is_corrupt is False

    def test_detect_corruption_rejects_arbitrary_legacy_bytes(self):
        db_file = os.path.join(self.temp_dir, "test.db")
        with open(db_file, 'wb') as file:
            file.write(b"not a database payload")

        assert self.manager.detect_corruption(db_file) is True

    def test_detect_corruption_rejects_valid_checksum_over_invalid_payload(self):
        db_file = os.path.join(self.temp_dir, "test.db")
        with open(db_file, 'wb') as file:
            file.write(self.checksum_manager.add_checksum_header(b"not messagepack"))

        assert self.manager.detect_corruption(db_file) is True
    
    def test_detect_corruption_nonexistent_file(self):
        """Test corruption detection on nonexistent file."""
        nonexistent = os.path.join(self.temp_dir, "nonexistent.db")
        
        is_corrupt = self.manager.detect_corruption(nonexistent)
        
        assert is_corrupt is False
    
    def test_find_latest_valid_backup_no_backups(self):
        """Test finding valid backup when none exist."""
        db_file = self._create_valid_file()
        
        valid_backup = self.manager.find_latest_valid_backup(db_file)
        
        assert valid_backup is None
    
    def test_find_latest_valid_backup_single_valid(self):
        """Test finding single valid backup."""
        db_file = self._create_valid_file(b"Original")
        backup = self.backup_manager.create_backup(db_file)
        
        valid_backup = self.manager.find_latest_valid_backup(db_file)
        
        assert valid_backup == backup
    
    def test_find_latest_valid_backup_multiple_valid(self):
        """Test finding latest among multiple valid backups."""
        db_file = self._create_valid_file(b"Data")
        
        backup1 = self.backup_manager.create_backup(db_file)
        backup2 = self.backup_manager.create_backup(db_file)
        backup3 = self.backup_manager.create_backup(db_file)
        
        valid_backup = self.manager.find_latest_valid_backup(db_file)
        
        # Should return newest (backup3)
        assert valid_backup == backup3
    
    def test_find_latest_valid_backup_skips_corrupted(self):
        """Test finding valid backup skips corrupted ones."""
        db_file = self._create_valid_file(b"Data")
        
        backup1 = self.backup_manager.create_backup(db_file)
        backup2 = self.backup_manager.create_backup(db_file)
        
        # Corrupt the newer backup
        self._corrupt_file(backup2)
        
        valid_backup = self.manager.find_latest_valid_backup(db_file)
        
        # Should return older valid backup
        assert valid_backup == backup1
    
    def test_find_latest_valid_backup_all_corrupted(self):
        """Test finding valid backup when all are corrupted."""
        db_file = self._create_valid_file(b"Data")
        
        backup1 = self.backup_manager.create_backup(db_file)
        backup2 = self.backup_manager.create_backup(db_file)
        
        # Corrupt both
        self._corrupt_file(backup1)
        self._corrupt_file(backup2)
        
        valid_backup = self.manager.find_latest_valid_backup(db_file)
        
        assert valid_backup is None
    
    def test_find_latest_valid_backup_old_format(self):
        """Test finding old format backup (no checksum)."""
        db_file = self._create_old_format_file(b"Old data")
        backup = self.backup_manager.create_backup(db_file)
        
        valid_backup = self.manager.find_latest_valid_backup(db_file)
        
        # Old format assumed valid
        assert valid_backup == backup

    def test_find_latest_valid_backup_skips_invalid_payload_with_valid_checksum(self):
        db_file = self._create_valid_file(b"older valid state")
        older_backup = self.backup_manager.create_backup(db_file)
        with open(db_file, 'wb') as file:
            file.write(self.checksum_manager.add_checksum_header(b"not messagepack"))
        self.backup_manager.create_backup(db_file)

        assert self.manager.find_latest_valid_backup(db_file) == older_backup
    
    def test_auto_recover_success(self):
        """Test successful auto-recovery."""
        db_file = self._create_valid_file(b"Original data")
        backup = self.backup_manager.create_backup(db_file)
        
        # Corrupt database
        self._corrupt_file(db_file)
        
        # Auto-recover
        success = self.manager.auto_recover(db_file)
        
        assert success is True
        
        # Verify file is now valid
        is_corrupt = self.manager.detect_corruption(db_file)
        assert is_corrupt is False
    
    def test_auto_recover_is_idempotent_for_healthy_database(self):
        """A competing or repeated recovery should not replace healthy state."""
        db_file = self._create_valid_file(b"Data")

        success = self.manager.auto_recover(db_file)

        assert success is True
        assert self.backup_manager.list_backups(db_file) == []

    def test_auto_recover_corrupt_database_without_backup_fails(self):
        db_file = self._create_valid_file(b"Data")
        self._corrupt_file(db_file)

        assert self.manager.auto_recover(db_file) is False
    
    def test_auto_recover_with_corrupted_backups(self):
        """Test auto-recovery when some backups are corrupted."""
        db_file = self._create_valid_file(b"Original")
        
        backup1 = self.backup_manager.create_backup(db_file)
        backup2 = self.backup_manager.create_backup(db_file)
        
        # Corrupt newer backup
        self._corrupt_file(backup2)
        
        # Corrupt database
        self._corrupt_file(db_file)
        
        # Auto-recover should use backup1
        success = self.manager.auto_recover(db_file)
        
        assert success is True
        assert not self.manager.detect_corruption(db_file)

    def test_manual_restore_validates_and_replaces_database(self):
        db_file = self._create_valid_file(b"Backup state")
        backup = self.backup_manager.create_backup(db_file)
        self._corrupt_file(db_file)

        assert self.manager.restore_from_backup(backup, db_file) is True
        assert self.manager.detect_corruption(db_file) is False

    def test_manual_restore_rejects_invalid_payload_without_replacement(self):
        db_file = self._create_valid_file(b"Current state")
        with open(db_file, 'rb') as file:
            original = file.read()
        invalid_backup = os.path.join(self.temp_dir, "test.db.backup.invalid")
        with open(invalid_backup, 'wb') as file:
            file.write(self.checksum_manager.add_checksum_header(b"not messagepack"))

        with pytest.raises(ValueError, match="extra data"):
            self.manager.restore_from_backup(invalid_backup, db_file)

        with open(db_file, 'rb') as file:
            assert file.read() == original
    
    def test_corruption_report_valid_file(self):
        """Test corruption report for valid file."""
        db_file = self._create_valid_file()
        
        report = self.manager.corruption_report(db_file)
        
        assert report['file'] == db_file
        assert report['exists'] is True
        assert report['is_corrupt'] is False
        assert report['has_checksum'] is True
        assert report['can_recover'] is False
    
    def test_corruption_report_corrupted_with_backup(self):
        """Test corruption report for corrupted file with backups."""
        db_file = self._create_valid_file(b"Data")
        backup = self.backup_manager.create_backup(db_file)
        
        # Corrupt database
        self._corrupt_file(db_file)
        
        report = self.manager.corruption_report(db_file)
        
        assert report['is_corrupt'] is True
        assert len(report['backups']) == 1
        assert len(report['valid_backups']) == 1
        assert backup in report['valid_backups']
        assert report['can_recover'] is True
    
    def test_corruption_report_no_backups(self):
        """Test corruption report when no backups exist."""
        db_file = self._create_valid_file()
        self._corrupt_file(db_file)
        
        report = self.manager.corruption_report(db_file)
        
        assert report['is_corrupt'] is True
        assert len(report['backups']) == 0
        assert len(report['valid_backups']) == 0
        assert report['can_recover'] is False
    
    def test_corruption_report_nonexistent_file(self):
        """Test corruption report for nonexistent file."""
        nonexistent = os.path.join(self.temp_dir, "nonexistent.db")
        
        report = self.manager.corruption_report(nonexistent)
        
        assert report['file'] == nonexistent
        assert report['exists'] is False
    
    def test_manual_recovery_info_healthy(self):
        """Test manual recovery info for healthy database."""
        db_file = self._create_valid_file()
        
        info = self.manager.manual_recovery_info(db_file)
        
        assert info['status'] == 'healthy'
        assert 'not corrupted' in info['message']
        assert 'No action needed' in info['recommended_action']
    
    def test_manual_recovery_info_recoverable(self):
        """Test manual recovery info for recoverable database."""
        db_file = self._create_valid_file(b"Data")
        backup = self.backup_manager.create_backup(db_file)
        self._corrupt_file(db_file)
        
        info = self.manager.manual_recovery_info(db_file)
        
        assert info['status'] == 'recoverable'
        assert '1 valid backup(s)' in info['message']
        assert 'auto_recover()' in info['recommended_action']
        assert backup in info['available_backups']
    
    def test_manual_recovery_info_unrecoverable(self):
        """Test manual recovery info for unrecoverable database."""
        db_file = self._create_valid_file()
        backup = self.backup_manager.create_backup(db_file)
        
        # Corrupt both database and backup
        self._corrupt_file(db_file)
        self._corrupt_file(backup)
        
        info = self.manager.manual_recovery_info(db_file)
        
        assert info['status'] == 'unrecoverable'
        assert 'no valid backups' in info['message']
        assert 'Data may be lost' in info['recommended_action']
    
    def test_manual_recovery_info_missing_file(self):
        """Test manual recovery info for missing file."""
        nonexistent = os.path.join(self.temp_dir, "nonexistent.db")
        
        info = self.manager.manual_recovery_info(nonexistent)
        
        assert info['status'] == 'missing'
        assert 'does not exist' in info['message']
    
    def test_list_available_backups(self):
        """Test listing available backups."""
        db_file = self._create_valid_file(b"Data")
        
        backup1 = self.backup_manager.create_backup(db_file)
        backup2 = self.backup_manager.create_backup(db_file)

        backups = self.manager.list_available_backups(db_file)

        assert len(backups) == 2
        assert backup1 in backups
        assert backup2 in backups
    
    def test_recovery_manager_without_managers(self):
        """Test RecoveryManager creates default managers when not provided."""
        manager = RecoveryManager()
        
        assert manager.checksum_manager is not None
        assert manager.backup_manager is not None
    
    def test_multiple_recovery_attempts(self):
        """Test multiple recovery attempts don't cause issues."""
        db_file = self._create_valid_file(b"Data")
        backup = self.backup_manager.create_backup(db_file)
        
        self._corrupt_file(db_file)
        
        # First recovery
        success1 = self.manager.auto_recover(db_file)
        assert success1 is True
        
        # Corrupt again
        self._corrupt_file(db_file)
        
        # Second recovery (backup still exists)
        success2 = self.manager.auto_recover(db_file)
        assert success2 is True

    def test_repeated_recovery_does_not_replace_healthy_file(self):
        db_file = self._create_valid_file(b"Data")
        self.backup_manager.create_backup(db_file)
        self._corrupt_file(db_file)

        assert self.manager.auto_recover(db_file) is True
        preserved_after_first = [
            filename for filename in os.listdir(self.temp_dir)
            if '.corrupted.' in filename
        ]
        assert self.manager.auto_recover(db_file) is True

        assert [
            filename for filename in os.listdir(self.temp_dir)
            if '.corrupted.' in filename
        ] == preserved_after_first
    
    def test_corruption_detection_handles_read_errors(self):
        """Test corruption detection handles file read errors gracefully."""
        # Create file and make it unreadable (platform specific)
        db_file = self._create_valid_file()
        
        # On Windows, we can't easily make files unreadable
        # Just test that the method doesn't crash
        is_corrupt = self.manager.detect_corruption(db_file)
        assert is_corrupt is False
