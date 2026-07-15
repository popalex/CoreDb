"""
CoreDb - An in-memory SQL database with MessagePack persistence.
"""

from coredb.config import CoreDbConfig
from coredb.database import Database
from coredb.exceptions import ConcurrentWriteError
from coredb.result import QueryResult, InsertResult, UpdateResult, DeleteResult

__all__ = [
	'Database',
	'CoreDbConfig',
	'QueryResult',
	'InsertResult',
	'UpdateResult',
	'DeleteResult',
	'ConcurrentWriteError',
]
