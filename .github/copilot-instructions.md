# CoreDb AI Coding Agent Instructions

## Project Overview
CoreDb is an educational in-memory SQL database implemented in Python with MessagePack persistence. It implements core RDBMS features: tables, indexes, transactions, joins, and constraints.

## Architecture

### Modular Design (Refactored January 2026)
CoreDb now follows a clean separation of concerns with specialized modules:

1. **SQL Parser** ([coredb/sql_parser.py](coredb/sql_parser.py)) - Converts SQL strings to Query objects
2. **Query Objects** ([coredb/query_objects.py](coredb/query_objects.py)) - Typed representations of SQL commands
3. **WHERE Clause Evaluator** ([coredb/where_clause.py](coredb/where_clause.py)) - Robust WHERE clause parsing and evaluation
4. **Database Orchestrator** ([coredb/database.py](coredb/database.py)) - Slim coordinator delegating to specialized components
5. **Specialized Components**:
   - **Storage Engine** ([coredb/storage/](coredb/storage/)) - MessagePack persistence and file I/O
   - **Transaction Manager** ([coredb/transactions/](coredb/transactions/)) - Transaction lifecycle and isolation
   - **Index Manager** ([coredb/indexes/](coredb/indexes/)) - Index creation, updates, and lookups
   - **Type System** ([coredb/validation/type_system.py](coredb/validation/type_system.py)) - Type casting and conversion
   - **Constraint Validator** ([coredb/validation/constraints.py](coredb/validation/constraints.py)) - NOT NULL, UNIQUE, PRIMARY KEY validation
   - **Executors** ([coredb/executors/](coredb/executors/)) - DDL, DML, and Query execution
   - **Exceptions** ([coredb/exceptions.py](coredb/exceptions.py)) - Centralized exception classes

### Data Flow
```
SQL string → SQLParser.parse() → Query object → Database.execute() → Executor → Result
                                                      ↓
                                     StorageEngine ← TransactionManager → Current State
                                           ↓
                                     IndexManager, TypeSystem, Constraints
```

### Component Responsibilities

#### Database (Orchestrator)
- **File**: [coredb/database.py](coredb/database.py) (~230 lines)
- **Role**: Main entry point, delegates to specialized components
- **Key Methods**: `execute()`, `tables()`, `indexes()`, `primary_key()`
- **Pattern**: Composition-based - initializes and coordinates all managers/executors

#### Storage Engine  
- **File**: [coredb/storage/storage_engine.py](coredb/storage/storage_engine.py)
- **Role**: Persistence layer for database state
- **Key Methods**: `load()`, `save()`, `get_state()`, `set_state()`
- **Format**: MessagePack binary serialization

#### Transaction Manager
- **File**: [coredb/transactions/transaction_manager.py](coredb/transactions/transaction_manager.py)
- **Role**: Manages transaction lifecycle with True Lazy Copy-On-Write
- **Key Methods**: `begin_transaction()`, `commit_transaction()`, `rollback_transaction()`, `get_current_state()`, `get_table_for_write()`, `get_indexes_for_write()`
- **Pattern**: Stack-based nested transactions. READ operations return zero-copy references via `LazyTablesDict`/`LazyIndexesDict` proxies. WRITE operations deep-copy only the specific table being mutated via `get_table_for_write()`.
- **Lazy State**: [coredb/transactions/lazy_state.py](coredb/transactions/lazy_state.py) — `LazyTablesDict` and `LazyIndexesDict` proxy classes

#### Index Manager
- **File**: [coredb/indexes/index_manager.py](coredb/indexes/index_manager.py)
- **Role**: Index creation, updates, and primary key management
- **Key Methods**: `create_index()`, `create_primary_key()`, `drop_index()`, `update_index()`
- **Structure**: Hash-based indexes mapping values to row indices

#### Type System
- **File**: [coredb/validation/type_system.py](coredb/validation/type_system.py)
- **Role**: Centralized type casting and conversion
- **Key Methods**: `cast_value()`, `get_column_metadata()`
- **Supported Types**: int, float, str, bool with NULL handling

#### Constraint Validator
- **File**: [coredb/validation/constraints.py](coredb/validation/constraints.py)
- **Role**: Validates NOT NULL, UNIQUE, and PRIMARY KEY constraints
- **Key Methods**: `validate_constraints()`, `validate_primary_key()`
- **Integration**: Works with TypeSystem for type-aware validation

#### Executors
- **Base**: [coredb/executors/base_executor.py](coredb/executors/base_executor.py)
- **DDL Executor**: [coredb/executors/ddl_executor.py](coredb/executors/ddl_executor.py) - CREATE/DROP TABLE
- **DML Executor**: [coredb/executors/dml_executor.py](coredb/executors/dml_executor.py) - INSERT/UPDATE/DELETE
- **Query Executor**: [coredb/executors/query_executor.py](coredb/executors/query_executor.py) - SELECT with JOINs
- **Pattern**: Each executor focuses on specific SQL operation types

