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
                               IndeterminateCommitError,
                               ParameterBindingError,
                               QueryResourceLimitError,
                               TransactionScopeError,
                               UnsupportedDatabaseSchemaVersionError,
                               UnsupportedDatabaseVersionError)
from coredb.result import (CreateIndexResult, CreateTableResult, DeleteResult,
                           DropIndexResult, DropTableResult, ExecutionResult,
                           ExplainResult, InsertResult, QueryResult,
                           TransactionResult, UpdateResult)

__version__ = '0.1.0'

__all__ = [
	'__version__',
	'Database',
	'CoreDbConfig',
	'QueryResult',
	'InsertResult',
	'UpdateResult',
	'DeleteResult',
	'CreateTableResult',
	'DropTableResult',
	'CreateIndexResult',
	'DropIndexResult',
	'TransactionResult',
	'ExplainResult',
	'ExecutionResult',
	'ActiveTransactionError',
	'TransactionScopeError',
	'ConcurrentWriteError',
	'IndeterminateCommitError',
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
