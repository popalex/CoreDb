# CoreDb

> [!WARNING]
> **CoreDb is an experimental, educational embedded database.** Its APIs and
> on-disk MessagePack format may change without a migration path. Do not use it
> for critical, irreplaceable, regulated, or production data. Keep independent
> backups. Positional parameter binding protects INSERT values, UPDATE
> assignments, and WHERE predicate values in SELECT, UPDATE, and DELETE. It
> cannot replace identifiers or other statement structure; do not assemble
> those parts or DDL from untrusted input.

See the [compatibility and versioning policy](COMPATIBILITY.md) before upgrading
CoreDb or opening an existing database with a different release.

## Overview

CoreDb is a small embedded database implemented in Python for learning and
experimentation. It supports basic SQL operations such as `CREATE TABLE`,
`INSERT`, `SELECT`, `UPDATE`, and `DELETE`.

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
  - Mapping views return fresh dictionaries. Duplicate projection labels remain
    available through `fetchall()`/`to_list()` tuples; lossy dictionary access
    raises `DuplicateResultColumnError`.
- [X] **Phase 2 - DML Result Objects**: Replace `None` returns with result objects
  - `InsertResult`: rows_affected
  - `UpdateResult`: rows_affected, rows_matched  
  - `DeleteResult`: rows_affected

- [X] **Phase 3 - DDL Result Objects**: Replace `None` returns with result objects
  - `CreateTableResult`: table_name, columns_created
  - `DropTableResult`: table_name
  - `CreateIndexResult`: index_name, table_name, column_name
  - `DropIndexResult`: index_name
  - **Impact**: DDLExecutor, IndexManager, 39 new tests

- [X] **Phase 4 - Transaction Result Objects**: Replace `None` returns with result objects
  - `TransactionResult`: action (begin/commit/rollback), success, transaction_depth
  - **Impact**: TransactionManager, 33 new tests

`Database.execute()` is annotated with the exported `ExecutionResult` union,
covering every SELECT, DML, DDL, transaction, and EXPLAIN return shape. The
EXPLAIN dictionary shape is also exported as `ExplainResult`; all constituent
result classes can be imported directly from `coredb` for type narrowing.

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
- [X] Transactions: Explicit/nested scopes, atomic write statements, and coarse serializable isolation on supported local filesystems with locking enabled.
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
- [X] **Separation of Concerns**: Refactored Database class from 742 lines into modular architecture (~276 line orchestrator + specialized components: executors, storage, transactions, indexes, validation).
- [X] **Query Plan Caching**: Cache parsed queries with LRU eviction to avoid repeated parsing overhead. Includes QueryPlanner, QueryPlanCache, parse cache, WHERE AST cache, EXPLAIN support, and hash join optimization.
- [X] **Join Optimization**: Implement hash joins for equi-joins, sort-merge joins for large tables, and index-nested-loop joins when indexes exist. Query planner auto-selects strategy based on table sizes and available indexes.
- [X] **Configuration Management**: Move hardcoded constants (e.g., batch insert limits, backup retention defaults) to a config file.
- [X] **Structured Logging**: Add query execution timing. Debug logging exists across all components but lacks performance metrics.

## Improvements:
### Critical - Code Quality Issues
- [X] **Transaction Memory Optimization**: Current full deep-copy on BEGIN TRANSACTION creates massive overhead (400K rows test). Implement copy-on-write at row level or delta tracking.

### High Priority - Robustness
- [X] **Query Validation Layer**: Add schema validation in SQLParser - check column existence, type compatibility before execution.
- [X] **Enhanced Error Messages**: Include original SQL in error messages for better debugging context.
- [X] **File Locking and Write Conflicts**: Serialize file replacement with OS-level locks and reject stale snapshot overwrites using persisted revisions.
- [X] **Corruption Detection**: Add checksums and backup/recovery mechanism for MessagePack data integrity.
- [X] **SQL Injection Prevention**: INSERT, UPDATE assignments, SELECT, DELETE, DDL, and SELECT/UPDATE/DELETE predicate values use token/AST paths with structural placeholders. Placeholders remain value-only and cannot replace identifiers or statement structure.

