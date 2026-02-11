"""
Storage package for CoreDb.

Handles persistence and file I/O operations.
"""

from .storage_engine import StorageEngine
from .file_lock import FileLock, FileLockError, FileLockTimeoutError
from .checksum_manager import HEADER as CHECKSUM_HEADER, HEADER_SIZE, CHECKSUM_SIZE

__all__ = [
    'StorageEngine', 
    'FileLock', 
    'FileLockError', 
    'FileLockTimeoutError',
    'CHECKSUM_HEADER',
    'HEADER_SIZE',
    'CHECKSUM_SIZE'
]
