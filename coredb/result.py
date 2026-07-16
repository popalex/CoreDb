"""
Result objects for CoreDb query operations.

This module provides structured result objects that replace raw tuples/lists
with feature-rich objects supporting iteration, indexing, and multiple access patterns.
"""

from typing import Any, Dict, Iterator, List, Optional, Tuple, TypeAlias, Union

from coredb.exceptions import DuplicateResultColumnError


class QueryResult:
    """
    Result object for SELECT queries.
    
    Provides multiple ways to access query results:
    - Direct iteration: for row in result
    - Indexing: result[0], result[1:3]
    - List of tuples (legacy): result.fetchall()
    - List of dicts: result.rows
    - Cursor-style: fetchone(), fetchmany(n)
    
    Attributes:
        columns: List of column names in result order
        rows: List of row dictionaries
        row_count: Number of rows in result
    
    Example:
        result = db.execute("SELECT * FROM users")
        
        # Access column names
        print(result.columns)  # ['id', 'name', 'email']
        
        # Iterate over rows as dicts
        for row in result:
            print(row['name'])
        
        # Access by index
        first_row = result[0]  # Returns dict
        
        # Get row count
        print(f"Found {result.row_count} rows")
        
        # Legacy tuple access
        tuples = result.fetchall()  # Returns List[Tuple]
        
        # Cursor-style access
        result.reset()
        while row := result.fetchone():
            print(row)
    """
    
    def __init__(self, columns: List[str], data: List[Tuple[Any, ...]]):
        """
        Initialize QueryResult with column names and row data.
        
        Args:
            columns: List of column names in order
            data: List of tuples containing row values
        """
        self._columns = tuple(columns)
        self._data = tuple(tuple(row) for row in data)
        self._cursor = 0
    
    @property
    def columns(self) -> List[str]:
        """Column names in result order."""
        return list(self._columns)
    
    @property
    def rows(self) -> List[Dict[str, Any]]:
        """Rows as list of dictionaries with column names as keys."""
        self._ensure_mapping_columns()
        return [
            dict(zip(self._columns, row_tuple))
            for row_tuple in self._data
        ]

    def _ensure_mapping_columns(self) -> None:
        """Reject lossy dictionary views over duplicate column labels."""
        seen = set()
        duplicates = []
        for column in self._columns:
            if column in seen and column not in duplicates:
                duplicates.append(column)
            seen.add(column)
        if duplicates:
            raise DuplicateResultColumnError(duplicates)
    
    @property
    def row_count(self) -> int:
        """Number of rows in result."""
        return len(self._data)
    
    def __len__(self) -> int:
        """Return number of rows."""
        return len(self._data)
    
    def __bool__(self) -> bool:
        """Return True if result contains any rows."""
        return len(self._data) > 0
    
    def __iter__(self) -> Iterator[Dict[str, Any]]:
        """Iterate over rows as dictionaries."""
        self._ensure_mapping_columns()
        for row_tuple in self._data:
            yield dict(zip(self._columns, row_tuple))
    
    def __getitem__(self, index) -> Any:
        """
        Access row by index or slice.
        
        Args:
            index: Integer index or slice
            
        Returns:
            For integer index: Row as dictionary
            For slice: List of row dictionaries
        """
        self._ensure_mapping_columns()
        if isinstance(index, slice):
            return [
                dict(zip(self._columns, row_tuple))
                for row_tuple in self._data[index]
            ]
        return dict(zip(self._columns, self._data[index]))
    
    def __eq__(self, other) -> bool:
        """
        Compare QueryResult with another QueryResult or list of tuples.
        
        Supports comparison with List[Tuple] for backward compatibility.
        """
        if isinstance(other, QueryResult):
            return self._columns == other._columns and self._data == other._data
        elif isinstance(other, list):
            # Backward compatibility: compare with list of tuples
            return list(self._data) == other
        return False
    
    def __contains__(self, item) -> bool:
        """
        Check if a row exists in the result.
        
        Supports both tuple and dict formats for backward compatibility.
        
        Args:
            item: Tuple or dict representing a row
            
        Returns:
            True if the row exists in the result
        """
        if isinstance(item, tuple):
            return item in self._data
        elif isinstance(item, dict):
            return item in self.rows
        return False
    
    def __repr__(self) -> str:
        """Return string representation."""
        return f"QueryResult(columns={self._columns}, row_count={self.row_count})"
    
    def __str__(self) -> str:
        """Return human-readable string representation."""
        if self.row_count == 0:
            return f"QueryResult: 0 rows, columns={self._columns}"
        preview = self._data[:3]
        more = f"... and {self.row_count - 3} more rows" if self.row_count > 3 else ""
        return f"QueryResult: {self.row_count} rows, columns={self._columns}\n{preview}{more}"
    
    def fetchone(self) -> Optional[Dict[str, Any]]:
        """
        Fetch the next row as a dictionary.
        
        Returns:
            Row as dictionary, or None if no more rows
        """
        if self._cursor >= len(self._data):
            return None
        self._ensure_mapping_columns()
        row = dict(zip(self._columns, self._data[self._cursor]))
        self._cursor += 1
        return row
    
    def fetchmany(self, size: int = 1) -> List[Dict[str, Any]]:
        """
        Fetch next 'size' rows as list of dictionaries.
        
        Args:
            size: Number of rows to fetch (default 1)
            
        Returns:
            List of row dictionaries (may be fewer than size if near end)
        """
        if size < 0:
            size = 0
        self._ensure_mapping_columns()
        end = min(self._cursor + size, len(self._data))
        rows = [
            dict(zip(self._columns, row_tuple))
            for row_tuple in self._data[self._cursor:end]
        ]
        self._cursor = end
        return rows
    
    def fetchall(self) -> List[Tuple[Any, ...]]:
        """
        Fetch all remaining rows as list of tuples.
        
        This method provides backward compatibility with the original
        List[Tuple] return type. Resets cursor after fetching.
        
        Returns:
            List of tuples containing row values
        """
        remaining = self._data[self._cursor:]
        self._cursor = len(self._data)
        return list(remaining)
    
    def reset(self) -> None:
        """Reset cursor to beginning for fetchone/fetchmany operations."""
        self._cursor = 0
    
    def to_list(self) -> List[Tuple[Any, ...]]:
        """
        Convert result to list of tuples.
        
        Convenience method for backward compatibility.
        Does not affect cursor position.
        
        Returns:
            List of tuples containing all row values
        """
        return list(self._data)
    
    def to_dicts(self) -> List[Dict[str, Any]]:
        """
        Convert result to list of dictionaries.
        
        Convenience method - equivalent to accessing .rows property.
        Does not affect cursor position.
        
        Returns:
            List of dictionaries with column names as keys
        """
        return self.rows


