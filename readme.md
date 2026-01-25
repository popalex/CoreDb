# CoreDb

## Overview

CoreDb is a simple in-memory database implemented in Python. It supports basic SQL operations such as `CREATE TABLE`, `INSERT`, `SELECT`, `UPDATE`, and `DELETE`. 

~~The database is backed by a JSON file for persistence.~~

The database is backed by MessagePack.

## Features

- Create tables with specified columns and data types.
- Insert rows into tables.
- Select rows from tables with optional filtering.
- Update rows in tables based on conditions.
- Delete rows from tables based on conditions.

## TODO (Prioritized):

### High Priority - API Design (Breaking Changes)
- [X] **Phase 1 - QueryResult for SELECT**: Replace `List[Tuple]` with `QueryResult` object
  - Properties: `columns`, `rows` (as dicts), `row_count`
  - Iterator support: `for row in result`
  - Methods: `fetchone()`, `fetchall()`, `fetchmany(n)`
- [ ] **Phase 2 - DML Result Objects**: Replace `None` returns with result objects
  - `InsertResult`: rows_affected
  - `UpdateResult`: rows_affected, rows_matched  
  - `DeleteResult`: rows_affected
  - **Impact**: DMLExecutor, Database insert/update/delete, ~30 tests

- [ ] **Phase 3 - DDL Result Objects**: Replace `None` returns with result objects
  - `CreateTableResult`: table_name, columns_created
  - `DropTableResult`: table_name
  - `CreateIndexResult`: index_name, table_name, column_name
  - `DropIndexResult`: index_name
  - **Impact**: DDLExecutor, IndexManager, ~15 tests

- [ ] **Phase 4 - Transaction Result Objects**: Replace `None` returns with result objects
  - `TransactionResult`: action (begin/commit/rollback), success, transaction_depth
  - **Impact**: TransactionManager, ~10 tests

### High Priority - Quick Wins
- [X] **Order By**: Implement the ORDER BY clause to allow sorting of query results (ASC/DESC).

### High Priority - Core SQL Features
- [ ] **Aggregate Functions**: Add support for aggregate functions like COUNT, SUM, AVG, MIN, and MAX.
- [ ] **Group By**: Add support for the GROUP BY clause to group rows that have the same values in specified columns.

### Medium Priority - Enhanced WHERE Clause
- [X] **Comparison Operators**: Extend WHERE clause to support `<`, `>`, `<=`, `>=`, `!=`, `LIKE`, `IN`, `BETWEEN`.
- [X] **Logical Operators**: Add support for AND, OR, NOT in WHERE clauses.

### Lower Priority - Complex Constraints
- [ ] **Foreign Keys**: Implement foreign key constraints with CASCADE behaviors.
    - [ ] ON DELETE CASCADE/SET NULL/RESTRICT
    - [ ] ON UPDATE CASCADE/SET NULL/RESTRICT

### Completed ✓
- [X] Indexing: Implement indexing to improve the performance of SELECT queries.
- [X] Primary Keys: Implement support Primary Keys
- [X] Transactions: Add support for transactions to ensure atomicity, consistency, isolation, and durability (ACID properties). (just basic support)
- [X] Joins: Support SQL joins (INNER JOIN, LEFT JOIN, etc.) to allow querying across multiple tables.
- [X] Constraints: NOT NULL and UNIQUE constraints
- [X] **Order By**: Implement the ORDER BY clause to allow sorting of query results (ASC/DESC).
- [X] **Limit and Offset**: Implement LIMIT and OFFSET clauses to control the number of rows returned by a query.
- [X] **Type System Consistency**: Centralized type validation/conversion with `_cast_value()` method, proper constraint validation, and comprehensive error handling.
- [X] **Enhanced Error Messages**: Include original SQL in error messages for better debugging context.
- [X] **Comparison Operators**: Extend WHERE clause to support `<`, `>`, `<=`, `>=`, `!=`, `LIKE`, `IN`, `BETWEEN`.
- [X] **Logical Operators**: Add support for AND, OR, NOT in WHERE clauses.
- [X] **WHERE Clause Parser Refactor**: Replace fragile string splitting with proper parser supporting all comparison operators (`<`, `>`, `<=`, `>=`, `!=`, `LIKE`, `IN`, `BETWEEN`) and logical operators 
- [X] **Index Maintenance**: Fix bugs where indexes aren't updated correctly after UPDATE/DELETE operations; implement incremental index updates.

