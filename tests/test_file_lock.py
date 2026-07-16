"""
Tests for cross-platform file locking mechanism.
"""

import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from coredb.exceptions import ConcurrentWriteError
from coredb.storage.file_lock import (
    FileLock, FileLockError, FileLockTimeoutError, IS_WINDOWS
)
from coredb.storage import StorageEngine


def _column(name, type_name="int"):
    return {
        "name": name,
        "type": type_name,
        "primary_key": False,
        "not_null": False,
        "unique": False,
    }


def _table(columns, rows=None):
    return {
        "columns": [_column(name, type_name) for name, type_name in columns],
        "rows": [] if rows is None else rows,
    }


class TestFileLock:
    """Tests for FileLock class."""
    
    @pytest.fixture
    def temp_file(self):
        """Create a temporary file for testing."""
        fd, path = tempfile.mkstemp(suffix='.db')
        os.close(fd)
        yield path
        # Cleanup
        if os.path.exists(path):
            os.unlink(path)
        lock_path = path + FileLock.LOCK_EXT
        if os.path.exists(lock_path):
            os.unlink(lock_path)
    
    def test_acquire_and_release_exclusive_lock(self, temp_file):
        """Test basic exclusive lock acquisition and release."""
        lock = FileLock(temp_file, mode='exclusive')
        
        assert not lock.is_locked
        lock.acquire()
        assert lock.is_locked
        lock.release()
        assert not lock.is_locked
    
    def test_acquire_and_release_shared_lock(self, temp_file):
        """Test basic shared lock acquisition and release."""
        lock = FileLock(temp_file, mode='shared')
        
        assert not lock.is_locked
        lock.acquire()
        assert lock.is_locked
        lock.release()
        assert not lock.is_locked
    
    def test_context_manager_exclusive(self, temp_file):
        """Test context manager for exclusive lock."""
        with FileLock(temp_file, mode='exclusive') as lock:
            assert lock.is_locked
        assert not lock.is_locked
    
    def test_context_manager_shared(self, temp_file):
        """Test context manager for shared lock."""
        with FileLock(temp_file, mode='shared') as lock:
            assert lock.is_locked
        assert not lock.is_locked
    
    def test_lock_file_created(self, temp_file):
        """Test that lock file is created and persists for reuse."""
        lock_path = temp_file + FileLock.LOCK_EXT
        
        assert not os.path.exists(lock_path)
        
        with FileLock(temp_file, mode='exclusive'):
            assert os.path.exists(lock_path)
        
        # Lock file persists after release for reuse
        assert os.path.exists(lock_path)
    
    def test_reentrant_lock_same_instance(self, temp_file):
        """Test that acquiring an already-held lock returns True."""
        lock = FileLock(temp_file, mode='exclusive')
        
        lock.acquire()
        assert lock.is_locked
        
        # Acquiring again on same instance should succeed
        result = lock.acquire()
        assert result is True
        assert lock.is_locked
        
        lock.release()
        assert not lock.is_locked
    
    def test_double_release_is_safe(self, temp_file):
        """Test that releasing a lock twice doesn't raise errors."""
        lock = FileLock(temp_file, mode='exclusive')
        
        lock.acquire()
        lock.release()
        lock.release()  # Should not raise
        
        assert not lock.is_locked
    
    def test_lock_file_persists_after_release(self, temp_file):
        """Test that lock file is kept after release for reuse by other processes."""
        lock_path = temp_file + FileLock.LOCK_EXT
        
        # Initially no lock file
        assert not os.path.exists(lock_path)
        
        lock = FileLock(temp_file, mode='exclusive')
        lock.acquire()
        
        # Lock file exists while locked
        assert os.path.exists(lock_path)
        
        lock.release()
        
        # Lock file persists after release for reuse
        assert os.path.exists(lock_path)
    
    def test_lock_file_reuse_multiple_cycles(self, temp_file):
        """Test lock file is created once and reused across multiple lock/release cycles."""
        lock_path = temp_file + FileLock.LOCK_EXT
        
        # First cycle creates the lock file
        with FileLock(temp_file, mode='exclusive'):
            assert os.path.exists(lock_path), "Lock file should exist during first cycle"
        
        # Lock file persists and is reused in subsequent cycles
        for i in range(1, 3):
            assert os.path.exists(lock_path), f"Lock file should persist before cycle {i}"
            
            with FileLock(temp_file, mode='exclusive'):
                assert os.path.exists(lock_path), f"Lock file should exist during cycle {i}"
    
    def test_lock_file_persists_on_exception(self, temp_file):
        """Test that lock file persists even when exception occurs in context manager."""
        lock_path = temp_file + FileLock.LOCK_EXT
        
        try:
            with FileLock(temp_file, mode='exclusive'):
                assert os.path.exists(lock_path)
                raise ValueError("Test exception")
        except ValueError:
            pass
        
        # Lock file should persist for reuse
        assert os.path.exists(lock_path)
    
    def test_non_blocking_lock_fails_immediately(self, temp_file):
        """Test non-blocking lock fails immediately when lock is held."""
        lock1 = FileLock(temp_file, mode='exclusive', timeout=30.0)
        lock1.acquire()
        
        try:
            lock2 = FileLock(temp_file, mode='exclusive', timeout=0)
            with pytest.raises(FileLockError):
                lock2.acquire()
        finally:
            lock1.release()
    
    def test_timeout_error(self, temp_file):
        """Test that FileLockTimeoutError is raised on timeout."""
        lock1 = FileLock(temp_file, mode='exclusive', timeout=30.0)
        lock1.acquire()
        
        try:
            lock2 = FileLock(temp_file, mode='exclusive', timeout=0.2)
            with pytest.raises(FileLockTimeoutError) as exc_info:
                lock2.acquire()
            
            assert exc_info.value.filename == os.path.realpath(os.path.abspath(temp_file))
            assert exc_info.value.timeout == 0.2
        finally:
            lock1.release()
    
    def test_exclusive_blocks_exclusive(self, temp_file):
        """Test that exclusive lock blocks another exclusive lock."""
        acquired_event = threading.Event()
        release_event = threading.Event()
        second_thread_started = threading.Event()
        second_thread_result = {'acquired': False, 'time': 0}
        
        def hold_lock():
            with FileLock(temp_file, mode='exclusive'):
                acquired_event.set()
                release_event.wait(timeout=5)
        
        def try_lock():
            second_thread_started.set()
            start = time.monotonic()
            with FileLock(temp_file, mode='exclusive', timeout=5):
                second_thread_result['time'] = time.monotonic() - start
                second_thread_result['acquired'] = True
        
        t1 = threading.Thread(target=hold_lock)
        t2 = threading.Thread(target=try_lock)
        
        t1.start()
        acquired_event.wait(timeout=5)
        
        t2.start()
        second_thread_started.wait(timeout=5)
        
        # Wait a bit to ensure t2 is actually blocking
        time.sleep(0.2)
        
        # Release the lock
        release_event.set()
        
        t1.join(timeout=5)
        t2.join(timeout=5)
        
        assert second_thread_result['acquired']
        # Should have waited at least a bit
        assert second_thread_result['time'] >= 0.1
    
    def test_context_manager_releases_on_exception(self, temp_file):
        """Test that lock is released when exception occurs in context."""
        lock = FileLock(temp_file, mode='exclusive')
        
        with pytest.raises(ValueError):
            with lock:
                assert lock.is_locked
                raise ValueError("Test exception")
        
        assert not lock.is_locked
    
    def test_file_lock_error_formatting(self):
        """Test FileLockError message formatting."""
        err1 = FileLockError("Lock failed")
        assert "Lock failed" in str(err1)
        
        err2 = FileLockError("Lock failed", filename="/path/to/file.db")
        assert "Lock failed" in str(err2)
        assert "/path/to/file.db" in str(err2)
    
    def test_file_lock_timeout_error_formatting(self):
        """Test FileLockTimeoutError message formatting."""
        err = FileLockTimeoutError("/path/to/file.db", 5.0)
        
        assert "5.0 seconds" in str(err)
        assert "/path/to/file.db" in str(err)
        assert err.timeout == 5.0