class InsertResult:
    """
    Result object for INSERT operations.
    
    Provides information about the rows affected by an INSERT statement.
    
    Attributes:
        rows_affected: Number of rows inserted
    
    Example:
        result = db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
        print(f"Inserted {result.rows_affected} row(s)")
    """
    
    def __init__(self, rows_affected: int):
        """
        Initialize InsertResult.
        
        Args:
            rows_affected: Number of rows inserted
        """
        self._rows_affected = rows_affected
    
    @property
    def rows_affected(self) -> int:
        """Number of rows inserted."""
        return self._rows_affected
    
    def __repr__(self) -> str:
        """Return string representation."""
        return f"InsertResult(rows_affected={self._rows_affected})"
    
    def __eq__(self, other) -> bool:
        """Compare InsertResult with another InsertResult or None for backward compatibility."""
        if isinstance(other, InsertResult):
            return self._rows_affected == other._rows_affected
        elif other is None:
            # Backward compatibility: old code checking `result is None` or `result == None`
            return False
        return False
    
    def __bool__(self) -> bool:
        """Return True (INSERT always represents a completed operation)."""
        return True


class UpdateResult:
    """
    Result object for UPDATE operations.
    
    Provides information about the rows affected by an UPDATE statement.
    
    Attributes:
        rows_affected: Number of rows actually modified
        rows_matched: Number of rows that matched the WHERE clause
    
    Example:
        result = db.execute("UPDATE users SET name='Bob' WHERE id=1")
        print(f"Updated {result.rows_affected} row(s), matched {result.rows_matched}")
    """
    
    def __init__(self, rows_affected: int, rows_matched: int):
        """
        Initialize UpdateResult.
        
        Args:
            rows_affected: Number of rows that were actually modified
            rows_matched: Number of rows that matched the WHERE clause
        """
        self._rows_affected = rows_affected
        self._rows_matched = rows_matched
    
    @property
    def rows_affected(self) -> int:
        """Number of rows actually modified."""
        return self._rows_affected
    
    @property
    def rows_matched(self) -> int:
        """Number of rows that matched the WHERE clause."""
        return self._rows_matched
    
    def __repr__(self) -> str:
        """Return string representation."""
        return f"UpdateResult(rows_affected={self._rows_affected}, rows_matched={self._rows_matched})"
    
    def __eq__(self, other) -> bool:
        """Compare UpdateResult with another UpdateResult or None for backward compatibility."""
        if isinstance(other, UpdateResult):
            return (self._rows_affected == other._rows_affected and 
                    self._rows_matched == other._rows_matched)
        elif other is None:
            # Backward compatibility
            return False
        return False
    
    def __bool__(self) -> bool:
        """Return True (UPDATE always represents a completed operation)."""
        return True


