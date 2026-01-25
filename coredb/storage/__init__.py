"""
Storage package for CoreDb.

Handles persistence and file I/O operations.
"""

from .storage_engine import StorageEngine

__all__ = ['StorageEngine']
