"""
CoreDb - An in-memory SQL database with MessagePack persistence.
"""

from coredb.config import CoreDbConfig
from coredb.database import Database
from coredb.exceptions import (ActiveTransactionError, ConcurrentWriteError,
                               DatabaseLockError,
                               DatabaseLockTimeoutError, DatabaseOwnershipError,
                               DatabaseResourceLimitError,
                               DuplicateResultColumnError,
                               ParameterBindingError,
                               QueryResourceLimitError,
                               UnsupportedDatabaseSchemaVersionError,
                               UnsupportedDatabaseVersionError)
from coredb.result import QueryResult, InsertResult, UpdateResult, DeleteResult

__version__ = '0.1.0'

__all__ = [
	'__version__',
	'Database',
	'CoreDbConfig',
	'QueryResult',
	'InsertResult',
	'UpdateResult',
	'DeleteResult',
	'ActiveTransactionError',
	'ConcurrentWriteError',
	'DatabaseLockError',
	'DatabaseLockTimeoutError',
	'DatabaseOwnershipError',
	'DatabaseResourceLimitError',
	'QueryResourceLimitError',
	'DuplicateResultColumnError',
	'ParameterBindingError',
	'UnsupportedDatabaseSchemaVersionError',
	'UnsupportedDatabaseVersionError',
]