class DeleteResult:
    """
    Result object for DELETE operations.
    
    Provides information about the rows affected by a DELETE statement.
    
    Attributes:
        rows_affected: Number of rows deleted
    
    Example:
        result = db.execute("DELETE FROM users WHERE id=1")
        print(f"Deleted {result.rows_affected} row(s)")
    """
    
    def __init__(self, rows_affected: int):
        """
        Initialize DeleteResult.
        
        Args:
            rows_affected: Number of rows deleted
        """
        self._rows_affected = rows_affected
    
    @property
    def rows_affected(self) -> int:
        """Number of rows deleted."""
        return self._rows_affected
    
    def __repr__(self) -> str:
        """Return string representation."""
        return f"DeleteResult(rows_affected={self._rows_affected})"
    
    def __eq__(self, other) -> bool:
        """Compare DeleteResult with another DeleteResult or None for backward compatibility."""
        if isinstance(other, DeleteResult):
            return self._rows_affected == other._rows_affected
        elif other is None:
            # Backward compatibility
            return False
        return False
    
    def __bool__(self) -> bool:
        """Return True (DELETE always represents a completed operation)."""
        return True


class CreateTableResult:
    """
    Result object for CREATE TABLE operations.
    
    Provides information about the table created.
    
    Attributes:
        table_name: Name of the created table
        columns_created: Number of columns in the table
        created: Whether the table was created instead of already existing
    
    Example:
        result = db.execute("CREATE TABLE users (id int, name str)")
        print(f"Created table '{result.table_name}' with {result.columns_created} columns")
    """
    
    def __init__(
        self,
        table_name: str,
        columns_created: int,
        created: bool = True,
    ):
        """
        Initialize CreateTableResult.
        
        Args:
            table_name: Name of the created table
            columns_created: Number of columns in the table
            created: Whether this operation created the table
        """
        self._table_name = table_name
        self._columns_created = columns_created
        self._created = created
    
    @property
    def table_name(self) -> str:
        """Name of the created table."""
        return self._table_name
    
    @property
    def columns_created(self) -> int:
        """Number of columns in the created table."""
        return self._columns_created

    @property
    def created(self) -> bool:
        """Whether this operation created the table."""
        return self._created
    
    def __repr__(self) -> str:
        """Return string representation."""
        guard = ", created=False" if not self._created else ""
        return (
            f"CreateTableResult(table_name='{self._table_name}', "
            f"columns_created={self._columns_created}{guard})"
        )
    
    def __eq__(self, other) -> bool:
        """Compare CreateTableResult with another CreateTableResult or None for backward compatibility."""
        if isinstance(other, CreateTableResult):
            return (self._table_name == other._table_name and 
                    self._columns_created == other._columns_created and
                    self._created == other._created)
        elif other is None:
            # Backward compatibility
            return False
        return False
    
    def __bool__(self) -> bool:
        """Return True (CREATE TABLE always represents a completed operation)."""
        return True


