"""
CoreDb - Main Database Class.

This module provides the main Database class which acts as a slim orchestrator,
delegating to specialized managers and executors for different operations.
"""

import logging
import time
import weakref
from collections.abc import Sequence
from contextlib import contextmanager
from functools import wraps
from typing import Any, Dict, Iterator, List, Optional, Union

from coredb.config import (
    CoreDbConfig,
    DEFAULT_CONFIG,
)
from coredb.exceptions import (ActiveTransactionError, InvalidSQLStatementError,
                               TransactionScopeError)
from coredb.executors import DDLExecutor, DMLExecutor, QueryExecutor
from coredb.indexes import IndexManager
from coredb.query_cache import QueryPlanCache
from coredb.query_planner import QueryPlanner
from coredb.result import (QueryResult, DeleteResult,
                          CreateTableResult, DropTableResult, CreateIndexResult, DropIndexResult,
                          TransactionResult, ExecutionResult, ExplainResult)
from coredb.query_objects import (BeginTransactionQuery, CommitTransactionQuery,
                                  CreateIndexQuery, CreateTableQuery, DeleteQuery,
                                  DropIndexQuery, DropTableQuery, ExplainQuery,
                                  InsertQuery,
                                  RollbackTransactionQuery, SelectQuery, UpdateQuery)
from coredb.query_plan import SelectPlan, InsertPlan, UpdatePlan, DeletePlan
from coredb.sql_ast import ScalarValue
from coredb.sql_binder import SQLBinder
from coredb.sql_diagnostics import sql_fingerprint
from coredb.sql_parser import SQLParser
from coredb.storage import StorageEngine
from coredb.transactions import TransactionManager
from coredb.validation import ConstraintValidator, TypeSystem, SchemaValidator
from coredb.where_clause import WhereClauseEvaluator

logger = logging.getLogger(__name__)


def _database_operation(method):
    """Run a public operation against one exclusively locked generation."""
    @wraps(method)
    def serialized(self, *args, **kwargs):
        with self.transactions.operation() as refreshed:
            if refreshed:
                self.query_cache.invalidate_all()
            return method(self, *args, **kwargs)
    return serialized