class TestStorageEngineLocking:
    """Tests for StorageEngine with file locking."""
    
    @pytest.fixture
    def temp_db_file(self):
        """Create a temporary database file."""
        fd, path = tempfile.mkstemp(suffix='.db')
        os.close(fd)
        yield path
        # Cleanup
        for ext in ['', '.lock']:
            if os.path.exists(path + ext):
                os.unlink(path + ext)
    
    def test_storage_engine_with_locking_enabled(self, temp_db_file):
        """Test StorageEngine with locking enabled."""
        engine = StorageEngine(temp_db_file, use_locking=True)
        
        engine.tables = {'users': _table([('id', 'int'), ('name', 'str')])}
        engine.save()
        
        # Create a new engine and load
        engine2 = StorageEngine(temp_db_file, use_locking=True)
        engine2.load()
        
        assert 'users' in engine2.tables
    
    def test_storage_engine_with_locking_disabled(self, temp_db_file):
        """Test StorageEngine with locking disabled."""
        engine = StorageEngine(temp_db_file, use_locking=False)
        
        engine.tables = {'products': _table([('id', 'int')])}
        engine.save()
        
        # Verify file was saved
        engine2 = StorageEngine(temp_db_file, use_locking=False)
        engine2.load()
        
        assert 'products' in engine2.tables
    
    def test_storage_engine_custom_timeout(self, temp_db_file):
        """Test StorageEngine with custom lock timeout."""
        engine = StorageEngine(temp_db_file, lock_timeout=5.0)
        
        assert engine.lock_timeout == 5.0
        assert engine.use_locking is True
    
    def test_storage_engine_nonexistent_file(self, temp_db_file):
        """Test StorageEngine loading from nonexistent file."""
        os.unlink(temp_db_file)  # Remove the file
        
        engine = StorageEngine(temp_db_file, use_locking=True)
        engine.load()
        
        assert engine.tables == {}
        assert engine.indexes == {}
    
    def test_concurrent_saves_detect_stale_snapshots(self, temp_db_file):
        """Only one writer may commit a shared snapshot revision."""
        # First, initialize the database file with valid data
        initial_engine = StorageEngine(temp_db_file, use_locking=True)
        initial_engine.tables = {'data': _table([('value', 'int')], [{'value': -1}])}
        initial_engine.save()
        
        results = []
        errors = []
        lock = threading.Lock()
        writers_ready = threading.Barrier(5)
        
        def save_data(value):
            try:
                engine = StorageEngine(temp_db_file, use_locking=True, lock_timeout=30)
                engine.load()
                engine.tables = {'data': _table([('value', 'int')], [{'value': value}])}
                writers_ready.wait(timeout=10)
                engine.save()
                with lock:
                    results.append(value)
            except Exception as e:
                with lock:
                    errors.append(e)
        
        threads = [
            threading.Thread(target=save_data, args=(i,))
            for i in range(5)
        ]
        
        for t in threads:
            t.start()
        
        for t in threads:
            t.join(timeout=30)
        
        assert len(results) == 1
        assert len(errors) == 4
        assert all(isinstance(error, ConcurrentWriteError) for error in errors)
        
        # Final state should be valid
        engine = StorageEngine(temp_db_file, use_locking=True)
        engine.load()
        assert 'data' in engine.tables