class DropTableResult:
    """
    Result object for DROP TABLE operations.
    
    Provides information about the table dropped.
    
    Attributes:
        table_name: Name of the dropped table
        dropped: Whether the table was dropped instead of already being absent
    
    Example:
        result = db.execute("DROP TABLE users")
        print(f"Dropped table '{result.table_name}'")
    """
    
    def __init__(self, table_name: str, dropped: bool = True):
        """
        Initialize DropTableResult.
        
        Args:
            table_name: Name of the dropped table
            dropped: Whether this operation dropped the table
        """
        self._table_name = table_name
        self._dropped = dropped
    
    @property
    def table_name(self) -> str:
        """Name of the dropped table."""
        return self._table_name

    @property
    def dropped(self) -> bool:
        """Whether this operation dropped the table."""
        return self._dropped
    
    def __repr__(self) -> str:
        """Return string representation."""
        guard = ", dropped=False" if not self._dropped else ""
        return f"DropTableResult(table_name='{self._table_name}'{guard})"
    
    def __eq__(self, other) -> bool:
        """Compare DropTableResult with another DropTableResult or None for backward compatibility."""
        if isinstance(other, DropTableResult):
            return (self._table_name == other._table_name and
                    self._dropped == other._dropped)
        elif other is None:
            # Backward compatibility
            return False
        return False
    
    def __bool__(self) -> bool:
        """Return True (DROP TABLE always represents a completed operation)."""
        return True


class CreateIndexResult:
    """
    Result object for CREATE INDEX operations.
    
    Provides information about the index created.
    
    Attributes:
        index_name: Name of the created index
        table_name: Name of the table the index is on
        column_name: Name of the indexed column
        created: Whether the index was created instead of already existing
    
    Example:
        result = db.execute("CREATE INDEX idx_users_name ON users (name)")
        print(f"Created index '{result.index_name}' on {result.table_name}.{result.column_name}")
    """
    
    def __init__(
        self,
        index_name: str,
        table_name: str,
        column_name: str,
        created: bool = True,
    ):
        """
        Initialize CreateIndexResult.
        
        Args:
            index_name: Name of the created index
            table_name: Name of the table the index is on
            column_name: Name of the indexed column
            created: Whether this operation created the index
        """
        self._index_name = index_name
        self._table_name = table_name
        self._column_name = column_name
        self._created = created
    
    @property
    def index_name(self) -> str:
        """Name of the created index."""
        return self._index_name
    
    @property
    def table_name(self) -> str:
        """Name of the table the index is on."""
        return self._table_name
    
    @property
    def column_name(self) -> str:
        """Name of the indexed column."""
        return self._column_name

    @property
    def created(self) -> bool:
        """Whether this operation created the index."""
        return self._created
    
    def __repr__(self) -> str:
        """Return string representation."""
        guard = ", created=False" if not self._created else ""
        return (
            f"CreateIndexResult(index_name='{self._index_name}', "
            f"table_name='{self._table_name}', "
            f"column_name='{self._column_name}'{guard})"
        )
    
    def __eq__(self, other) -> bool:
        """Compare CreateIndexResult with another CreateIndexResult or None for backward compatibility."""
        if isinstance(other, CreateIndexResult):
            return (self._index_name == other._index_name and 
                    self._table_name == other._table_name and 
                    self._column_name == other._column_name and
                    self._created == other._created)
        elif other is None:
            # Backward compatibility
            return False
        return False
    
    def __bool__(self) -> bool:
        """Return True (CREATE INDEX always represents a completed operation)."""
        return True


