"""
Storage Engine for CoreDb.

Handles database persistence using MessagePack serialization.
Includes cross-platform file locking for concurrent access protection.
"""

import logging
import os
import tempfile
from typing import Optional

import msgpack

from .file_lock import FileLock, FileLockError, FileLockTimeoutError

logger = logging.getLogger(__name__)


class StorageEngine:
    """
    Manages database state persistence to/from MessagePack files.
    
    Uses cross-platform file locking to prevent database corruption
    from concurrent access. Supports both Windows and Unix-like systems.
    """
    
    def __init__(
        self, 
        filename: str, 
        lock_timeout: Optional[float] = 30.0,
        use_locking: bool = True
    ):
        """
        Initialize storage engine.
        
        Args:
            filename: Path to the database file
            lock_timeout: Maximum time to wait for file lock (None for infinite, 0 for non-blocking)
            use_locking: Whether to use file locking (can be disabled for testing)
        """
        self.filename = filename
        self.lock_timeout = lock_timeout
        self.use_locking = use_locking
        self.tables = {}
        self.indexes = {}
        self.index_names = {}
        self.primary_keys = {}
    
    def load(self):
        """
        Load database state from MessagePack file.
        
        If file doesn't exist, initializes empty database state.
        Uses shared (read) lock to allow concurrent reads.
        
        Raises:
            FileLockTimeoutError: If lock cannot be acquired within timeout
            FileLockError: If locking fails for other reasons
        """
        try:
            if self.use_locking:
                with FileLock(self.filename, mode='shared', timeout=self.lock_timeout):
                    self._load_from_file()
            else:
                self._load_from_file()
        except FileNotFoundError:
            logger.debug(f"Database file {self.filename} not found, initializing empty database")
            self.tables = {}
            self.indexes = {}
            self.index_names = {}
            self.primary_keys = {}
    
    def _load_from_file(self):
        """Internal method to load data from file (called while holding lock)."""
        try:
            with open(self.filename, 'rb') as file:
                data = msgpack.unpack(file, raw=False)
                self.tables = data.get('tables', {})
                self.indexes = data.get('indexes', {})
                self.index_names = data.get('index_names', {})
                self.primary_keys = data.get('primary_keys', {})
                logger.debug(f"Database loaded from {self.filename}")
        except FileNotFoundError:
            logger.debug(f"Database file {self.filename} not found, initializing empty database")
            self.tables = {}
            self.indexes = {}
            self.index_names = {}
            self.primary_keys = {}
    
    def save(self):
        """
        Save current database state to MessagePack file.
        
        Uses exclusive (write) lock to prevent concurrent writes
        and ensure data integrity.
        
        Raises:
            FileLockTimeoutError: If lock cannot be acquired within timeout
            FileLockError: If locking fails for other reasons
        """
        if self.use_locking:
            with FileLock(self.filename, mode='exclusive', timeout=self.lock_timeout):
                self._save_to_file()
        else:
            self._save_to_file()
    
    def _save_to_file(self):
        """Internal method to save data to file (called while holding lock).
        
        Uses atomic write pattern: write to temp file, then rename.
        This prevents partial writes from corrupting the database.
        """
        data = {
            'tables': self.tables,
            'indexes': self.indexes,
            'index_names': self.index_names,
            'primary_keys': self.primary_keys
        }
        
        # Get directory of the database file
        dir_path = os.path.dirname(os.path.abspath(self.filename)) or '.'
        
        # Write to temporary file first
        fd, temp_path = tempfile.mkstemp(dir=dir_path, suffix='.tmp')
        try:
            with os.fdopen(fd, 'wb') as file:
                msgpack.pack(data, file)
            
            # Atomic rename (on POSIX; on Windows, need to remove first)
            if os.name == 'nt':  # Windows
                if os.path.exists(self.filename):
                    os.replace(temp_path, self.filename)
                else:
                    os.rename(temp_path, self.filename)
            else:  # POSIX - atomic rename
                os.rename(temp_path, self.filename)
            
            logger.debug(f"Database saved to {self.filename}")
        except Exception:
            # Clean up temp file on error
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            raise
    
    def get_state(self) -> dict:
        """
        Get current database state as a dictionary.
        
        Returns:
            Dictionary containing tables, indexes, index_names, and primary_keys
        """
        return {
            'tables': self.tables,
            'indexes': self.indexes,
            'index_names': self.index_names,
            'primary_keys': self.primary_keys
        }
    
    def set_state(self, state: dict):
        """
        Set database state from a dictionary.
        
        Args:
            state: Dictionary containing tables, indexes, index_names, and primary_keys
        """
        self.tables = state.get('tables', {})
        self.indexes = state.get('indexes', {})
        self.index_names = state.get('index_names', {})
        self.primary_keys = state.get('primary_keys', {})