## Improvements:
### Critical - Code Quality Issues
- [X] **Transaction Memory Optimization**: Current full deep-copy on BEGIN TRANSACTION creates massive overhead (400K rows test). Implement copy-on-write at row level or delta tracking.

### High Priority - Robustness
- [X] **Query Validation Layer**: Add schema validation in SQLParser - check column existence, type compatibility before execution.
- [X] **Enhanced Error Messages**: Include original SQL in error messages for better debugging context.
- [X] **File Locking Mechanism**: Prevent database corruption from concurrent access using OS-level file locks (fcntl/msvcrt).
- [ ] **Corruption Detection**: Add checksums and backup/recovery mechanism for MessagePack data integrity.
- [ ] **SQL Injection Prevention**: Move from regex-based parsing to parameterized queries support.

### High Priority - Performance
- [ ] **True Lazy Copy-On-Write**: Current implementation copies all tables on first `get_current_state()` call in a transaction. Should copy only the specific table being accessed/modified (true per-table lazy loading).
- [ ] **Query Plan Caching**: Cache parsed queries with LRU eviction to avoid repeated parsing overhead.
- [ ] **Join Optimization**: Implement hash joins for equi-joins and sort-merge joins (current nested loop is O(n*m)).
- [ ] **Incremental Index Updates**: Replace full index rebuilds with targeted updates on row modifications.

### Medium Priority - Architecture
- [ ] **Separation of Concerns**: Refactor 742-line Database class into:
  - `QueryExecutor` - handles query execution
  - `StorageEngine` - handles persistence  
  - `IndexManager` - manages indexes
  - `TransactionManager` - transaction lifecycle
- [ ] **Configuration Management**: Move magic numbers (`_MAX_BATCH_INSERT_SIZE = 4000`) to config file.
- [ ] **Structured Logging**: Add query execution timing and consistent debug logging across all operations.

### Medium Priority - Testing
- [ ] **Test Coverage Expansion**: Add tests for edge cases (empty tables, NULL in indexes, concurrent transactions, large datasets).
- [ ] **Performance Benchmarks**: Integrate benchmark tests into test suite with performance regression detection.
- [ ] **Property-Based Testing**: Use hypothesis library for automated edge case discovery.

### Future - Advanced Features
- [ ] **Hybrid Storage Models**: Support both row-based and columnar storage for different workloads.
- [ ] **Versioning and Temporal Data**: Built-in support for tracking changes over time and querying historical states.
- [ ] **Advanced Security**: Role-based access control, data encryption at rest/in transit, auditing.
- [ ] **Native JSON/XML Support**: Advanced support for semi-structured data with indexing capabilities.
- [ ] **Dynamic Indexing**: Automatic indexing based on query patterns and usage metrics.
- [ ] **Multi-Model Capabilities**: Support relational, graph, and document models in same database.
- [ ] **Comprehensive Monitoring**: Built-in performance insights and query optimization recommendations.
- [ ] **Geospatial Capabilities**: Support for geospatial data types and spatial queries.
- [ ] **Enhanced Caching**: Intelligent caching strategies for improved read performance.
- [ ] **Extensible Plugins**: Plugin architecture for third-party extensions and custom functions.

## Setup

Instructions to set up the project environment.

```sh
# Create a virtual environment
python -m venv .venv

# Activate the virtual environment
# On Windows
.venv\Scripts\activate
# On macOS/Linux
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

## Usage

Here's an example of how to use CoreDb:

```python
from coredb.database import Database

# Initialize the database with a file
db = Database('database.db')

# Create a table
db.execute("CREATE TABLE users (id int, name str, email str)")

# Insert rows into the table
db.execute("INSERT INTO users VALUES (1, 'John Doe', 'john@example.com')")
db.execute("INSERT INTO users VALUES (2, 'Jane Doe', 'jane@example.com')")

# Select rows from the table
print(db.execute("SELECT * FROM users WHERE name='John Doe'"))

# Update rows in the table
db.execute("UPDATE users SET email='john.doe@example.com' WHERE name='John Doe'")

# Delete rows from the table
db.execute("DELETE FROM users WHERE name='John Doe'")
```

## Running Tests

Instructions to run the tests.

```sh
# Run tests
pytest

# Run tests with coverage
coverage run -m pytest

# Generate coverage report
coverage report
coverage html
```

# License

This project is licensed under the MIT License.
