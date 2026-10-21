"""
Cross-Platform File Locking for CoreDb.

Provides a platform-independent file locking mechanism that works on both
Windows and Unix-like systems (Linux, macOS) to prevent database corruption
from concurrent access.

Usage:
    with FileLock(filename, mode='exclusive') as lock:
        # Perform file operations while holding the lock
        pass
"""

import logging
import os
import sys
import time
import weakref
from typing import Literal, Optional, Union

from coredb.exceptions import DatabaseLockError, DatabaseLockTimeoutError

logger = logging.getLogger(__name__)

_ACTIVE_LOCKS = weakref.WeakSet()


def _close_inherited_locks() -> None:
    """Close child descriptors without unlocking the parent's open description."""
    for lock in list(_ACTIVE_LOCKS):
        try:
            lock.release()
        except OSError:
            pass


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_close_inherited_locks)

# Platform detection
IS_WINDOWS = sys.platform == 'win32'

if IS_WINDOWS:
    import msvcrt
else:
    import fcntl


# Backward-compatible storage-layer names. Lock failures now use the central
# public database exception hierarchy without requiring callers to change old
# imports immediately.
FileLockError = DatabaseLockError
FileLockTimeoutError = DatabaseLockTimeoutError

PathInput = Union[str, os.PathLike[str]]


def canonical_database_path(filename: PathInput) -> str:
    """Return one absolute identity for relative, user, and symlink aliases."""
    path = os.fspath(filename)
    if not isinstance(path, str):
        raise TypeError("database filename must be a string path")
    return os.path.realpath(os.path.abspath(os.path.expanduser(path)))