class DropIndexResult:
    """
    Result object for DROP INDEX operations.
    
    Provides information about the index dropped.
    
    Attributes:
        index_name: Name of the dropped index
        dropped: Whether the index was dropped instead of already being absent
    
    Example:
        result = db.execute("DROP INDEX idx_users_name")
        print(f"Dropped index '{result.index_name}'")
    """
    
    def __init__(self, index_name: str, dropped: bool = True):
        """
        Initialize DropIndexResult.
        
        Args:
            index_name: Name of the dropped index
            dropped: Whether this operation dropped the index
        """
        self._index_name = index_name
        self._dropped = dropped
    
    @property
    def index_name(self) -> str:
        """Name of the dropped index."""
        return self._index_name

    @property
    def dropped(self) -> bool:
        """Whether this operation dropped the index."""
        return self._dropped
    
    def __repr__(self) -> str:
        """Return string representation."""
        guard = ", dropped=False" if not self._dropped else ""
        return f"DropIndexResult(index_name='{self._index_name}'{guard})"
    
    def __eq__(self, other) -> bool:
        """Compare DropIndexResult with another DropIndexResult or None for backward compatibility."""
        if isinstance(other, DropIndexResult):
            return (self._index_name == other._index_name and
                    self._dropped == other._dropped)
        elif other is None:
            # Backward compatibility
            return False
        return False
    
    def __bool__(self) -> bool:
        """Return True (DROP INDEX always represents a completed operation)."""
        return True


class TransactionResult:
    """
    Result object for transaction operations (BEGIN/COMMIT/ROLLBACK).
    
    Provides information about transaction state changes.
    
    Attributes:
        action: The transaction action performed ('begin', 'commit', or 'rollback')
        success: Whether the operation succeeded
        transaction_depth: Current transaction nesting depth after the operation
    
    Example:
        result = db.execute("BEGIN TRANSACTION")
        print(f"Started transaction, depth={result.transaction_depth}")
        
        result = db.execute("COMMIT")
        print(f"Committed transaction, success={result.success}")
    """
    
    def __init__(self, action: str, success: bool, transaction_depth: int):
        """
        Initialize TransactionResult.
        
        Args:
            action: The transaction action ('begin', 'commit', or 'rollback')
            success: Whether the operation succeeded
            transaction_depth: Current transaction nesting depth after the operation
        """
        if action not in ('begin', 'commit', 'rollback'):
            raise ValueError(f"Invalid transaction action: {action}")
        
        self._action = action
        self._success = success
        self._transaction_depth = transaction_depth
    
    @property
    def action(self) -> str:
        """The transaction action performed ('begin', 'commit', or 'rollback')."""
        return self._action
    
    @property
    def success(self) -> bool:
        """Whether the operation succeeded."""
        return self._success
    
    @property
    def transaction_depth(self) -> int:
        """Current transaction nesting depth after the operation."""
        return self._transaction_depth
    
    def __repr__(self) -> str:
        """Return string representation."""
        return f"TransactionResult(action='{self._action}', success={self._success}, transaction_depth={self._transaction_depth})"
    
    def __eq__(self, other) -> bool:
        """Compare TransactionResult with another TransactionResult or None for backward compatibility."""
        if isinstance(other, TransactionResult):
            return (self._action == other._action and 
                    self._success == other._success and 
                    self._transaction_depth == other._transaction_depth)
        elif other is None:
            # Backward compatibility
            return False
        return False
    
    def __bool__(self) -> bool:
        """Return True if operation succeeded."""
        return self._success


ExplainResult: TypeAlias = dict[str, Any]
"""Structured dictionary returned for an EXPLAIN statement."""

ExecutionResult: TypeAlias = Union[
    QueryResult,
    InsertResult,
    UpdateResult,
    DeleteResult,
    CreateTableResult,
    DropTableResult,
    CreateIndexResult,
    DropIndexResult,
    TransactionResult,
    ExplainResult,
]
"""Complete public result union returned by :meth:`Database.execute`."""
