"""
CoreDb - Main Database Class.

This module provides the main Database class which acts as a slim orchestrator,
delegating to specialized managers and executors for different operations.
"""

import logging
from typing import Any, Dict, List, Optional, Tuple, Union

from coredb.exceptions import InvalidSQLStatementError, SQLParserError
from coredb.executors import DDLExecutor, DMLExecutor, QueryExecutor
from coredb.indexes import IndexManager
from coredb.result import (QueryResult, InsertResult, UpdateResult, DeleteResult,
                          CreateTableResult, DropTableResult, CreateIndexResult, DropIndexResult,
                          TransactionResult)
from coredb.query_objects import (BeginTransactionQuery, CommitTransactionQuery,
                                  CreateIndexQuery, CreateTableQuery, DeleteQuery,
                                  DropIndexQuery, DropTableQuery, InsertQuery,
                                  RollbackTransactionQuery, SelectQuery, UpdateQuery)
from coredb.sql_parser import SQLParser
from coredb.storage import StorageEngine
from coredb.transactions import TransactionManager
from coredb.validation import ConstraintValidator, TypeSystem, SchemaValidator
from coredb.where_clause import WhereClauseEvaluator

logger = logging.getLogger(__name__)


class Database:
    """
    Main database class - orchestrates all database operations.
    
    Delegates to specialized components:
    - StorageEngine: Persistence and file I/O
    - TransactionManager: Transaction lifecycle
    - IndexManager: Index creation and management
    - TypeSystem: Type casting and validation
    - ConstraintValidator: Constraint validation
    - DDLExecutor: CREATE/DROP TABLE operations
    - DMLExecutor: INSERT/UPDATE/DELETE operations
    - QueryExecutor: SELECT queries with joins
    """
    
    def __init__(
        self, 
        filename: str, 
        log_values: bool = False,
        lock_timeout: float = 30.0,
        use_locking: bool = True,
        enable_backups: bool = True,
        backup_retention: int = 5,
        enable_checksums: bool = True,
        auto_recover: bool = True
    ):
        """
        Initialize database with all components.
        
        Args:
            filename: Path to database file
            log_values: Whether to log values during insert operations
            lock_timeout: Maximum time to wait for file lock in seconds (default 30.0)
            use_locking: Whether to use file locking for concurrent access protection (default True)
            enable_backups: Create backups before writes (default True)
            backup_retention: Number of backups to keep (default 5)
            enable_checksums: Add/verify checksums for integrity (default True)
            auto_recover: Attempt auto-recovery on corruption detection (default True)
        """
        logger.debug(f"Initializing database with file {filename}")
        
        # Core components
        self.storage = StorageEngine(
            filename, 
            lock_timeout=lock_timeout, 
            use_locking=use_locking,
            enable_backups=enable_backups,
            backup_retention=backup_retention,
            enable_checksums=enable_checksums,
            auto_recover=auto_recover
        )
        self.storage.load()
        
        self.transactions = TransactionManager(self.storage)
        self.index_manager = IndexManager(self.storage, self.transactions)
        self.type_system = TypeSystem()
        self.constraint_validator = ConstraintValidator(self.type_system)
        self.schema_validator = SchemaValidator(self.transactions.get_current_state)
        
        # Executors
        self.ddl_executor = DDLExecutor(
            self.storage, self.transactions, self.index_manager
        )
        
        self.dml_executor = DMLExecutor(
            self.storage, self.transactions, self.index_manager,
            self.type_system, self.constraint_validator, 
            WhereClauseEvaluator, log_values=log_values
        )
        
        self.query_executor = QueryExecutor(
            self.storage, self.transactions, self.type_system, 
            WhereClauseEvaluator
        )
        
        # SQL Parser
        self.parser = SQLParser()
    
    # Public API - Property accessors
    
    def tables(self) -> List[str]:
        """Get list of all table names."""
        current_state = self.transactions.get_current_state()
        return list(current_state['tables'].keys())
    
    def indexes(self, table_name: str) -> List[str]:
        """Get list of indexes for a specific table."""
        current_state = self.transactions.get_current_state()
        return list(current_state.get('indexes', {}).get(table_name, {}).keys())
    
    def index_names(self) -> List[str]:
        """Get list of all index names."""
        current_state = self.transactions.get_current_state()
        return list(current_state.get('index_names', {}).keys())
    
    def primary_key(self, table_name: str) -> Optional[str]:
        """Get primary key column for a specific table."""
        current_state = self.transactions.get_current_state()
        return current_state.get('primary_keys', {}).get(table_name)
    
    # Main execution interface
    
    def execute(self, query: str) -> Any:
        """
        Parse and execute a SQL query.
        
        Args:
            query: SQL query string
            
        Returns:
            Query result (varies by operation type)
            
        Raises:
            InvalidSQLStatementError: If query is invalid or unsupported
        """
        logger.debug(f"Executing SQL query: {query}")
        
        try:
            parsed = self.parser.parse(query)
            if not parsed:
                raise InvalidSQLStatementError("Failed to parse SQL query", sql=query)
            
            # Validate schema before execution (improves error messages)
            self.schema_validator.validate_query(parsed, original_sql=query)
            
            # Route to appropriate executor
            if isinstance(parsed, SelectQuery):
                return self.query_executor.select(
                    parsed.table, parsed.columns, parsed.join_type, parsed.join_table,
                    parsed.join_condition, parsed.where_clause, parsed.order_by,
                    parsed.order_direction, parsed.limit, parsed.offset
                )
            
            elif isinstance(parsed, InsertQuery):
                return self.dml_executor.insert(parsed.table, parsed.columns, parsed.values)
            
            elif isinstance(parsed, UpdateQuery):
                return self.dml_executor.update(parsed.table, parsed.set_clause, parsed.where_clause)
            
            elif isinstance(parsed, DeleteQuery):
                return self.dml_executor.delete(parsed.table, parsed.where_clause)
            
            elif isinstance(parsed, CreateTableQuery):
                return self.ddl_executor.create_table(parsed.table, parsed.columns)
            
            elif isinstance(parsed, CreateIndexQuery):
                current_state = self.transactions.get_current_state()
                result = self.index_manager.create_index(
                    parsed.table, parsed.column, current_state, parsed.index
                )
                if not self.transactions.is_in_transaction():
                    self.storage.save()
                return result
            
            elif isinstance(parsed, DropTableQuery):
                return self.ddl_executor.drop_table(parsed.table)
            
            elif isinstance(parsed, DropIndexQuery):
                current_state = self.transactions.get_current_state()
                result = self.index_manager.drop_index(parsed.index, current_state)
                if not self.transactions.is_in_transaction():
                    self.storage.save()
                return result
            
            elif isinstance(parsed, BeginTransactionQuery):
                return self.transactions.begin_transaction()
            
            elif isinstance(parsed, CommitTransactionQuery):
                return self.transactions.commit_transaction()
            
            elif isinstance(parsed, RollbackTransactionQuery):
                return self.transactions.rollback_transaction()
            
            else:
                raise InvalidSQLStatementError("Unsupported SQL command", sql=query)
                
        except SQLParserError as e:
            # Re-raise with SQL context if not already present
            if e.sql is None:
                raise e.with_sql(query)
            raise
    
    # Direct API methods for backward compatibility and convenience
    
    def begin_transaction(self) -> TransactionResult:
        """Start a new transaction."""
        return self.transactions.begin_transaction()
    
    def commit_transaction(self) -> TransactionResult:
        """Commit the current transaction."""
        return self.transactions.commit_transaction()
    
    def rollback_transaction(self) -> TransactionResult:
        """Rollback the current transaction."""
        return self.transactions.rollback_transaction()
    
    def create_table(self, table: str, columns: List) -> CreateTableResult:
        """Create a new table."""
        return self.ddl_executor.create_table(table, columns)
    
    def create_primary_key(self, table_name: str, column_name: str):
        """Create a primary key on a table column."""
        current_state = self.transactions.get_current_state()
        self.index_manager.create_primary_key(table_name, column_name, current_state)
        if not self.transactions.is_in_transaction():
            self.storage.save()
    
    def create_index(self, table_name: str, column_name: str, index_name: Optional[str] = None) -> CreateIndexResult:
        """Create an index on a table column."""
        current_state = self.transactions.get_current_state()
        result = self.index_manager.create_index(table_name, column_name, current_state, index_name)
        if not self.transactions.is_in_transaction():
            self.storage.save()
        return result
    
    def insert(self, table: str, columns: List, values: List):
        """Insert rows into a table."""
        return self.dml_executor.insert(table, columns, values)
    
    def insert_row(self, table: str, columns: List = None, values: List = [], save: bool = True):
        """Insert a single row into a table."""
        return self.dml_executor.insert_row(table, columns, values, save)
    
    def select(self, table: str, columns: List, join_type: Optional[str] = None,
              join_table: Optional[str] = None, join_condition: Optional[str] = None,
              where: Optional[str] = None, order_by: Optional[str] = None,
              order_direction: str = 'ASC', limit: Optional[int] = None,
              offset: Optional[int] = None) -> QueryResult:
        """Execute a SELECT query."""
        return self.query_executor.select(
            table, columns, join_type, join_table, join_condition,
            where, order_by, order_direction, limit, offset
        )
    
    def update(self, table: str, set_clause: Dict, where_clause: Optional[str] = None):
        """Update rows in a table."""
        return self.dml_executor.update(table, set_clause, where_clause)
    
    def delete(self, table: str, where_clause: str):
        """Delete rows from a table."""
        return self.dml_executor.delete(table, where_clause)
    
    def drop_table(self, table: str, _=None) -> DropTableResult:
        """Drop a table."""
        return self.ddl_executor.drop_table(table)
    
    def drop_index(self, index_name: str) -> DropIndexResult:
        """Drop an index."""
        current_state = self.transactions.get_current_state()
        result = self.index_manager.drop_index(index_name, current_state)
        if not self.transactions.is_in_transaction():
            self.storage.save()
        return result