### Storage Model
- **In-memory**: Dictionary-based tables with rows stored as dicts
- **Persistence**: MessagePack serialization (switched from JSON for performance)
- **State structure**: `{tables: {...}, indexes: {...}, index_names: {...}, primary_keys: {...}}`
- **Indexes**: Hash-based lookups mapping values to row indices

## Critical Patterns

### Transaction Implementation
- Uses **True Lazy Copy-On-Write** managed by TransactionManager
- Stack-based: `transaction_stack` is a list of modification dictionaries
- READ operations get zero-copy references via `LazyTablesDict` / `LazyIndexesDict` proxies
- WRITE operations deep-copy only the specific table being mutated via `get_table_for_write()`
- Nested transactions merge up on commit, discard on rollback
- **Only commit** to outermost transaction triggers `storage.save()`

Example pattern for READ (SELECT):
```python
current_state = self.get_current_state()
# current_state['tables'][table] returns reference — no copy
rows = current_state['tables'][table]['rows']
```

Example pattern for WRITE (INSERT/UPDATE/DELETE):
```python
current_state = self.get_current_state()
# Validate against read references first...
# Then get a writable deep-copy for the specific table:
writable_table = self.get_table_for_write(table)
writable_table['rows'].append(new_row)
# For index updates:
writable_indexes = self.get_indexes_for_write(table)
```

### Index Management
- **Primary keys**: Automatically maintain sorted order via `IndexManager.create_primary_key()`
- **Regular indexes**: Hash maps in `indexes[table][column][value] = [row_indices]`
- **Unique constraints**: Special indexes enforced during insert via ConstraintValidator
- Indexes require manual rebuilding after updates (see `IndexManager.update_index()`)

### Query Parsing Pattern
All parsers in [coredb/sql_parser.py](coredb/sql_parser.py) follow:
1. Regex match for structure validation
2. Extract components
3. Return typed Query object (never tuples)
4. Raise `InvalidSQLStatementError` for syntax errors

### Error Hierarchy
All exceptions now in [coredb/exceptions.py](coredb/exceptions.py):
```
SQLParserError (base)
├── InvalidSQLStatementError (syntax/semantic errors)
├── IntegrityError (constraint violations)
├── UnsupportedSQLOperationError (unimplemented features)
└── WhereClauseError (WHERE clause parsing/evaluation errors)
```

**Import Pattern**: Always import exceptions from `coredb.exceptions`, not from `coredb.sql_parser`
```python
from coredb.exceptions import InvalidSQLStatementError, IntegrityError
```

### WHERE Clause Evaluation
- **Module**: [coredb/where_clause.py](coredb/where_clause.py) contains `WhereClauseEvaluator` class
- **Comparison Operators**: `=`, `<`, `>`, `<=`, `>=`, `!=`, `<>`, `LIKE`, `IN`, `BETWEEN`
- **Logical Operators**: `AND`, `OR`, `NOT` with proper precedence (NOT > AND > OR)
- **Type-aware**: Integrates with TypeSystem via callbacks for proper comparisons
- **Pattern matching**: LIKE supports SQL wildcards (`%` = zero or more chars, `_` = one char)
- **Expression tree**: Parses WHERE clauses into tree structure for complex nested conditions
- **Parentheses**: Full support for controlling operator precedence with parentheses

Example usage in executors:
```python
evaluator = WhereClauseEvaluator(
    table=table_name,
    get_column_metadata_fn=lambda tbl, col: self.type_system.get_column_metadata(tbl, col, current_state),
    cast_value_fn=self.type_system.cast_value
)
filtered_rows = evaluator.evaluate(where_clause, rows)
```

## Testing Approach

### Test Organization
- `test_database.py` - Core CRUD operations, constraints, batch inserts
- `test_sql_parser.py` - Parser validation, edge cases
- `test_transactions.py` - Transaction isolation, rollback behavior
- `test_lazy_cow.py` - True Lazy Copy-On-Write: zero-copy reads, per-table writes, nested transactions
- `test_type_system.py` - Centralized type system validation
- `test_where_type_handling.py` - WHERE clause type coercion and edge cases
- `test_where_clause.py` - Comprehensive WHERE clause operators and logical combinations

### Key Test Patterns
- **Fixtures**: Use `@pytest.fixture` to create clean DB per test
- **Batch limits**: `_MAX_BATCH_INSERT_SIZE = 4000` enforced in tests
- **Constraint testing**: Tests verify `IntegrityError` for unique/not-null violations