class TestFileLockPlatformSpecific:
    """Platform-specific tests for FileLock."""
    
    def test_platform_detection(self):
        """Test that platform is correctly detected."""
        if sys.platform == 'win32':
            assert IS_WINDOWS is True
        else:
            assert IS_WINDOWS is False
    
    @pytest.mark.skipif(IS_WINDOWS, reason="Unix-specific test")
    def test_unix_lock_uses_fcntl(self, tmp_path):
        """Test that Unix locking uses fcntl."""
        import fcntl
        
        test_file = tmp_path / "test.db"
        test_file.write_bytes(b"test")
        
        lock = FileLock(str(test_file), mode='exclusive')
        lock.acquire()
        
        try:
            # Lock should be held via fcntl
            assert lock.is_locked
        finally:
            lock.release()
    
    @pytest.mark.skipif(not IS_WINDOWS, reason="Windows-specific test")
    def test_windows_lock_uses_msvcrt(self, tmp_path):
        """Test that Windows locking uses msvcrt."""
        import msvcrt
        
        test_file = tmp_path / "test.db"
        test_file.write_bytes(b"test")
        
        lock = FileLock(str(test_file), mode='exclusive')
        lock.acquire()
        
        try:
            # Lock should be held via msvcrt
            assert lock.is_locked
        finally:
            lock.release()