class FileLock:
    """
    Cross-platform file locking mechanism.
    
    Supports both exclusive (write) and shared (read) locks:
    - Exclusive lock: Only one process can hold the lock
    - Shared lock: Multiple processes can hold read locks simultaneously
    
    Works on Windows (using msvcrt) and Unix-like systems (using fcntl).
    
    Example:
        # Exclusive lock for writing
        with FileLock('data.db', mode='exclusive') as lock:
            with open('data.db', 'wb') as f:
                f.write(data)
        
        # Shared lock for reading
        with FileLock('data.db', mode='shared') as lock:
            with open('data.db', 'rb') as f:
                data = f.read()
    """
    
    LOCK_EXT = '.lock'
    
    def __init__(
        self,
        filename: PathInput,
        mode: Literal['exclusive', 'shared'] = 'exclusive',
        timeout: Optional[float] = 30.0,
        retry_interval: float = 0.1
    ):
        """
        Initialize file lock.
        
        Args:
            filename: Path to the file to lock (lock file will be created alongside)
            mode: Lock mode - 'exclusive' for write, 'shared' for read
            timeout: Maximum time to wait for lock (None for infinite, 0 for non-blocking)
            retry_interval: Time between retry attempts in seconds
        """
        self.filename = canonical_database_path(filename)
        self.lock_filename = self.filename + self.LOCK_EXT
        self.mode = mode
        self.timeout = timeout
        self.retry_interval = retry_interval
        self._lock_file_handle = None
        self._is_locked = False
        self._owner_pid = os.getpid()
        _ACTIVE_LOCKS.add(self)
    
    def acquire(self) -> bool:
        """
        Acquire the file lock.
        
        Returns:
            True if lock was acquired successfully
            
        Raises:
            FileLockTimeoutError: If timeout expires before lock is acquired
            FileLockError: If lock acquisition fails for other reasons
        """
        if self._is_locked:
            logger.debug(f"Lock already acquired for {self.filename}")
            return True

        self._owner_pid = os.getpid()
        _ACTIVE_LOCKS.add(self)
        
        start_time = time.monotonic()
        
        # Create lock file if it doesn't exist and open it once
        self._ensure_lock_file_exists()
        
        try:
            # Open the lock file once before the retry loop
            if not self._lock_file_handle:
                self._lock_file_handle = open(self.lock_filename, 'r+b')
            
            while True:
                try:
                    if self._try_lock():
                        self._is_locked = True
                        _ACTIVE_LOCKS.add(self)
                        logger.debug(f"Acquired {self.mode} lock on {self.filename}")
                        return True
                        
                except (OSError, BlockingIOError):
                    # Lock is held by another process, retry if timeout allows
                    pass
                
                if self.timeout == 0:
                    # Non-blocking mode, fail immediately
                    raise FileLockError(
                        f"Could not acquire {self.mode} lock (non-blocking)",
                        filename=self.filename
                    )

                # Check timeout
                elapsed = time.monotonic() - start_time
                if self.timeout is not None and elapsed >= self.timeout:
                    raise FileLockTimeoutError(self.filename, self.timeout)
                
                # Wait before retry
                time.sleep(self.retry_interval)
                
        except BaseException:
            # Clean up file handle on any error
            if self._lock_file_handle:
                self._lock_file_handle.close()
                self._lock_file_handle = None
            self._is_locked = False
            _ACTIVE_LOCKS.discard(self)
            raise
    
    def release(self):
        """
        Release the file lock.
        
        The lock file is kept in place to allow other waiting processes to acquire
        the lock. Lock files are small and reused across lock operations.
        """
        if not self._lock_file_handle:
            return
        if not self._is_locked and self._owner_pid == os.getpid():
            return
        
        try:
            if self._owner_pid == os.getpid():
                self._unlock()
                logger.debug(f"Released {self.mode} lock on {self.filename}")
        finally:
            self._is_locked = False
            _ACTIVE_LOCKS.discard(self)
            if self._lock_file_handle:
                handle = self._lock_file_handle
                self._lock_file_handle = None
                handle.close()
    
    def _ensure_lock_file_exists(self):
        """Create lock file if it doesn't exist."""
        if not os.path.exists(self.lock_filename):
            try:
                # Create the lock file with minimal content
                with open(self.lock_filename, 'wb') as f:
                    f.write(b'\x00')  # Write a single null byte
            except OSError:
                # Another process might have created it, which is fine
                pass
    
    def _try_lock(self) -> bool:
        """
        Attempt to acquire lock using platform-specific mechanism.
        
        Returns:
            True if lock acquired, False if would block
        """
        if IS_WINDOWS:
            return self._try_lock_windows()
        else:
            return self._try_lock_unix()
    
    def _try_lock_windows(self) -> bool:
        """Windows-specific locking using msvcrt."""
        try:
            # Get file descriptor
            fd = self._lock_file_handle.fileno()
            
            # Seek to beginning
            self._lock_file_handle.seek(0)
            
            # Lock first byte (LK_NBLCK = non-blocking exclusive, LK_NBRLCK = non-blocking shared)
            # Note: msvcrt doesn't have true shared locks, so we use exclusive for both
            # For read operations, this still prevents corruption
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
            
        except OSError:
            # Lock is held by another process
            return False
    
    def _try_lock_unix(self) -> bool:
        """Unix-specific locking using fcntl."""
        try:
            fd = self._lock_file_handle.fileno()
            
            if self.mode == 'exclusive':
                # Exclusive lock (LOCK_EX) with non-blocking (LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                # Shared lock (LOCK_SH) with non-blocking (LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            
            return True
            
        except (OSError, BlockingIOError):
            # Lock is held by another process
            return False
    
    def _unlock(self):
        """Release lock using platform-specific mechanism."""
        if IS_WINDOWS:
            self._unlock_windows()
        else:
            self._unlock_unix()
    
    def _unlock_windows(self):
        """Windows-specific unlock using msvcrt."""
        try:
            fd = self._lock_file_handle.fileno()
            self._lock_file_handle.seek(0)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass  # Already unlocked
    
    def _unlock_unix(self):
        """Unix-specific unlock using fcntl."""
        try:
            fd = self._lock_file_handle.fileno()
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass  # Already unlocked
    
    def _cleanup_lock_file(self):
        """
        Delete the lock file if it exists.
        
        This prevents accumulation of stale lock files. Failures are silently
        ignored since another process might be using the file, or it may have
        already been deleted.
        """
        try:
            if os.path.exists(self.lock_filename):
                os.remove(self.lock_filename)
                logger.debug(f"Cleaned up lock file: {self.lock_filename}")
        except OSError as e:
            # Ignore errors - file might be in use by another process or already deleted
            logger.debug(f"Could not delete lock file {self.lock_filename}: {e}")
    
    @property
    def is_locked(self) -> bool:
        """Check if lock is currently held."""
        return self._is_locked
    
    def __enter__(self) -> 'FileLock':
        """Context manager entry - acquire lock."""
        self.acquire()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - release lock."""
        self.release()
        return False  # Don't suppress exceptions
    
    def __del__(self):
        """Destructor - ensure lock is released."""
        self.release()
