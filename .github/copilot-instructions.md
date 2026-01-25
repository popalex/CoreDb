# CoreDb AI Coding Agent Instructions

## Project Overview
CoreDb is an educational in-memory SQL database implemented in Python with MessagePack persistence. It implements core RDBMS features: tables, indexes, transactions, joins, and constraints.

## Architecture

### Four-Layer Design
1. **SQL Parser** ([coredb/sql_parser.py](coredb/sql_parser.py)) - Converts SQL strings to Query objects
2. **Query Objects** ([coredb/query_objects.py](coredb/query_objects.py)) - Typed representations of SQL commands
3. **WHERE Clause Evaluator** ([coredb/where_clause.py](coredb/where_clause.py)) - Robust WHERE clause parsing and evaluation
4. **Database Engine** ([coredb/database.py](coredb/database.py)) - Executes queries, manages storage

### Data Flow
```
SQL string → SQLParser.parse() → Query object → Database.execute() → Result
                                                      ↓
                                        WHERE clause → WhereClauseEvaluator → Filtered rows
```

### Storage Model
- **In-memory**: Dictionary-based tables with rows stored as dicts
- **Persistence**: MessagePack serialization (switched from JSON for performance)
- **State structure**: `{tables: {...}, indexes: {...}, index_names: {...}}`
- **Indexes**: Hash-based lookups mapping values to row indices

## Critical Patterns

### Transaction Implementation
- Uses **copy-on-write snapshots** - each transaction level maintains a full state copy
- Stack-based: `self._transactions` is a list of state dictionaries
- Nested transactions merge up on commit, discard on rollback
- All operations check `if self._transactions` to operate on transaction state vs. main state
- **Only commit** to outermost transaction triggers `_save()`

Example from [coredb/database.py](coredb/database.py):
```python
current_state = self._transactions[-1] if self._transactions else {
    'tables': self._tables, 'indexes': self._indexes, ...
}
```

### Index Management
- **Primary keys**: Automatically maintain sorted order (see `create_primary_key()`)
- **Regular indexes**: Hash maps in `self._indexes[table][column][value] = [row_indices]`
- **Unique constraints**: Special indexes enforced during insert
- Indexes require manual rebuilding after updates (see `_update_index()`)

### Query Parsing Pattern
All parsers in [coredb/sql_parser.py](coredb/sql_parser.py) follow:
1. Regex match for structure validation
2. Extract components
3. Return typed Query object (never tuples)
4. Raise `InvalidSQLStatementError` for syntax errors

### Error Hierarchy
```
SQLParserError (base)
├── InvalidSQLStatementError (syntax/semantic errors)
├── IntegrityError (constraint violations)
├── UnsupportedSQLOperationError (unimplemented features)
└── WhereClauseError (WHERE clause parsing/evaluation errors)
```

### WHERE Clause Evaluation
- **Module**: [coredb/where_clause.py](coredb/where_clause.py) contains `WhereClauseEvaluator` class
- **Comparison Operators**: `=`, `<`, `>`, `<=`, `>=`, `!=`, `<>`, `LIKE`, `IN`, `BETWEEN`
- **Logical Operators**: `AND`, `OR`, `NOT` with proper precedence (NOT > AND > OR)
- **Type-aware**: Integrates with centralized type system via `_cast_value()` for proper comparisons
- **Pattern matching**: LIKE supports SQL wildcards (`%` = zero or more chars, `_` = one char)
- **Expression tree**: Parses WHERE clauses into tree structure for complex nested conditions
- **Parentheses**: Full support for controlling operator precedence with parentheses

Example usage in [coredb/database.py](coredb/database.py):
```python
evaluator = WhereClauseEvaluator(
    table=table_name,
    get_column_metadata_fn=lambda tbl, col: self._get_column_metadata(tbl, col, current_state),
    cast_value_fn=self._cast_value
)
filtered_rows = evaluator.evaluate(where_clause, rows)
```

## Testing Approach

### Test Organization
- `test_database.py` - Core CRUD operations, constraints, batch inserts
- `test_sql_parser.py` - Parser validation, edge cases
- `test_transactions.py` - Transaction isolation, rollback behavior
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
4. Implement method in [coredb/database.py](coredb/database.py)
5. Write tests in `tests/test_database.py`
6. **Update README**: Mark the feature as completed by checking the box `[X]` - do NOT remove the line from TODO section, just move it to Completed section

**Add constraint:**
- Modify column metadata in `create_table()`
- Add validation in `insert_row()` before row creation
- See NOT NULL/UNIQUE implementations as examples

**Add WHERE clause operator:**
- Add operator to `_comparison_operators` list in `WhereClauseEvaluator.__init__()`
- Implement `_compare_<operator>()` method in [coredb/where_clause.py](coredb/where_clause.py)
- Add parsing logic in `_parse_comparison()` if needed
- Write tests in `tests/test_where_clause.py`
- Ensure type-aware comparison using `_cast_value()`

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
- Private methods prefixed with `_` (e.g., `_save()`, `_load()`)
- Type hints required for public methods
- Docstrings use Google style with Args/Returns

### Naming
- Tables/columns: lowercase identifiers
- Index names: `{table}_{column}_idx` or custom via `CREATE INDEX ix_name`
- Query objects: PascalCase ending in "Query"

### State Management Rules
1. **Always** check `if self._transactions` before modifying state
2. **Never** call `_save()` inside transactions
3. **Rebuild indexes** after bulk operations (not automatic)

## Known Limitations
- No query optimizer (sequential scans for non-indexed columns)
- JOINs implemented but limited to INNER/LEFT/RIGHT/CROSS on single conditions
- No aggregate functions (COUNT, SUM, etc.) - see TODO in [readme.md](readme.md)
- No aggregate functions (COUNT, SUM, etc.) - see TODO in [readme.md](readme.md)

## External Dependencies
- `msgpack` - Binary serialization (faster than JSON)
- `pytest` - Testing framework
- `coverage` - Test coverage reporting