### High Priority - Performance
- [X] **True Lazy Copy-On-Write**: Per-table lazy copy-on-write — READ operations (SELECT) get zero-copy references; WRITE operations (INSERT/UPDATE/DELETE) deep-copy only the specific table being mutated. Untouched tables are never copied regardless of transaction size.
- [X] **Query Plan Caching**: Cache parsed queries with LRU eviction to avoid repeated parsing overhead.
- [X] **Join Optimization**: Implement hash joins for equi-joins, sort-merge joins for large tables, and index-nested-loop joins when indexes exist (replaces O(n*m) nested loop).
- [X] **Incremental Index Updates**: Replace full index rebuilds with targeted updates on row modifications.

### Medium Priority - Architecture
- [X] **Separation of Concerns**: Refactored into modular architecture — Database class (~276 lines) orchestrates specialized components:
  - `QueryExecutor`, `DDLExecutor`, `DMLExecutor` - SQL execution by operation type
  - `StorageEngine` - MessagePack persistence with checksums/backups
  - `IndexManager` - index creation, updates, and primary key management
  - `TransactionManager` - transaction lifecycle with True Lazy Copy-On-Write
  - `TypeSystem`, `ConstraintValidator`, `SchemaValidator` - validation layer

### Medium Priority - Testing
- [ ] **Test Coverage Expansion**: Add tests for edge cases (empty tables, NULL in indexes, concurrent transactions, large datasets).
- [ ] **Performance Benchmarks**: Integrate benchmark tests into test suite with performance regression detection.
- [X] **Property-Based Testing**: Hypothesis transaction histories compare CRUD, DDL, constraints, indexes, nested scopes, and reopen cycles with an independent model. See [testing and replay](CONTRIBUTING.md#testing-expectations).

### Future - Advanced Features

#### Tier 1 — Natural Next Steps (builds on existing architecture)
- [ ] **Enhanced Caching**: Query result caching and intelligent eviction strategies for improved read performance.
- [ ] **Dynamic Indexing**: Automatic index recommendations based on query patterns and usage metrics.
- [ ] **Comprehensive Monitoring**: Query execution timing, slow-query detection, and performance optimization recommendations.

#### Tier 2 — Valuable Extensions (moderate effort, high educational value)
- [ ] **Versioning and Temporal Data**: Track changes over time and query historical states (builds on transaction infrastructure).
- [ ] **Native JSON Support**: Store and query semi-structured JSON data within columns, with indexing capabilities.
- [ ] **Extensible Plugins**: Plugin architecture for user-defined functions, custom types, and third-party extensions.
- [ ] **Advanced Security**: Role-based access control, data encryption at rest, and audit logging.

#### Tier 3 — Ambitious Goals (major rearchitecture)
- [ ] **Hybrid Storage Models**: Support both row-based and columnar storage for different workloads (analytics vs. OLTP).
- [ ] **Multi-Model Capabilities**: Support relational, graph, and document models in the same database engine.
- [ ] **Geospatial Capabilities**: Spatial data types (POINT, POLYGON) and spatial queries (ST_Distance, ST_Within).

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

# Install CoreDb and its test dependencies in editable mode
python -m pip install -e ".[test]"

# Run the test suite
python -m pytest
```

### Supported runtimes

CoreDb requires Python 3.11–3.13. CI runs the complete suite on Linux with all
three Python versions and on Windows with Python 3.12, including each operating
system's native file-lock implementation. The persistence and locking support
scope is local filesystems; network filesystems are outside the durability
guarantee. macOS is not currently advertised as a tested operating system.

## Usage

Here's an example of how to use CoreDb:

```python
from coredb.database import Database

# Initialize the database with a file
db = Database('database.db')

# Create a table
db.execute("CREATE TABLE users (id int, name str, email str)")

# Bind INSERT values structurally; placeholders cannot replace identifiers.
db.execute(
    "INSERT INTO users VALUES (?, ?, ?)",
    (1, "John Doe", "john@example.com"),
)
db.execute(
    "INSERT INTO users VALUES (?, ?, ?)",
    (2, "Jane Doe", "jane@example.com"),
)

# Bind predicate values for SELECT, UPDATE, and DELETE.
print(db.execute("SELECT * FROM users WHERE name=?", ("John Doe",)))

db.execute(
    "UPDATE users SET email=? WHERE name=?",
    ("john.doe@example.com", "John Doe"),
)

db.execute("DELETE FROM users WHERE name=?", ("John Doe",))

# Group statements into one exception-safe explicit transaction. Nested
# contexts act as unnamed savepoints.
with db.transaction():
    db.execute("INSERT INTO users VALUES (?, ?, ?)", (3, "A", "a@example.com"))
    db.execute("INSERT INTO users VALUES (?, ?, ?)", (4, "B", "b@example.com"))
```

`Database.transaction()` commits on normal exit and rolls back its scope on any
exception, including `BaseException` subclasses. If the final outer commit
itself fails, the unpublished transaction stays active so the caller can retry
`commit_transaction()` or call `rollback_transaction()` after the context exits.

Manual SQL or direct transaction controls inside a managed scope raise
`TransactionScopeError` before changing state. Use nested `transaction()`
contexts for savepoints; balanced manual controls remain available outside them.

See the [transaction contract](TRANSACTIONS.md) for nested savepoints, DDL,
commit outcomes, read-only limitations, and the current isolation boundary.

Call `Database.close()` at a handle lifecycle boundary to verify that no
explicit transaction was left pending. It raises `ActiveTransactionError` with
the active nesting depth instead of committing or rolling back implicitly. A
handle garbage-collected with an active transaction also emits a
`ResourceWarning`; its uncommitted state is discarded. Because CoreDb keeps no
persistent connection or file handle open, a successfully checked handle
remains reusable.

`Database.create_primary_key(table, column)` can promote a column on an
existing table. It validates every existing value for non-NULL uniqueness
before mutation, updates column and global schema metadata together, and
rebuilds positional indexes after ordering rows by the new key.

Table DDL supports `CREATE TABLE IF NOT EXISTS` and `DROP TABLE IF EXISTS`.
`CreateTableResult.created` and `DropTableResult.dropped` distinguish a schema
change from a successful no-op. Guarded no-ops do not write the database,
advance its revision, add a transaction layer, or invalidate cached plans. The
direct `create_table(..., if_not_exists=True)` and
`drop_table(..., if_exists=True)` APIs have matching semantics.

Secondary-index DDL likewise supports `CREATE INDEX IF NOT EXISTS` and
`DROP INDEX IF EXISTS`, with `CreateIndexResult.created` and
`DropIndexResult.dropped`. A create guard applies only to an exact
name/table/column identity; it does not hide conflicting names, conflicting
targets, or a wrong table qualifier. Direct index APIs expose the matching
keyword flags, and guarded no-ops have the same zero-side-effect contract.

### SELECT index access

`CREATE INDEX` indexes are used by ordinary `SELECT` equality predicates and by
an indexed equality term within an `AND` predicate. The executor obtains the
candidate positions from the current committed or transactional index, then
evaluates the complete `WHERE` expression over those candidates so residual
conditions preserve the same result semantics as a full scan. Bound parameter
values are looked up per execution and are not retained in cached plans.

Direct `db.select(..., where=...)` uses the shared token parser for indexed
equality values, including NULL, booleans, and escaped strings. Qualified
predicates use the named table's column and type. `BETWEEN` has the same
three-valued result as its two inclusive comparisons joined by AND. See the
[compatibility notes](COMPATIBILITY.md#unreleased-where-consistency-fixes) for
corrected query results and their UPDATE/DELETE effects.

Predicates without a supported equality access path, including ranges and `OR`,
continue to use a full scan. `EXPLAIN` reports `index_lookup` only for the
supported shapes.

Secondary-index names are globally unique, and each `(table, column)` target
has at most one physical index. Duplicate creates fail before changing schema,
revision, transactions, or cached plans. `DROP INDEX name ON table` verifies
that the qualifier owns the named index. Historical files containing multiple
names for one physical index remain compatible: removing an alias preserves
the shared data until the final alias is dropped.

### Stored row shape

Every stored row contains every column declared by its table. Omitting a
nullable column in SQL or the direct insert API stores an explicit `None`/SQL
`NULL`; it does not leave the key absent. Existing payloads with omitted
nullable keys remain compatible: CoreDb normalizes a disposable copy when
loading and writes the complete shape on the next successful persistence.

## Configuration Management

CoreDb now centralizes operational defaults in [coredb/default_config.json](coredb/default_config.json).

You can customize settings in three ways:

1. Built-in defaults (no extra arguments)
2. Provide a config source (`dict`, `CoreDbConfig`, or JSON file path)
3. Override individual values via explicit constructor arguments

```python
from coredb.database import Database

# 1) Use built-in defaults from coredb/default_config.json
db = Database('default.db')

# 2) Load from external JSON configuration file
db = Database('configured.db', config='coredb_config.json')

# 3) Config source + explicit override (explicit args win)
db = Database(
    'override.db',
    config={'backup_retention': 2, 'query_cache_size': 64, 'lock_timeout': 5.0,
            'use_locking': True, 'enable_backups': True, 'enable_checksums': True,
            'auto_recover': True, 'dml_max_batch_size': 1500,
            'max_database_size_bytes': 268435456, 'max_total_rows': 1000000,
            'max_join_rows': 100000},
    query_cache_size=128
)
```

Configuration dictionaries and JSON files require all eight core keys shown
above; the three resource-limit keys are optional and retain their built-in
defaults when omitted. Unknown keys are rejected so misspellings cannot silently
fall back to another setting.

Boolean settings require JSON/Python booleans—strings such as `"false"` are not
coerced. `lock_timeout` must be finite and non-negative. `backup_retention` and
`query_cache_size` accept non-negative integers (zero means unlimited retention
and a disabled plan cache, respectively); batch and resource ceilings require
positive integers. Explicit constructor overrides use the same validation.
CoreDb completes this validation before creating or opening a database or lock
file.

## Corruption Detection

CoreDb includes a comprehensive corruption detection and recovery system to ensure data integrity. This feature protects your database against file corruption, incomplete writes, and storage failures.

### Overview

The corruption detection system provides:
- **SHA-256 Checksums**: Cryptographic verification of data integrity
- **Automatic Backups**: Collision-safe timestamped backups before every write operation
- **Auto-Recovery**: Automatic restoration from valid backups when corruption is detected
- **Manual Recovery**: APIs for investigating and manually recovering from corruption

### Configuration

Enable corruption detection when creating a database:

```python
from coredb.database import Database

# Create database with corruption detection enabled
db = Database(
    'mydata.db',
    enable_checksums=True,    # Enable SHA-256 checksums (default: True)
    enable_backups=True,      # Require automatic pre-write backups (default: True)
    backup_retention=5,       # Keep last 5 backups (default: 5)
    auto_recover=True         # Auto-recover on corruption (default: True)
)
```

**Configuration Parameters:**
- `enable_checksums` (bool): Add SHA-256 checksums to database files for integrity verification
- `enable_backups` (bool): Require timestamped backups before replacing an existing database file; backup failure aborts the write
- `backup_retention` (int): Number of backup files to retain (older backups are auto-deleted)
- `auto_recover` (bool): Automatically restore from latest valid backup when corruption is detected
- `max_database_size_bytes` (int): Maximum encoded database/recovery-candidate size; default 256 MiB
- `max_total_rows` (int): Maximum total persisted rows across all tables; default 1,000,000
- `max_join_rows` (int): Maximum rows materialized by one join; default 100,000

Files larger than the byte limit are rejected before a full read. Persisted
states over the row limit are rejected before visibility or publication.
Resource-policy failures raise `DatabaseResourceLimitError` and do not trigger
automatic corruption recovery.

Join strategies enforce `max_join_rows` before appending beyond the configured
boundary. Cartesian products whose size is known up front are rejected before
allocation. These query-local failures raise `QueryResourceLimitError`; a
`LIMIT` clause does not bypass the intermediate-result ceiling.

### File locking and path identity

CoreDb resolves user-relative, process-relative, absolute, and symbolic-link
database paths to one canonical path before persistence or locking. Opening the
same database through those aliases therefore uses the same adjacent `.lock`
file and preserves an existing database symlink when publishing writes.

The lock remains an advisory operating-system file lock. Hard-link aliases and
network filesystems with incomplete `flock`/locking semantics are not covered by
the path canonicalization guarantee. Disable locking only when one controlled
owner has exclusive access to the database and its recovery operations.

### SQL diagnostics

CoreDb logs query operation, timing, status, and a stable opaque fingerprint at
DEBUG level. SQL text, WHERE clauses, bound values, and rejected values are not
included in default logs or execution errors. `Database(..., log_values=True)`
adds statement previews and DML values for local development; do not enable it
for workloads containing credentials, personal data, or other secrets.

### File Format

When checksums are enabled, database files use this format:
```
[HEADER: 32 bytes] [CHECKSUM: 64 bytes hex] [DATA: MessagePack]
```

- **Header**: `COREDB_V1_MSGPACK_CHKSUM_SHA256_` (identifies format version)
- **Checksum**: SHA-256 hash of the MessagePack data (hex encoded)
- **Data**: MessagePack serialized database state
- **Payload and schema versions**: New writes include application
  `payload_version=3` and independent logical `schema_version=1`;
  legacy unversioned payloads load as version 0, while unknown future versions
  are rejected without automatic recovery or overwrite. Supported legacy
  versions migrate in order on a disposable copy. Opening a legacy file creates
  and verifies a rollback backup, durably publishes the migrated generation,
  and reopens/validates the exact result before returning. The migration history
  introduced in v2 links source/target versions and revisions to the rollback
  backup basename and SHA-256. Payload v3 separates logical schema compatibility
  from storage-layout compatibility. Unknown future payload or schema versions
  are rejected without automatic recovery or overwrite. Persisted table
  metadata, row shapes/types, constraints, primary-key mappings, index
  definitions, and migration records are validated before visibility and before
  each save.

**Backward Compatibility**: Databases without checksums (old format) continue to load normally. They are automatically upgraded to the new format on the next save operation when `enable_checksums=True`.

### State inspection

Low-level `db.storage.get_state()` and `db.transactions.get_current_state()`
return detached plain dictionaries. Their nested rows, schema metadata, index
buckets, and catalogs belong to the returned copy. Editing them does not change
the database. A transaction snapshot includes pending changes and remains
usable after commit, rollback, or close; storage inspection shows loaded storage
state. Snapshots do not refresh other handles' writes.

Explicit inspection copies the visible state. Prefer queries and ordinary
metadata methods such as `tables()` and `index_names()` when you need only a
small part of it. Engine execution retains private live views and lazy
copy-on-write.

The storage collection attributes `tables`, `indexes`, `index_names`,
`primary_keys`, and `migration_history` also return detached copies. They are
getter-only properties; reassignment raises `AttributeError`. Other raw
component state and explicit low-level mutation helpers remain outside the
transaction guarantee. See the
[compatibility notes](COMPATIBILITY.md#unreleased-storage-collection-boundary).

`db.transactions.transaction_stack` returns a detached list of pending
savepoint frames. Editing it cannot change transaction depth, pending data, or
the held lock. The property rejects reassignment. Use
`db.transactions.transaction_depth()` or `db.transactions.is_in_transaction()`
for lifecycle checks, and `db.transactions.get_current_state()` for the merged
visible state. See the
[stack compatibility notes](COMPATIBILITY.md#unreleased-transaction-stack-inspection).

Storage `revision` and `schema_version` are getter-only diagnostics. The
owning context can read them after an uncertain commit, but loaded values do
not establish its outcome. Reopen to inspect persisted state. Low-level
`set_state()` now checks revision and schema metadata before adopting any
state. See the
[metadata compatibility notes](COMPATIBILITY.md#unreleased-storage-metadata-boundary).

### Concurrent access

Public database operations acquire an exclusive file lock and refresh the latest
committed generation before validation and execution. An outer transaction holds
that lock through commit or rollback; nested savepoints reuse it. Existing
handles refresh automatically after another handle commits. Concurrent writers
serialize, and competing reads or schema operations wait or time out too.

```python
from coredb import Database

db = Database("mydata.db", lock_timeout=5.0)
with db.transaction():
    db.execute("UPDATE users SET name=? WHERE id=?", ("Alice", 1))
```

A failed explicit commit before publication retains its work and lock for retry
or rollback. Resolve it promptly, because other handles remain excluded.
`close()` rejects pending work without releasing its lock. Avoid opening or
using another handle for the same file from the thread holding the transaction.

A handle and its storage/transaction components belong to their creator process
and thread. Cross-thread or post-fork use raises `DatabaseOwnershipError`.
Create a separate instance in each owner. Disabling locking or mutating internal
state bypasses the supported isolation model. See the
[transaction contract](TRANSACTIONS.md) and
[upgrade notes](COMPATIBILITY.md#unreleased-transaction-isolation-change) for the
changed read behavior, timeout handling, and snapshot refresh cost.

### Backup Management

When `enable_backups=True`, CoreDb creates a timestamped backup before replacing
an existing database file. If backup creation fails, the write is aborted before
disk or in-memory publication. Set `enable_backups=False` only when that recovery
point is intentionally not required.

```python
# Backups are created automatically before saves
db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
# Creates backup: mydata.db.backup.20260109_143022

# List available backups (newest first)
database_file = db.storage.filename
backups = db.storage.backup_manager.list_backups(database_file)
for backup in backups:
    print(backup)

# Manually create a backup
backup_path = db.storage.backup_manager.create_backup(database_file)
print(f"Backup created: {backup_path}")

# Validate and atomically restore a specific backup
db.storage.recovery_manager.restore_from_backup(backup_path, database_file)
```

**Retention Policy**: When backup count exceeds `backup_retention`, oldest backups are automatically deleted. Set `backup_retention=0` for unlimited backups (not recommended for production).

Recovery candidates are checksum-verified when applicable and must deserialize
to a valid CoreDb state. Restore writes a same-directory temporary file, fsyncs
it, revalidates that exact candidate, and replaces the database atomically under
an exclusive lock. The damaged file is preserved with a `.corrupted.*` suffix.

**Current policy limitation**: failure to create an automatic pre-write backup
is logged and the database write continues. Deployments that require every write
to have a confirmed backup must treat this as an unresolved production blocker.

### Corruption Detection

Check database integrity:

```python
# Check if database file is corrupted
is_corrupt = db.storage.recovery_manager.detect_corruption()
print(f"Database corrupted: {is_corrupt}")

# Get detailed corruption report
report = db.storage.recovery_manager.corruption_report()
print(f"Status: {report['status']}")  # 'healthy', 'corrupted', or 'no_file'
print(f"Message: {report['message']}")
print(f"Available backups: {report['available_backups']}")
if report['latest_valid_backup']:
    print(f"Latest valid backup: {report['latest_valid_backup']}")
```

### Auto-Recovery

When `auto_recover=True`, CoreDb automatically recovers from corruption:

```python
# Auto-recovery happens automatically during load()
db = Database('mydata.db', enable_checksums=True, auto_recover=True)

# If corruption detected during load:
# 1. Finds latest valid backup
# 2. Restores from backup
# 3. Logs warning with recovery details
# 4. Continues operation normally

# Check logs for recovery events
# WARNING: Database corruption detected in mydata.db
# WARNING: Automatically recovered from backup: mydata.db.backup.20260109_143022
```

### Manual Recovery

For more control over recovery:

```python
# Disable auto-recovery to handle manually
db = Database('mydata.db', enable_checksums=True, auto_recover=False)

# Get manual recovery information
recovery_info = db.storage.recovery_manager.manual_recovery_info()
print(f"Database corrupt: {recovery_info['is_corrupted']}")
print(f"Available backups: {len(recovery_info['available_backups'])}")

if recovery_info['is_corrupted'] and recovery_info['recommended_backup']:
    print(f"Recommended backup: {recovery_info['recommended_backup']}")
    
    # Manually trigger recovery
    try:
        recovered_path = db.storage.recovery_manager.auto_recover()
        print(f"✓ Recovered from: {recovered_path}")
    except RecoveryError as e:
        print(f"✗ Recovery failed: {e}")
```

### Error Handling

The corruption detection system raises specific exceptions:

```python
from coredb.exceptions import CorruptionError, BackupError, RecoveryError

try:
    db = Database('mydata.db', enable_checksums=True, auto_recover=False)
except CorruptionError as e:
    print(f"Corruption detected: {e}")
    print(f"File: {e.file_path}")
    print(f"Backup available: {e.backup_available}")
    # Handle corruption...

except BackupError as e:
    print(f"Backup operation failed: {e}")
    print(f"File: {e.file_path}")
    # Handle backup failure...

except RecoveryError as e:
    print(f"Recovery failed: {e}")
    print(f"File: {e.file_path}")
    print(f"Attempted backups: {e.attempted_backups}")
    # Handle recovery failure...
```

### Performance Considerations

**Checksums**: SHA-256 checksum calculation adds minimal overhead (~1-2ms for typical databases). The overhead is negligible for most use cases.

**Backups**: Creating backups involves file I/O, which can add latency to write operations:
- Small databases (<1MB): ~5-10ms overhead
- Medium databases (1-10MB): ~20-50ms overhead
- Large databases (>10MB): Consider adjusting backup frequency or using external backup solutions

**Recommendations**:
- For development: Enable both checksums and backups
- For production read-heavy workloads: Enable checksums only
- For production write-heavy workloads: Enable checksums, consider external backup strategy
- For maximum performance: Disable both (not recommended)

### Example: Complete Corruption Detection Workflow

```python
from coredb.database import Database
from coredb.exceptions import CorruptionError

# 1. Create database with full protection
db = Database(
    'users.db',
    enable_checksums=True,
    enable_backups=True,
    backup_retention=3,
    auto_recover=True
)

# 2. Normal operations create backups automatically
db.execute("CREATE TABLE users (id int, name str, email str)")
db.execute("INSERT INTO users VALUES (1, 'Alice', 'alice@example.com')")
db.execute("INSERT INTO users VALUES (2, 'Bob', 'bob@example.com')")

# 3. Check database health
is_corrupt = db.storage.recovery_manager.detect_corruption()
print(f"Database status: {'corrupted' if is_corrupt else 'healthy'}")

# 4. List available backups
backups = db.storage.backup_manager.list_backups()
print(f"Available backups: {len(backups)}")
for backup in backups:
    print(f"  - {backup['filename']} ({backup['size_bytes']} bytes)")

# 5. Future loads automatically recover if corrupted
db2 = Database('users.db', enable_checksums=True, auto_recover=True)
# If users.db was corrupted, db2 now contains recovered data from latest valid backup
```

See [examples/corruption_detection_demo.py](examples/corruption_detection_demo.py) for a complete working example.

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

Coverage is scoped to the `coredb` package in `pyproject.toml`. CI runs the
complete suite under Coverage.py on Linux/Python 3.12 and fails below 89% line
coverage. The current measured result is 89.03% (4,342 of 4,877 statements);
raise the floor when new tests increase that baseline.

# License

This project is licensed under the MIT License.
