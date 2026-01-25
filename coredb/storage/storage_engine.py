"""
Storage Engine for CoreDb.

Handles database persistence using MessagePack serialization.
"""

import logging
import msgpack

logger = logging.getLogger(__name__)


class StorageEngine:
    """
    Manages database state persistence to/from MessagePack files.
    """
    
    def __init__(self, filename: str):
        """
        Initialize storage engine.
        
        Args:
            filename: Path to the database file
        """
        self.filename = filename
        self.tables = {}
        self.indexes = {}
        self.index_names = {}
        self.primary_keys = {}
    
    def load(self):
        """
        Load database state from MessagePack file.
        
        If file doesn't exist, initializes empty database state.
        """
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
        """
        with open(self.filename, 'wb') as file:
            data = {
                'tables': self.tables,
                'indexes': self.indexes,
                'index_names': self.index_names,
                'primary_keys': self.primary_keys
            }
            msgpack.pack(data, file)
            logger.debug(f"Database saved to {self.filename}")
    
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
