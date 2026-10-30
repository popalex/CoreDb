"""
CoreDb Exception Classes.

This module consolidates all custom exceptions used throughout CoreDb.
"""


class SQLParserError(Exception):
    """Base class for SQL parser errors."""
    
    def __init__(self, message="SQL parser error", sql: str = None):
        self.message = message
        self.sql = sql
        super().__init__(self._format_message())
    
    def _format_message(self) -> str:
        """Format error message with optional SQL context."""
        if self.sql:
            return f"{self.message}\nSQL: {self.sql}"
        return self.message
    
    def with_sql(self, sql: str) -> "SQLParserError":
        """
        Return a new exception with SQL context added.
        
        Args:
            sql: The original SQL statement that caused the error
            
        Returns:
            New exception instance with SQL context
        """
        return self.__class__(self.message, sql=sql)


class InvalidSQLStatementError(SQLParserError):
    """Exception raised for invalid SQL statements."""
    
    def __init__(self, message="Invalid SQL statement", sql: str = None):
        super().__init__(message, sql=sql)
    
    def with_sql(self, sql: str) -> "InvalidSQLStatementError":
        """Return a new exception with SQL context added."""
        return InvalidSQLStatementError(self.message, sql=sql)


class ParameterBindingError(SQLParserError):
    """Raised when SQL parameters cannot be bound structurally."""

    def __init__(self, message="Parameter binding error", sql: str = None):
        super().__init__(message, sql=sql)

    def with_sql(self, sql: str) -> "ParameterBindingError":
        return ParameterBindingError(self.message, sql=sql)


class IntegrityError(SQLParserError):
    """Exception raised for integrity errors."""
    
    def __init__(self, message="Integrity error", sql: str = None):
        super().__init__(message, sql=sql)
    
    def with_sql(self, sql: str) -> "IntegrityError":
        """Return a new exception with SQL context added."""
        return IntegrityError(self.message, sql=sql)


class UnsupportedSQLOperationError(SQLParserError):
    """Exception raised for unsupported SQL operations."""
    
    def __init__(self, operation: str, sql: str = None):
        self.operation = operation
        message = f"Unsupported SQL operation: {operation}"
        super().__init__(message, sql=sql)
    
    def with_sql(self, sql: str) -> "UnsupportedSQLOperationError":
        """Return a new exception with SQL context added."""
        return UnsupportedSQLOperationError(self.operation, sql=sql)


class WhereClauseError(SQLParserError):
    """Exception for WHERE clause parsing and evaluation errors."""
    
    def __init__(self, message="WHERE clause error", sql: str = None):
        super().__init__(message, sql=sql)
    
    def with_sql(self, sql: str) -> "WhereClauseError":
        """Return a new exception with SQL context added."""
        return WhereClauseError(self.message, sql=sql)


class DatabaseLockError(Exception):
    """Exception raised when database file locking fails."""
    
    def __init__(self, message: str, filename: str = None):
        self.message = message
        self.filename = filename
        super().__init__(self._format_message())
    
    def _format_message(self) -> str:
        if self.filename:
            return f"{self.message} (file: {self.filename})"
        return self.message


class DatabaseLockTimeoutError(DatabaseLockError):
    """Exception raised when lock acquisition times out."""
    
    def __init__(self, filename: str, timeout: float):
        self.timeout = timeout
        super().__init__(
            f"Failed to acquire database lock within {timeout} seconds",
            filename=filename
        )


class ConcurrentWriteError(Exception):
    """Raised when a stale database snapshot attempts to overwrite newer data."""

    def __init__(self, filename: str, expected_revision: int, actual_revision: int):
        self.filename = filename
        self.expected_revision = expected_revision
        self.actual_revision = actual_revision
        super().__init__(
            "Database changed since it was loaded "
            f"(expected revision {expected_revision}, found {actual_revision}; "
            f"file: {filename}). Reload before retrying the operation."
        )


class IndeterminateCommitError(RuntimeError):
    """Raised when file replacement completed but commit completion failed."""

    def __init__(self, filename: str, previous_revision: int, attempted_revision: int):
        self.filename = filename
        self.previous_revision = previous_revision
        self.attempted_revision = attempted_revision
        super().__init__(
            "Commit outcome is uncertain after database file replacement. "
            f"Previous revision {previous_revision}, attempted revision "
            f"{attempted_revision}, file: {filename}. "
            "Do not retry this operation automatically. Discard this handle "
            "and open a new Database instance to inspect persisted state."
        )


class DatabaseOwnershipError(RuntimeError):
    """Raised when a database instance is used outside its owning context."""

    def __init__(
        self,
        owner_pid: int,
        owner_thread_id: int,
        current_pid: int,
        current_thread_id: int,
    ):
        self.owner_pid = owner_pid
        self.owner_thread_id = owner_thread_id
        self.current_pid = current_pid
        self.current_thread_id = current_thread_id
        if current_pid != owner_pid:
            reason = "a different process"
        else:
            reason = "a different thread"
        super().__init__(
            f"Database instance belongs to process {owner_pid}, thread "
            f"{owner_thread_id}, but was used from {reason} "
            f"(process {current_pid}, thread {current_thread_id}). "
            "Create a separate Database instance in each thread or process."
        )


