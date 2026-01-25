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