Run tests: `pytest` (assumes pytest installed from requirements.txt)

## Development Workflows

### Running the Demo
```powershell
python examples/app.py
```
Demonstrates: table creation, inserts, deletes, index benchmarking (400K rows)

### Examples Folder
The `examples/` directory contains demonstration scripts:
- `app.py` - Main demo showing core features and benchmarking
- `order_by_example.py` - Demonstrates ORDER BY functionality with various scenarios

### Common Operations

**Add new SQL command:**
1. Create Query class in [coredb/query_objects.py](coredb/query_objects.py)
2. Add `_parse_<command>()` in [coredb/sql_parser.py](coredb/sql_parser.py)
3. Add handler in `Database.execute()` dispatcher
4. Implement method in appropriate executor ([coredb/executors/](coredb/executors/))
   - DDL operations → `DDLExecutor` 
   - Data manipulation → `DMLExecutor`
   - Queries → `QueryExecutor`
5. Write tests in `tests/test_database.py` or create new test file
6. **Update README**: Mark the feature as completed by checking the box `[X]` - do NOT remove the line from TODO section, just move it to Completed section

**Add constraint:**
- Modify column metadata in `DDLExecutor.create_table()`
- Add validation in `ConstraintValidator` class
- Update `DMLExecutor.insert_row()` to call new validation
- Write tests in `tests/test_type_system.py`

**Add WHERE clause operator:**
- Add operator to `_comparison_operators` list in `WhereClauseEvaluator.__init__()`
- Implement `_compare_<operator>()` method in [coredb/where_clause.py](coredb/where_clause.py)
- Add parsing logic in `_parse_comparison()` if needed
- Write tests in `tests/test_where_clause.py`
- Ensure type-aware comparison using TypeSystem

**Accessing components in tests:**
- Storage: `db.storage.save()`, `db.storage.load()`
- Transactions: `db.transactions.get_current_state()`, `db.transactions.is_in_transaction()`
- Type System: `db.type_system.cast_value()`, `db.type_system.get_column_metadata()`
- Index Manager: `db.index_manager.create_index()`
- Executors: `db.ddl_executor`, `db.dml_executor`, `db.query_executor`

## Documentation Guidelines

### Updating README
When completing a feature from the TODO list:
1. **Check the box** by changing `[ ]` to `[X]` 
2. **Move the entire line** from the TODO section to the "Completed ✓" section
3. **Do NOT delete** the line - preserve it in the Completed section for historical tracking
4. Keep the checkbox format consistent with existing completed items

## Project-Specific Conventions

### Code Style
- Use `logger.debug()` liberally (already configured at module level)
- Type hints required for public methods
- Docstrings use Google style with Args/Returns
- Component methods are public (no leading underscore on new code)
- Legacy private methods exist in old code but new code should use composition

### Naming
- Tables/columns: lowercase identifiers
- Index names: `{table}_{column}_idx` or custom via `CREATE INDEX ix_name`
- Query objects: PascalCase ending in "Query"
- Managers/Executors: PascalCase (e.g., `StorageEngine`, `TypeSystem`)
- Module files: snake_case (e.g., `storage_engine.py`, `type_system.py`)

### Module Organization
The codebase follows a clear module structure:
```
coredb/
├── database.py              # Main orchestrator (230 lines)
├── exceptions.py            # All exceptions
├── sql_parser.py            # SQL parsing
├── query_objects.py         # Query representations  
├── where_clause.py          # WHERE evaluation
├── storage/                 # Persistence
│   └── storage_engine.py
├── transactions/            # Transaction management
│   ├── transaction_manager.py
│   └── lazy_state.py
├── indexes/                 # Index operations
│   └── index_manager.py
├── validation/              # Type system and constraints
│   ├── type_system.py
│   └── constraints.py
└── executors/               # SQL execution
    ├── base_executor.py
    ├── ddl_executor.py
    ├── dml_executor.py
    └── query_executor.py
```

### State Management Rules
1. **Always** get current state via `transaction_manager.get_current_state()`
2. **Never** call `storage.save()` inside transactions - use `save_if_not_in_transaction()`
3. **Rebuild indexes** after bulk operations (not automatic)
4. **Public API**: Database class provides convenience methods that delegate to components

## Known Limitations
- No query optimizer (sequential scans for non-indexed columns)
- JOINs implemented but limited to INNER/LEFT/RIGHT/CROSS on single conditions
- No aggregate functions (COUNT, SUM, etc.) - see TODO in [readme.md](readme.md)
- No aggregate functions (COUNT, SUM, etc.) - see TODO in [readme.md](readme.md)

## External Dependencies
- `msgpack` - Binary serialization (faster than JSON)
- `pytest` - Testing framework
- `coverage` - Test coverage reporting