class TransactionScopeError(RuntimeError):
    """Raised when transaction control would escape a managed scope."""

    def __init__(self, action: str, transaction_depth: int):
        self.action = action
        self.transaction_depth = transaction_depth
        detail = (
            "Managed transaction layer changed before context exit"
            if action == "exit"
            else f"Manual {action.upper()} is not allowed inside a managed scope"
        )
        super().__init__(
            f"{detail} at transaction depth {transaction_depth}. "
            "Use nested transaction() contexts and resolve remaining work "
            "after the scope exits."
        )


class ActiveTransactionError(RuntimeError):
    """Raised when lifecycle completion would abandon an active transaction."""

    def __init__(self, transaction_depth: int):
        self.transaction_depth = transaction_depth
        super().__init__(
            "Cannot close database while "
            f"{transaction_depth} transaction layer(s) are active. "
            "Commit or roll back the transaction before closing."
        )


class DatabaseResourceLimitError(RuntimeError):
    """Raised when persisted input exceeds a configured resource boundary."""

    def __init__(
        self,
        resource: str,
        limit: int,
        actual: int,
        file_path: str,
    ):
        self.resource = resource
        self.limit = limit
        self.actual = actual
        self.file_path = file_path
        super().__init__(
            f"Database {resource} limit exceeded: configured maximum {limit}, "
            f"found {actual} (file: {file_path})"
        )


class QueryResourceLimitError(RuntimeError):
    """Raised when query intermediate results exceed a configured boundary."""

    def __init__(self, resource: str, limit: int, actual: int):
        self.resource = resource
        self.limit = limit
        self.actual = actual
        super().__init__(
            f"Query {resource} limit exceeded: configured maximum {limit}, "
            f"would materialize at least {actual} rows"
        )


class DuplicateResultColumnError(ValueError):
    """Raised when a dictionary result view would lose duplicate columns."""

    def __init__(self, columns):
        self.columns = tuple(columns)
        super().__init__(
            "Dictionary row views require unique column labels; duplicate "
            f"columns: {', '.join(self.columns)}. Use fetchall() or to_list() "
            "to preserve positional values."
        )


class UnsupportedDatabaseVersionError(Exception):
    """Raised when a database uses a newer payload format than CoreDb."""

    def __init__(
        self,
        file_path: str,
        found_version: int,
        max_supported_version: int,
    ):
        self.file_path = file_path
        self.found_version = found_version
        self.max_supported_version = max_supported_version
        super().__init__(
            f"Database payload version {found_version} is newer than the "
            f"maximum supported version {max_supported_version} "
            f"(file: {file_path}). Upgrade CoreDb before opening this file."
        )


class UnsupportedDatabaseSchemaVersionError(Exception):
    """Raised when a database uses a newer logical schema than CoreDb."""

    def __init__(
        self,
        file_path: str,
        found_version: int,
        max_supported_version: int,
    ):
        self.file_path = file_path
        self.found_version = found_version
        self.max_supported_version = max_supported_version
        super().__init__(
            f"Database schema version {found_version} is newer than the "
            f"maximum supported version {max_supported_version} "
            f"(file: {file_path}). Upgrade CoreDb before opening this file."
        )


class CorruptionError(SQLParserError):
    """Raised when database corruption is detected."""
    
    def __init__(self, message: str, file_path: str = None, 
                 backup_available: bool = False, sql: str = None):
        self.file_path = file_path
        self.backup_available = backup_available
        super().__init__(message, sql=sql)
    
    def with_sql(self, sql: str) -> "CorruptionError":
        """Return a new exception with SQL context added."""
        return CorruptionError(self.message, file_path=self.file_path,
                              backup_available=self.backup_available, sql=sql)


class BackupError(SQLParserError):
    """Raised when backup operations fail."""
    
    def __init__(self, message: str, file_path: str = None, sql: str = None):
        self.file_path = file_path
        super().__init__(message, sql=sql)
    
    def with_sql(self, sql: str) -> "BackupError":
        """Return a new exception with SQL context added."""
        return BackupError(self.message, file_path=self.file_path, sql=sql)


class RecoveryError(SQLParserError):
    """Raised when recovery attempts fail."""
    
    def __init__(self, message: str, file_path: str = None, 
                 attempted_backups: int = 0, sql: str = None):
        self.file_path = file_path
        self.attempted_backups = attempted_backups
        super().__init__(message, sql=sql)
    
    def with_sql(self, sql: str) -> "RecoveryError":
        """Return a new exception with SQL context added."""
        return RecoveryError(self.message, file_path=self.file_path,
                           attempted_backups=self.attempted_backups, sql=sql)