class Database:
    """
    Main database class - orchestrates all database operations.
    
    Delegates to specialized components:
    - StorageEngine: Persistence and file I/O
    - TransactionManager: Transaction lifecycle
    - IndexManager: Index creation and management
    - TypeSystem: Type casting and validation
    - ConstraintValidator: Constraint validation
    - QueryPlanner: Query optimization and plan generation
    - QueryPlanCache: LRU cache for query plans
    - DDLExecutor: CREATE/DROP TABLE operations
    - DMLExecutor: INSERT/UPDATE/DELETE operations
    - QueryExecutor: SELECT queries with joins
    """
    
    def __init__(
        self, 
        filename: str, 
        log_values: bool = False,
        lock_timeout: Optional[float] = None,
        use_locking: Optional[bool] = None,
        enable_backups: Optional[bool] = None,
        backup_retention: Optional[int] = None,
        enable_checksums: Optional[bool] = None,
        auto_recover: Optional[bool] = None,
        query_cache_size: Optional[int] = None,
        dml_max_batch_size: Optional[int] = None,
        max_database_size_bytes: Optional[int] = None,
        max_total_rows: Optional[int] = None,
        max_join_rows: Optional[int] = None,
        config: Optional[Union[CoreDbConfig, Dict[str, Any], str]] = None,
    ):
        """
        Initialize database with all components.
        
        Args:
            filename: Path to database file
            log_values: Whether to include SQL text and DML values in logs
            lock_timeout: Maximum time to wait for file lock in seconds (default 30.0)
            use_locking: Whether to use file locking for concurrent access protection (default True)
            enable_backups: Create backups before writes (default True)
            backup_retention: Number of backups to keep (default 5)
            enable_checksums: Add/verify checksums for integrity (default True)
            auto_recover: Attempt auto-recovery on corruption detection (default True)
            query_cache_size: Maximum number of query plans to cache (default 256)
            dml_max_batch_size: Maximum rows allowed for batch INSERT (default 4000)
            max_database_size_bytes: Maximum persisted file size (default 256 MiB)
            max_total_rows: Maximum rows across all persisted tables (default 1,000,000)
            max_join_rows: Maximum rows in a materialized join intermediate
                (default 100,000)
            config: Optional config source (CoreDbConfig, dict, or JSON file path)
        """
        logger.debug(f"Initializing database with file {filename}")

        # Resolve effective configuration: defaults < config source < explicit kwargs.
        if isinstance(config, str):
            base_config = CoreDbConfig.from_file(config)
        elif isinstance(config, dict):
            base_config = CoreDbConfig.from_dict(config)
        elif isinstance(config, CoreDbConfig):
            base_config = config
        elif config is None:
            base_config = DEFAULT_CONFIG
        else:
            raise TypeError(
                "config must be a CoreDbConfig, dictionary, JSON file path, or None"
            )

        resolved_lock_timeout = lock_timeout if lock_timeout is not None else base_config.lock_timeout
        resolved_use_locking = use_locking if use_locking is not None else base_config.use_locking
        resolved_enable_backups = (
            enable_backups if enable_backups is not None else base_config.enable_backups
        )
        resolved_backup_retention = (
            backup_retention if backup_retention is not None else base_config.backup_retention
        )
        resolved_enable_checksums = (
            enable_checksums if enable_checksums is not None else base_config.enable_checksums
        )
        resolved_auto_recover = auto_recover if auto_recover is not None else base_config.auto_recover
        resolved_query_cache_size = (
            query_cache_size if query_cache_size is not None else base_config.query_cache_size
        )
        resolved_dml_max_batch_size = (
            dml_max_batch_size
            if dml_max_batch_size is not None
            else base_config.dml_max_batch_size
        )
        resolved_max_database_size_bytes = (
            max_database_size_bytes
            if max_database_size_bytes is not None
            else base_config.max_database_size_bytes
        )
        resolved_max_total_rows = (
            max_total_rows
            if max_total_rows is not None
            else base_config.max_total_rows
        )
        resolved_max_join_rows = (
            max_join_rows
            if max_join_rows is not None
            else base_config.max_join_rows
        )
        effective_config = CoreDbConfig(
            lock_timeout=resolved_lock_timeout,
            use_locking=resolved_use_locking,
            enable_backups=resolved_enable_backups,
            backup_retention=resolved_backup_retention,
            enable_checksums=resolved_enable_checksums,
            auto_recover=resolved_auto_recover,
            query_cache_size=resolved_query_cache_size,
            dml_max_batch_size=resolved_dml_max_batch_size,
            max_database_size_bytes=resolved_max_database_size_bytes,
            max_total_rows=resolved_max_total_rows,
            max_join_rows=resolved_max_join_rows,
        )
        if type(log_values) is not bool:
            raise ValueError("log_values must be a boolean")
        self.log_values = log_values
        
        # Core components
        self.storage = StorageEngine(
            filename, 
            lock_timeout=effective_config.lock_timeout,
            use_locking=effective_config.use_locking,
            enable_backups=effective_config.enable_backups,
            backup_retention=effective_config.backup_retention,
            enable_checksums=effective_config.enable_checksums,
            auto_recover=effective_config.auto_recover,
            max_database_size_bytes=effective_config.max_database_size_bytes,
            max_total_rows=effective_config.max_total_rows,
        )
        self.storage.load()
        
        self.transactions = TransactionManager(self.storage)
        self._managed_scopes = []
        self.index_manager = IndexManager(self.storage, self.transactions)
        self.type_system = TypeSystem()
        self.constraint_validator = ConstraintValidator(self.type_system)
        self.schema_validator = SchemaValidator(self.transactions._get_current_state)
        
        # SQL Parser
        self.parser = SQLParser()
        self.binder = SQLBinder()
        
        # Query optimization components
        self.query_planner = QueryPlanner(self.type_system, self.index_manager)
        self.query_cache = QueryPlanCache(max_size=effective_config.query_cache_size)
        
        # Executors
        self.ddl_executor = DDLExecutor(
            self.storage, self.transactions, self.index_manager
        )
        
        self.dml_executor = DMLExecutor(
            self.storage, self.transactions, self.index_manager,
            self.type_system, self.constraint_validator, 
            WhereClauseEvaluator,
            max_batch_size=effective_config.dml_max_batch_size,
            log_values=log_values,
        )
        
        self.query_executor = QueryExecutor(
            self.storage, self.transactions, self.type_system,
            WhereClauseEvaluator,
            max_join_rows=effective_config.max_join_rows,
        )

        self._lifecycle_finalizer = weakref.finalize(
            self,
            self._warn_abandoned_transaction,
            self.transactions,
            self.storage.filename,
        )
    
    # Public API - Property accessors
    
    @_database_operation
    def tables(self) -> List[str]:
        """Get list of all table names."""
        current_state = self.transactions._get_current_state()
        return list(current_state['tables'].keys())
    
    @_database_operation
    def indexes(self, table_name: str) -> List[str]:
        """Get list of indexes for a specific table."""
        current_state = self.transactions._get_current_state()
        return list(current_state.get('indexes', {}).get(table_name, {}).keys())
    
    @_database_operation
    def index_names(self) -> List[str]:
        """Get list of all index names."""
        current_state = self.transactions._get_current_state()
        return list(current_state.get('index_names', {}).keys())
    
    @_database_operation
    def primary_key(self, table_name: str) -> Optional[str]:
        """Get primary key column for a specific table."""
        current_state = self.transactions._get_current_state()
        return current_state.get('primary_keys', {}).get(table_name)
    
    # Main execution interface
    
    @_database_operation
    def execute(
        self,
        query: str,
        params: Sequence[ScalarValue] = (),
    ) -> ExecutionResult:
        """
        Parse and execute a SQL query.
        
        Args:
            query: SQL query string
            params: Scalar values bound to positional placeholders
            
        Returns:
            A typed result object for the operation, or an ExplainResult for
            EXPLAIN statements.
            
        Raises:
            InvalidSQLStatementError: If query is invalid or unsupported
        """
        self.transactions.assert_usable()
        start_time = time.perf_counter()
        parsed = None
        
        try:
            parsed = self.parser.parse(query)
            if not parsed:
                raise InvalidSQLStatementError("Failed to parse SQL query")

            unbound = parsed
            parsed = self.binder.bind(unbound, params)
            
            # Validate schema before execution (improves error messages)
            self.schema_validator.validate_query(parsed)
            
            # Check if query can use cached plan
            use_plan_cache = isinstance(parsed, (SelectQuery, InsertQuery, UpdateQuery, DeleteQuery))
            plan = None
            
            if use_plan_cache:
                # Try to get cached plan
                plan = self.query_cache.get(query)
                if plan is None:
                    # Generate new plan
                    schema_state = self.transactions._get_current_state()
                    plan = self.query_planner.plan(unbound, schema_state)
                    self.query_cache.put(query, plan)
                    logger.debug(
                        "Generated and cached query plan [fingerprint=%s]",
                        sql_fingerprint(query),
                    )
            
            # Route to appropriate executor
            if isinstance(parsed, SelectQuery):
                result = self.query_executor.select(
                    parsed.table, parsed.columns, parsed.join_type, parsed.join_table,
                    parsed.join_condition, parsed.where_clause, parsed.order_by,
                    parsed.order_direction, parsed.limit, parsed.offset, plan=plan,
                    where_ast=parsed.where_ast,
                )
            
            elif isinstance(parsed, InsertQuery):
                result = self.dml_executor.insert(
                    parsed.table,
                    parsed.columns,
                    parsed.execution_values(),
                    plan=plan,
                )
            
            elif isinstance(parsed, UpdateQuery):
                result = self.dml_executor.update(
                    parsed.table,
                    parsed.execution_set_clause(),
                    parsed.where_clause,
                    plan=plan,
                    where_ast=parsed.where_ast,
                )
            
            elif isinstance(parsed, DeleteQuery):
                result = self.dml_executor.delete(
                    parsed.table,
                    parsed.where_clause,
                    plan=plan,
                    where_ast=parsed.where_ast,
                )
            
            elif isinstance(parsed, CreateTableQuery):
                result = self.ddl_executor.create_table(
                    parsed.table,
                    parsed.columns,
                    if_not_exists=parsed.if_not_exists,
                )
                if result.created:
                    self.query_cache.invalidate_all()
            
            elif isinstance(parsed, CreateIndexQuery):
                result = self.create_index(
                    parsed.table,
                    parsed.column,
                    parsed.index,
                    if_not_exists=parsed.if_not_exists,
                )
            
            elif isinstance(parsed, DropTableQuery):
                result = self.ddl_executor.drop_table(
                    parsed.table,
                    if_exists=parsed.if_exists,
                )
                if result.dropped:
                    self.query_cache.invalidate_all()
            
            elif isinstance(parsed, DropIndexQuery):
                result = self._drop_index(
                    parsed.index,
                    expected_table_name=parsed.table,
                    if_exists=parsed.if_exists,
                )
            
            elif isinstance(parsed, BeginTransactionQuery):
                result = self.begin_transaction()
            
            elif isinstance(parsed, CommitTransactionQuery):
                result = self.commit_transaction()
            
            elif isinstance(parsed, RollbackTransactionQuery):
                result = self.rollback_transaction()
            
            elif isinstance(parsed, ExplainQuery):
                result = self._explain_query(parsed)
            
            else:
                raise InvalidSQLStatementError("Unsupported SQL command")

            self._log_query_execution(query, parsed, start_time, success=True)
            return result
                
        except Exception as exc:
            self._log_query_execution(
                query, parsed, start_time, success=False, error=exc
            )
            raise

    def _log_query_execution(
        self,
        query: str,
        parsed_query: Optional[Any],
        start_time: float,
        success: bool,
        error: Optional[Exception] = None,
    ) -> None:
        """Emit a structured debug log entry with query execution timing."""
        duration_ms = (time.perf_counter() - start_time) * 1000
        operation = self._get_query_operation(query, parsed_query)
        status = 'success' if success else 'error'
        fingerprint = sql_fingerprint(query)
        query_preview = self._query_preview(query) if self.log_values else None

        logger.debug(
            "SQL query completed [status=%s operation=%s duration_ms=%.3f "
            "fingerprint=%s]",
            status,
            operation,
            duration_ms,
            fingerprint,
            extra={
                'query_status': status,
                'query_operation': operation,
                'query_duration_ms': duration_ms,
                'query_fingerprint': fingerprint,
                'query_preview': query_preview,
                'query_in_transaction': self.transactions.is_in_transaction(),
                'query_error_type': type(error).__name__ if error else None,
            },
        )

    def _get_query_operation(self, query: str, parsed_query: Optional[Any]) -> str:
        """Return the SQL operation name for logging."""
        if parsed_query is not None:
            return type(parsed_query).__name__.removesuffix('Query').upper()

        normalized = query.strip().split(None, 1)
        if normalized:
            return normalized[0].upper()
        return 'UNKNOWN'

    def _query_preview(self, query: str, limit: int = 120) -> str:
        """Return a normalized single-line query preview for logging."""
        normalized = ' '.join(query.split())
        if len(normalized) <= limit:
            return normalized
        return f"{normalized[:limit - 3]}..."
    
    # Direct API methods for backward compatibility and convenience
    
    @_database_operation
    def begin_transaction(self) -> TransactionResult:
        """Start a new transaction."""
        self._assert_manual_control("begin")
        return self.transactions.begin_transaction()
    
    def commit_transaction(self) -> TransactionResult:
        """Commit the current transaction."""
        self._assert_manual_control("commit")
        return self.transactions.commit_transaction()
    
    def rollback_transaction(self) -> TransactionResult:
        """Rollback the current transaction."""
        self._assert_manual_control("rollback")
        result = self.transactions.rollback_transaction()
        self.query_cache.clear(reset_stats=False)
        return result

    def close(self) -> None:
        """Verify that this handle has no transaction pending.

        CoreDb does not keep a persistent connection or file handle open, so a
        successfully closed handle remains reusable unless a commit outcome
        is uncertain. This method is a lifecycle safety check and never commits
        or rolls back implicitly.
        """
        self.transactions.assert_owner()
        transaction_depth = self.transactions.transaction_depth()
        if transaction_depth:
            raise ActiveTransactionError(transaction_depth)

    @staticmethod
    def _warn_abandoned_transaction(transactions, filename: str) -> None:
        """Warn when finalization would silently discard a transaction."""
        try:
            transaction_depth = len(
                getattr(transactions, "_transaction_stack", ())
            )
            if transaction_depth:
                import warnings

                warnings.warn(
                    "Database handle for "
                    f"{filename} was abandoned with {transaction_depth} active "
                    "transaction layer(s); uncommitted changes were discarded.",
                    ResourceWarning,
                    stacklevel=2,
                )
        except Exception:
            # Finalizers must remain safe during partial initialization and
            # interpreter shutdown, including warning filters set to errors.
            pass
        finally:
            transactions.abandon()

    def _assert_manual_control(self, action: str) -> None:
        self.transactions.assert_owner()
        if self._managed_scopes:
            raise TransactionScopeError(action, self.transactions.transaction_depth())

    @_database_operation
    def _begin_managed_scope(self):
        self.transactions.begin_transaction()
        scope = self.transactions._transaction_stack[-1]
        try:
            self._managed_scopes.append(scope)
        except BaseException:
            self.transactions.rollback_transaction()
            raise
        return scope

    def _rollback_managed_scope(self, scope, starting_depth: int) -> None:
        stack = self.transactions._transaction_stack
        if len(stack) > starting_depth and stack[starting_depth] is scope:
            while self.transactions.transaction_depth() > starting_depth:
                self.transactions.rollback_transaction()
        self.query_cache.clear(reset_stats=False)

    @contextmanager
    def transaction(self) -> Iterator["Database"]:
        """Commit this managed layer or roll it back on body failure.

        Manual transaction controls are rejected inside managed scopes.
        Failure before file replacement leaves the outer transaction available
        for manual retry or rollback after the context exits.
        """
        self.transactions.assert_owner()
        starting_depth = self.transactions.transaction_depth()
        scope = self._begin_managed_scope()
        try:
            try:
                yield self
            except BaseException:
                self._rollback_managed_scope(scope, starting_depth)
                raise
            else:
                stack = self.transactions._transaction_stack
                if len(stack) != starting_depth + 1 or stack[starting_depth] is not scope:
                    error = TransactionScopeError("exit", len(stack))
                    self._rollback_managed_scope(scope, starting_depth)
                    raise error
                self.transactions.commit_transaction()
        finally:
            for index in range(len(self._managed_scopes) - 1, -1, -1):
                if self._managed_scopes[index] is scope:
                    del self._managed_scopes[index]
                    break

    @_database_operation
    def create_table(
        self,
        table: str,
        columns: List,
        if_not_exists: bool = False,
    ) -> CreateTableResult:
        """Create a new table."""
        result = self.ddl_executor.create_table(
            table,
            columns,
            if_not_exists=if_not_exists,
        )
        if result.created:
            self.query_cache.invalidate_all()
        return result
    
    @_database_operation
    def create_primary_key(self, table_name: str, column_name: str):
        """Create a primary key on a table column."""
        with self.transactions.statement_transaction():
            current_state = self.transactions._get_current_state()
            self.index_manager.create_primary_key(table_name, column_name, current_state)
        self.query_cache.invalidate_all()
    
    @_database_operation
    def create_index(
        self,
        table_name: str,
        column_name: str,
        index_name: Optional[str] = None,
        if_not_exists: bool = False,
    ) -> CreateIndexResult:
        """Create an index on a table column."""
        resolved_name = index_name or f"{table_name}_{column_name}_idx"
        current_state = self.transactions._get_current_state()
        existing_definition = self.index_manager.get_index_definition(
            resolved_name,
            current_state,
        )
        if (
            if_not_exists
            and existing_definition == (table_name, column_name)
        ):
            return CreateIndexResult(
                index_name=resolved_name,
                table_name=table_name,
                column_name=column_name,
                created=False,
            )

        with self.transactions.statement_transaction():
            current_state = self.transactions._get_current_state()
            result = self.index_manager.create_index(
                table_name, column_name, current_state, resolved_name
            )
        self.query_cache.invalidate_all()
        return result
    
    @_database_operation
    def insert(self, table: str, columns: List, values: List):
        """Insert rows into a table."""
        return self.dml_executor.insert(table, columns, values)
    
    @_database_operation
    def insert_row(
        self,
        table: str,
        columns: Optional[List] = None,
        values: Optional[List] = None,
        save: bool = True,
    ):
        """Insert a single row into a table."""
        return self.dml_executor.insert_row(table, columns, values, save)
    
    @_database_operation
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
    
    @_database_operation
    def update(self, table: str, set_clause: Dict, where_clause: Optional[str] = None):
        """Update rows in a table."""
        return self.dml_executor.update(table, set_clause, where_clause)
    
    @_database_operation
    def delete(
        self,
        table: str,
        where_clause: Optional[str] = None,
    ) -> DeleteResult:
        """Delete matching rows, or every row when no filter is provided."""
        return self.dml_executor.delete(table, where_clause)
    
    @_database_operation
    def drop_table(
        self,
        table: str,
        _=None,
        if_exists: bool = False,
    ) -> DropTableResult:
        """Drop a table."""
        result = self.ddl_executor.drop_table(
            table,
            if_exists=if_exists,
        )
        if result.dropped:
            self.query_cache.invalidate_all()
        return result
    
    @_database_operation
    def drop_index(
        self,
        index_name: str,
        if_exists: bool = False,
    ) -> DropIndexResult:
        """Drop an index."""
        return self._drop_index(index_name, if_exists=if_exists)

    def _drop_index(
        self,
        index_name: str,
        expected_table_name: Optional[str] = None,
        if_exists: bool = False,
    ) -> DropIndexResult:
        current_state = self.transactions._get_current_state()
        if (
            if_exists
            and self.index_manager.get_index_definition(
                index_name,
                current_state,
            ) is None
        ):
            return DropIndexResult(index_name=index_name, dropped=False)

        with self.transactions.statement_transaction():
            current_state = self.transactions._get_current_state()
            result = self.index_manager.drop_index(
                index_name,
                current_state,
                expected_table_name=expected_table_name,
            )
        self.query_cache.invalidate_all()
        return result
    
    # Query Plan and Explain support
    
    @_database_operation
    def explain(self, sql: str) -> ExplainResult:
        """
        Generate and return the execution plan for a SQL query without executing it.
        
        Args:
            sql: SQL query string to explain
            
        Returns:
            Dictionary describing the execution plan
        """
        return self.execute(f"EXPLAIN {sql}")
    
    def _explain_query(self, explain_query: ExplainQuery) -> ExplainResult:
        """
        Generate a human-readable query plan for an EXPLAIN query.
        
        Args:
            explain_query: ExplainQuery wrapping the query to explain
            
        Returns:
            Dictionary with execution plan details
        """
        inner_query = explain_query.explained_query
        
        # Only plannable queries
        if not isinstance(inner_query, (SelectQuery, InsertQuery, UpdateQuery, DeleteQuery)):
            return {
                'type': type(inner_query).__name__,
                'sql': explain_query.sql,
                'plan': 'No execution plan available for this query type'
            }
        
        # Generate plan
        schema_state = self.transactions._get_current_state()
        plan = self.query_planner.plan(inner_query, schema_state)
        
        return self._plan_to_dict(plan, explain_query.sql)
    
    def _plan_to_dict(self, plan, sql: str) -> ExplainResult:
        """Convert a QueryPlan to a readable dictionary."""
        if isinstance(plan, SelectPlan):
            result = {
                'type': 'SelectPlan',
                'sql': sql,
                'table': plan.table,
                'columns': plan.columns,
                'access_method': plan.access_method,
            }
            
            if plan.index_name:
                result['index'] = plan.index_name
                result['index_column'] = plan.index_column
            
            if plan.where_ast:
                result['where_ast'] = self._ast_to_str(plan.where_ast)
                result['estimated_cost'] = 'low' if plan.access_method == 'index_lookup' else 'high'
            else:
                result['estimated_cost'] = 'high'  # full scan
            
            if plan.like_patterns:
                result['pre_compiled_patterns'] = len(plan.like_patterns)
            
            if plan.join_plan:
                join_info = {
                    'type': plan.join_plan.join_type,
                    'table': plan.join_plan.join_table,
                    'strategy': plan.join_plan.strategy,
                    'left_column': plan.join_plan.join_column_left,
                    'right_column': plan.join_plan.join_column_right,
                }
                if plan.join_plan.strategy == 'hash_join':
                    join_info['build_side'] = plan.join_plan.build_side
                if plan.join_plan.strategy == 'index_nested_loop':
                    join_info['index_side'] = plan.join_plan.index_side
                    join_info['index_name'] = plan.join_plan.index_name
                if plan.join_plan.estimated_rows is not None:
                    join_info['estimated_rows'] = plan.join_plan.estimated_rows
                result['join'] = join_info
            
            if plan.order_by:
                result['order_by'] = {'column': plan.order_by, 'direction': plan.order_direction}
            if plan.limit is not None:
                result['limit'] = plan.limit
            if plan.offset is not None:
                result['offset'] = plan.offset
            
            return result
        
        elif isinstance(plan, InsertPlan):
            return {
                'type': 'InsertPlan',
                'sql': sql,
                'table': plan.table,
                'columns': plan.columns,
                'has_primary_key': plan.has_primary_key,
                'unique_columns': plan.unique_columns,
                'column_count': len(plan.column_metadata)
            }
        
        elif isinstance(plan, UpdatePlan):
            result = {
                'type': 'UpdatePlan',
                'sql': sql,
                'table': plan.table,
                'set_columns': list(plan.set_columns.keys()),
                'affected_indexes': plan.affected_indexes
            }
            if plan.where_ast:
                result['where_ast'] = self._ast_to_str(plan.where_ast)
            return result
        
        elif isinstance(plan, DeletePlan):
            result = {
                'type': 'DeletePlan',
                'sql': sql,
                'table': plan.table,
                'affected_indexes': plan.affected_indexes
            }
            if plan.where_ast:
                result['where_ast'] = self._ast_to_str(plan.where_ast)
            return result
        
        return {'type': 'Unknown', 'sql': sql}
    
    def _ast_to_str(self, ast: dict) -> str:
        """Convert a WHERE AST to a human-readable string."""
        if not isinstance(ast, dict) or 'op' not in ast:
            return str(ast)
        
        op = ast['op']
        
        if op in ('AND', 'OR'):
            left = self._ast_to_str(ast['left'])
            right = self._ast_to_str(ast['right'])
            return f"({left} {op} {right})"
        
        if op == 'NOT':
            expr = self._ast_to_str(ast['expr'])
            return f"(NOT {expr})"

        if op in ('IS NULL', 'IS NOT NULL'):
            return f"{ast.get('left', '?')} {op}"

        # Comparison
        return f"{ast.get('left', '?')} {op} {ast.get('right', '?')}"
    
    def format_plan(self, sql: str) -> str:
        """
        Generate a formatted, human-readable query plan for printing.
        
        Args:
            sql: SQL query string to explain
            
        Returns:
            Formatted string representation of the execution plan
            
        Example:
            >>> print(db.format_plan("SELECT * FROM users WHERE id = 1"))
            ╔══════════════════════════════════════════════════
            ║ QUERY PLAN
            ╠══════════════════════════════════════════════════
            ║ SQL: SELECT * FROM users WHERE id = 1
            ║ Type: SelectPlan
            ╠══════════════════════════════════════════════════
            ║ Table: users
            ║ Access Method: index_lookup
            ║ Index: users_id_idx (column: id)
            ║ Estimated Cost: low
            ║ WHERE: id = 1
            ╚══════════════════════════════════════════════════
        """
        plan_dict = self.explain(sql)
        return self._format_plan_dict(plan_dict)
    
    def _format_plan_dict(self, plan: dict) -> str:
        """Format a plan dictionary as a readable string with box drawing."""
        width = 54
        lines = []
        
        lines.append(f"╔{'═' * width}")
        lines.append("║ QUERY PLAN")
        lines.append(f"╠{'═' * width}")
        
        # SQL
        sql = plan.get('sql', '')
        if len(sql) > width - 6:
            sql = sql[:width - 9] + '...'
        lines.append(f"║ SQL: {sql}")
        lines.append(f"║ Type: {plan.get('type', 'Unknown')}")
        
        lines.append(f"╠{'═' * width}")
        
        plan_type = plan.get('type', '')
        
        if plan_type == 'SelectPlan':
            lines.append(f"║ Table: {plan.get('table', '?')}")
            
            cols = plan.get('columns', [])
            if cols and cols != ['*']:
                col_str = ', '.join(cols)
                if len(col_str) > width - 12:
                    col_str = col_str[:width - 15] + '...'
                lines.append(f"║ Columns: {col_str}")
            
            access = plan.get('access_method', 'full_scan')
            lines.append(f"║ Access Method: {access}")
            
            if plan.get('index'):
                lines.append(f"║ Index: {plan['index']} (column: {plan.get('index_column', '?')})")
            
            cost = plan.get('estimated_cost', 'unknown')
            lines.append(f"║ Estimated Cost: {cost}")
            
            if plan.get('where_ast'):
                lines.append(f"║ WHERE: {plan['where_ast']}")
            
            if plan.get('pre_compiled_patterns'):
                lines.append(f"║ Pre-compiled LIKE patterns: {plan['pre_compiled_patterns']}")
            
            if plan.get('join'):
                j = plan['join']
                lines.append(f"╠{'─' * width}")
                lines.append("║ JOIN")
                lines.append(f"║   Type: {j.get('type', '?').upper()}")
                lines.append(f"║   Table: {j.get('table', '?')}")
                lines.append(f"║   Strategy: {j.get('strategy', '?')}")
                if j.get('left_column'):
                    lines.append(f"║   Condition: {j.get('left_column', '?')} = {j.get('right_column', '?')}")
                if j.get('strategy') == 'hash_join':
                    lines.append(f"║   Build Side: {j.get('build_side', '?')}")
                if j.get('strategy') == 'index_nested_loop':
                    lines.append(f"║   Index: {j.get('index_name', '?')} (on {j.get('index_side', '?')} table)")
                if j.get('strategy') == 'sort_merge_join':
                    lines.append("║   Algorithm: Sort both sides, then linear merge")
                if j.get('estimated_rows') is not None:
                    lines.append(f"║   Estimated Rows: {j['estimated_rows']}")
            
            if plan.get('order_by'):
                ob = plan['order_by']
                lines.append(f"║ Order By: {ob['column']} {ob['direction']}")
            if plan.get('limit') is not None:
                lines.append(f"║ Limit: {plan['limit']}")
            if plan.get('offset') is not None:
                lines.append(f"║ Offset: {plan['offset']}")
        
        elif plan_type == 'InsertPlan':
            lines.append(f"║ Table: {plan.get('table', '?')}")
            lines.append(f"║ Columns: {plan.get('column_count', 0)}")
            lines.append(f"║ Has Primary Key: {plan.get('has_primary_key', False)}")
            if plan.get('unique_columns'):
                lines.append(f"║ Unique Columns: {', '.join(plan['unique_columns'])}")
        
        elif plan_type == 'UpdatePlan':
            lines.append(f"║ Table: {plan.get('table', '?')}")
            lines.append(f"║ SET Columns: {', '.join(plan.get('set_columns', []))}")
            if plan.get('where_ast'):
                lines.append(f"║ WHERE: {plan['where_ast']}")
            if plan.get('affected_indexes'):
                lines.append(f"║ Affected Indexes: {', '.join(plan['affected_indexes'])}")
        
        elif plan_type == 'DeletePlan':
            lines.append(f"║ Table: {plan.get('table', '?')}")
            if plan.get('where_ast'):
                lines.append(f"║ WHERE: {plan['where_ast']}")
            if plan.get('affected_indexes'):
                lines.append(f"║ Affected Indexes: {', '.join(plan['affected_indexes'])}")
        
        else:
            # DDL or unknown
            if plan.get('plan'):
                lines.append(f"║ {plan['plan']}")
        
        lines.append(f"╚{'═' * width}")
        return '\n'.join(lines)
