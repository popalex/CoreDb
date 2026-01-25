"""
CoreDb Exception Classes.

This module consolidates all custom exceptions used throughout CoreDb.
"""


class SQLParserError(Exception):
    """Base class for SQL parser errors."""
    pass


class InvalidSQLStatementError(SQLParserError):
    """Exception raised for invalid SQL statements."""
    def __init__(self, message="Invalid SQL statement"):
        self.message = message
        super().__init__(self.message)


class IntegrityError(SQLParserError):
    """Exception raised for integrity errors."""
    def __init__(self, message="Integrity error"):
        self.message = message
        super().__init__(self.message)


class UnsupportedSQLOperationError(SQLParserError):
    """Exception raised for unsupported SQL operations."""
    def __init__(self, operation):
        self.message = f"Unsupported SQL operation: {operation}"
        super().__init__(self.message)


class WhereClauseError(Exception):
    """Base exception for WHERE clause errors."""
    pass