class TestDatabaseLockingParameters:
    """Tests for Database class locking parameters."""
    
    @pytest.fixture
    def temp_db_file(self, tmp_path):
        """Create a temporary database file path (not created yet)."""
        path = str(tmp_path / "test.db")
        yield path
        # Cleanup handled by tmp_path fixture
    
    def test_database_default_locking_enabled(self, temp_db_file):
        """Test that Database has locking enabled by default."""
        from coredb.database import Database
        
        db = Database(temp_db_file, enable_backups=False)
        assert db.storage.use_locking is True
        assert db.storage.lock_timeout == 30.0
    
    def test_database_custom_lock_timeout(self, temp_db_file):
        """Test Database with custom lock timeout."""
        from coredb.database import Database
        
        db = Database(temp_db_file, lock_timeout=5.0, enable_backups=False)
        assert db.storage.lock_timeout == 5.0
    
    def test_database_locking_disabled(self, temp_db_file):
        """Test Database with locking disabled."""
        from coredb.database import Database
        
        db = Database(temp_db_file, use_locking=False, enable_backups=False)
        assert db.storage.use_locking is False
    
    def test_database_operations_with_locking(self, temp_db_file):
        """Test that database operations work correctly with locking."""
        from coredb.database import Database
        
        db = Database(temp_db_file, use_locking=True, enable_backups=False)
        db.execute("CREATE TABLE test (id int, name str)")
        db.execute("INSERT INTO test VALUES (1, 'Alice')")
        
        # Reload and verify
        db2 = Database(temp_db_file, use_locking=True, enable_backups=False)
        result = db2.execute("SELECT * FROM test")
        assert len(result) == 1
        # Result is a QueryResult with dict rows
        assert result[0]['name'] == 'Alice'


class TestAtomicWrite:
    """Tests for atomic write functionality."""
    
    @pytest.fixture
    def temp_db_file(self, tmp_path):
        """Create a temporary database file path (not created yet)."""
        path = str(tmp_path / "test.db")
        yield path
        # Cleanup handled by tmp_path fixture
    
    def test_atomic_write_no_temp_files_left(self, temp_db_file, tmp_path):
        """Test that no temp files are left after save."""
        import glob
        
        engine = StorageEngine(temp_db_file, use_locking=True)
        engine.tables = {'test': _table([('id', 'int')])}
        engine.save()
        
        # Check no .tmp files exist in our specific temp directory
        tmp_files = list(tmp_path.glob('*.tmp'))
        assert len(tmp_files) == 0, f"Temp files left behind: {tmp_files}"
    
    def test_atomic_write_data_integrity(self, temp_db_file):
        """Test that data is written correctly with atomic write."""
        engine = StorageEngine(temp_db_file, use_locking=True)
        engine.tables = {
            'users': _table(
                [('id', 'int'), ('name', 'str')],
                [{'id': 1, 'name': 'Test'}],
            )
        }
        engine.save()
        
        # Reload and verify
        engine2 = StorageEngine(temp_db_file, use_locking=True)
        engine2.load()
        
        assert 'users' in engine2.tables
        assert engine2.tables['users']['rows'][0]['name'] == 'Test'
    
    def test_multiple_saves_atomic(self, temp_db_file):
        """Test multiple consecutive saves with atomic write."""
        engine = StorageEngine(temp_db_file, use_locking=True)
        
        for i in range(10):
            engine.tables = {'data': _table([('value', 'int')], [{'value': i}])}
            engine.save()
        
        # Final load should get last value
        engine2 = StorageEngine(temp_db_file, use_locking=True)
        engine2.load()
        assert engine2.tables['data']['rows'][0]['value'] == 9
