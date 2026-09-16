"""
Integration tests for corruption detection system.

Tests the complete end-to-end flow of checksums, backups, and recovery
through the Database class.
"""

import os
import tempfile
import pytest
from coredb.database import Database
from coredb.exceptions import CorruptionError


class TestCorruptionDetectionIntegration:
    """Integration tests for corruption detection system."""
    
    def setup_method(self):
        """Set up test fixtures."""
        self.temp_dir = tempfile.mkdtemp()
        self.db_file = os.path.join(self.temp_dir, "test.db")
    
    def teardown_method(self):
        """Clean up test files."""
        for filename in os.listdir(self.temp_dir):
            filepath = os.path.join(self.temp_dir, filename)
            if os.path.isfile(filepath):
                try:
                    os.remove(filepath)
                except OSError:
                    pass
        try:
            os.rmdir(self.temp_dir)
        except OSError:
            pass
    
    def _corrupt_database_file(self, db_file: str):
        """Helper to corrupt database file."""
        with open(db_file, 'rb') as f:
            content = bytearray(f.read())
        
        # Corrupt data after header and checksum (96 bytes)
        if len(content) > 100:
            content[100] ^= 0xFF
        
        with open(db_file, 'wb') as f:
            f.write(content)
    
    def test_database_creation_with_checksums(self):
        """Test database creation includes checksums."""
        db = Database(self.db_file)
        db.execute("CREATE TABLE users (id int, name str)")
        
        # Verify file has checksum header
        with open(self.db_file, 'rb') as f:
            content = f.read()
        
        assert content[:32] == b"COREDB_V1_MSGPACK_CHKSUM_SHA256_"
    
    def test_database_operations_create_backups(self):
        """Test database operations automatically create backups."""
        db = Database(self.db_file)
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        
        # Check backups exist
        backups = db.storage.backup_manager.list_backups(self.db_file)
        assert len(backups) > 0
    
    def test_database_load_validates_checksum(self):
        """Test database load validates checksum."""
        # Create and populate database WITH checksums enabled
        db = Database(self.db_file, enable_checksums=True, enable_backups=True, auto_recover=False)
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        
        # Close database to ensure save
        del db
        
        # Corrupt the file
        self._corrupt_database_file(self.db_file)
        
        # Try to load with auto-recover disabled - should raise CorruptionError
        with pytest.raises(CorruptionError, match="corruption"):
            Database(self.db_file, enable_checksums=True, auto_recover=False)
    
    def test_auto_recovery_on_corruption(self):
        """Test automatic recovery when corruption detected."""
        # Create database and insert initial data
        db = Database(self.db_file, enable_checksums=True, enable_backups=True)
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        # A subsequent commit makes the row-bearing state the newest backup.
        db.execute("CREATE TABLE recovery_marker (id int)")
        del db  # Trigger save with backup
        
        # Verify we have valid backups with data
        verify_db = Database(self.db_file, enable_checksums=True)
        result_before = verify_db.execute("SELECT * FROM users")
        assert result_before.row_count == 1, "Data should exist before corruption"
        backups_before = verify_db.storage.backup_manager.list_backups(self.db_file)
        assert len(backups_before) > 0, "Should have backups"
        del verify_db
        
        # Now corrupt the main file
        self._corrupt_database_file(self.db_file)
        
        # Load with auto-recovery - should restore from backup
        db2 = Database(self.db_file, enable_checksums=True, auto_recover=True)
        result = db2.execute("SELECT * FROM users")
        assert result.row_count == 1
        assert result.rows[0]['name'] == 'Alice'
    
    def test_auto_recovery_disabled(self):
        """Test corruption detection with auto-recovery disabled."""
        # Create and populate database
        db = Database(self.db_file, enable_checksums=True, enable_backups=True, auto_recover=False)
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        
        # Close to ensure save
        del db
        
        # Corrupt the file
        self._corrupt_database_file(self.db_file)
        
        # Load with auto-recovery disabled should raise error
        with pytest.raises(CorruptionError, match="corruption"):
            Database(self.db_file, enable_checksums=True, auto_recover=False)
    
    def test_checksums_disabled(self):
        """Test database works with checksums disabled."""
        db = Database(self.db_file, enable_checksums=False)
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        
        # Verify file does NOT have checksum header
        with open(self.db_file, 'rb') as f:
            content = f.read()
        
        assert not content.startswith(b"COREDB_V1_MSGPACK_CHKSUM_SHA256_")
    
    def test_backups_disabled(self):
        """Test database works with backups disabled."""
        db = Database(self.db_file, enable_backups=False)
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        
        # No backups should exist
        backups = db.storage.backup_manager.list_backups(self.db_file)
        assert len(backups) == 0
    
    def test_backup_retention_limit(self):
        """Test backup retention limit is enforced."""
        db = Database(self.db_file, backup_retention=2)
        db.execute("CREATE TABLE users (id int, name str)")
        
        # Perform multiple operations to create backups
        for i in range(5):
            db.execute(f"INSERT INTO users VALUES ({i}, 'User{i}')")
        
        # Should have at most 2 backups (retention limit)
        backups = db.storage.backup_manager.list_backups(self.db_file)
        assert len(backups) <= 2
    
    def test_old_format_upgrade_on_save(self):
        """Test old format files are upgraded with checksum on save."""
        # Create old format file (no checksum)
        db = Database(self.db_file, enable_checksums=False)
        db.execute("CREATE TABLE users (id int, name str)")
        
        # Verify no checksum
        with open(self.db_file, 'rb') as f:
            content = f.read()
        assert not content.startswith(b"COREDB_V1_MSGPACK_CHKSUM_SHA256_")
        
        # Create new database with checksums enabled
        db2 = Database(self.db_file, enable_checksums=True)
        db2.execute("INSERT INTO users VALUES (1, 'Alice')")
        
        # Now file should have checksum
        with open(self.db_file, 'rb') as f:
            content = f.read()
        assert content.startswith(b"COREDB_V1_MSGPACK_CHKSUM_SHA256_")
    
    def test_transaction_with_corruption_detection(self):
        """Test transactions work correctly with corruption detection."""
        db = Database(self.db_file)
        db.execute("CREATE TABLE users (id int, name str)")
        
        db.execute("BEGIN TRANSACTION")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        db.execute("INSERT INTO users VALUES (2, 'Bob')")
        db.execute("COMMIT")
        
        # Verify data and file integrity
        result = db.execute("SELECT * FROM users")
        assert result.row_count == 2
        
        # File should have checksum
        with open(self.db_file, 'rb') as f:
            content = f.read()
        assert content.startswith(b"COREDB_V1_MSGPACK_CHKSUM_SHA256_")
    
    def test_rollback_preserves_integrity(self):
        """Test rollback doesn't corrupt database."""
        db = Database(self.db_file)
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        
        db.execute("BEGIN TRANSACTION")
        db.execute("INSERT INTO users VALUES (2, 'Bob')")
        db.execute("ROLLBACK")
        
        # Verify only Alice exists
        result = db.execute("SELECT * FROM users")
        assert result.row_count == 1
        assert result.rows[0]['name'] == 'Alice'
        
        # Reload to verify file integrity
        db2 = Database(self.db_file)
        result2 = db2.execute("SELECT * FROM users")
        assert result2.row_count == 1
    
    def test_large_dataset_with_corruption_detection(self):
        """Test corruption detection with larger dataset."""
        db = Database(self.db_file)
        db.execute("CREATE TABLE numbers (id int, value int)")
        
        values = ", ".join(f"({i}, {i * 10})" for i in range(1000))
        db.execute(f"INSERT INTO numbers VALUES {values}")
        
        # Verify checksum still valid
        db2 = Database(self.db_file)
        assert db2.execute("SELECT * FROM numbers").row_count == 1000
        result = db2.execute("SELECT * FROM numbers WHERE id < 5")
        assert result.row_count == 5
    
    def test_multiple_tables_corruption_detection(self):
        """Test corruption detection works with multiple tables."""
        db = Database(self.db_file, enable_checksums=True, enable_backups=True)
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("CREATE TABLE posts (id int, title str)")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        db.execute("INSERT INTO posts VALUES (1, 'First Post')")
        # Preserve the state containing both rows as a recovery candidate.
        db.execute("CREATE TABLE recovery_marker (id int)")
        del db  # Trigger save with backup
        
        # Verify data exists before corruption
        verify_db = Database(self.db_file, enable_checksums=True)
        users_before = verify_db.execute("SELECT * FROM users")
        posts_before = verify_db.execute("SELECT * FROM posts")
        assert users_before.row_count == 1
        assert posts_before.row_count == 1
        del verify_db
        
        # Corrupt and recover
        self._corrupt_database_file(self.db_file)
        
        # Auto-recover and verify both tables
        db2 = Database(self.db_file, enable_checksums=True, auto_recover=True)
        users = db2.execute("SELECT * FROM users")
        posts = db2.execute("SELECT * FROM posts")
        
        assert users.row_count == 1
        assert posts.row_count == 1
    
    def test_corrupted_file_creates_corrupted_backup(self):
        """Test that corrupted file is saved before recovery."""
        db = Database(self.db_file)
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        
        # Corrupt the file
        self._corrupt_database_file(self.db_file)
        
        # Recovery should save corrupted file
        recovered_db = Database(self.db_file)
        recovered_db.close()
        
        # Check for .corrupted file
        corrupted_files = [
            f for f in os.listdir(self.temp_dir)
            if '.corrupted.' in f
        ]
        assert len(corrupted_files) > 0
    
    def test_concurrent_operations_with_locking(self):
        """Test corruption detection works with file locking."""
        db = Database(self.db_file, use_locking=True)
        db.execute("CREATE TABLE users (id int, name str)")
        db.execute("INSERT INTO users VALUES (1, 'Alice')")
        
        # File should be locked during operations and still have checksum
        with open(self.db_file, 'rb') as f:
            content = f.read()
        assert content.startswith(b"COREDB_V1_MSGPACK_CHKSUM_SHA256_")
    
    def test_configuration_options(self):
        """Test all corruption detection configuration options."""
        db = Database(
            self.db_file,
            enable_checksums=True,
            enable_backups=True,
            backup_retention=3,
            auto_recover=True
        )
        
        db.execute("CREATE TABLE test (id int)")
        
        # Verify settings are applied
        assert db.storage.enable_checksums is True
        assert db.storage.enable_backups is True
        assert db.storage.backup_retention == 3
        assert db.storage.auto_recover is True
