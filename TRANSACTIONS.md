# Transaction semantics

This document specifies CoreDb's transaction behavior. Public database
operations use coarse serializable isolation through an exclusive file lock
when locking is enabled. CoreDb remains experimental and does not claim full
ACID compliance or power-loss durability.

The guarantees below cover SQL through `Database.execute()` and ordinary public
mutation methods using their default persistence behavior. They assume
`use_locking=True` and a supported local filesystem. Direct component/state
mutation and low-level staging such as `insert_row(..., save=False)` are outside
this contract. Staged changes outside a transaction can be discarded when
refresh loads another handle's committed generation; use ordinary writes or an
explicit transaction instead. See [supported environments](COMPATIBILITY.md#supported-environments)
and [commit outcomes](COMPATIBILITY.md#commit-outcomes) for durability limits.

Low-level `get_state()` and `get_current_state()` inspection methods return
detached snapshots. Editing nested rows, schema metadata, or index buckets in a
snapshot cannot modify the database or a pending transaction. Storage
inspection shows loaded storage state; transaction and executor inspection show
the current visible layer. These copies remain usable after their transaction
ends. They do not refresh other handles' writes. The five storage collection
properties also return detached copies and reject reassignment. Other raw
component state and explicit low-level mutation helpers remain outside this
contract. See the
[inspection compatibility notes](COMPATIBILITY.md#unreleased-storage-collection-boundary).

`TransactionManager.transaction_stack` also returns a detached list of pending
savepoint frames and rejects assignment or deletion. Editing that list or its
nested modifications cannot complete a scope or release its lock. These frames
contain pending modifications. Use `get_current_state()` for the merged visible
state, and `transaction_depth()` or
`is_in_transaction()` for lifecycle checks. See the
[stack compatibility notes](COMPATIBILITY.md#unreleased-transaction-stack-inspection).

## Transaction controls

Without an explicit transaction, each modifying statement is an autocommit
unit. A successful statement publishes its complete result before returning.
Reads do not implicitly begin an explicit transaction.

Use `Database.transaction()` for an exception-safe scope:

```python
from coredb import Database

db = Database("notes.db")
db.execute("CREATE TABLE IF NOT EXISTS notes (id int PRIMARY KEY, text str)")
with db.transaction() as active:
    active.execute("INSERT INTO notes VALUES (?, ?)", (1, "first"))
    active.execute("INSERT INTO notes VALUES (?, ?)", (2, "second"))
db.close()
```

Normal scope exit commits. An exception escaping the body, including a
`BaseException` subclass, rolls back that scope and propagates. An exception
from the final commit follows the commit-outcome rules below; it does not
necessarily roll back the transaction.

Manual controls are equivalent through SQL and the direct methods:

| SQL | Method | Successful result |
|---|---|---|
| `BEGIN TRANSACTION` | `begin_transaction()` | Adds one layer |
| `COMMIT` | `commit_transaction()` | Completes the innermost layer |
| `ROLLBACK` | `rollback_transaction()` | Discards the innermost layer |

Each returns a `TransactionResult` whose `action` is `begin`, `commit`, or
`rollback`, whose `success` is true, and whose `transaction_depth` is the
remaining depth after the operation. A failure raises an exception rather than
returning `success=False`. Committing or rolling back without an active layer
raises `InvalidSQLStatementError`.

Manual `BEGIN`, `COMMIT`, and `ROLLBACK` inside `Database.transaction()` raise
the public `TransactionScopeError` before changing any layer. The same guard
applies to SQL and direct methods. The exception exposes `action` and
`transaction_depth`. Catching it inside the scope leaves staged work and its
lock intact; letting it escape rolls back that scope normally.

Use another `with db.transaction():` block to nest managed scopes. A managed
scope inside an existing manual transaction also works: its success merges
into the manual parent, which still needs an explicit commit or rollback after
the managed scope exits. A failed final outer commit releases the managed
scope's control guard, so manual retry or rollback remains available outside
the context while the unpublished transaction and lock stay active.

Each context records its own layer identity and depth. If low-level component
calls replace or add layers unexpectedly, normal exit raises
`TransactionScopeError` with `action="exit"` instead of committing a different
layer. Cleanup discards only layers owned by that scope; any remaining layers
must be resolved explicitly. Direct component mutation remains outside the
public transaction contract.

## Atomicity and visibility

A failed modifying statement leaves no partial row, schema, index, or constraint
changes. Inside an explicit transaction, a statement failure preserves earlier
successful work. Catching that failure allows later statements to run in the
same transaction. Letting it escape a managed scope rolls back the scope.

The owning handle reads its staged changes. Competing operations wait for the
outer transaction to finish, or fail at their configured lock timeout. After a
successful outer commit, existing and fresh handles see the complete committed
data and schema at their next operation. Rollback discards unpublished changes
before another operation can acquire the lock.

`CREATE TABLE`, `DROP TABLE`, `CREATE INDEX`, `DROP INDEX`, and public
primary-key creation participate in the surrounding transaction. They do not
implicitly commit it. Rollback restores the previous data and schema together.

## Nested transactions

Nested transactions are unnamed savepoints. Inner commit merges that layer into
its parent; it does not persist an independent commit. Outer rollback discards
work from already committed inner layers. Inner rollback discards only that
layer, leaving its parent usable. Only the outer commit publishes to disk.

The same rules apply to nested managed scopes. If an inner body exception is
caught outside that inner scope, the parent can continue. If it escapes the
outer scope too, the outer scope rolls back. Named SQL savepoints and independent
nested durable transactions are not supported.

## Read-only work

`SELECT` outside an explicit transaction acquires the exclusive lock and
refreshes committed state without persisting a write. A transaction containing
only reads holds the same exclusive lock until completion. It preserves logical
data, but there is no enforced read-only transaction mode or concurrent shared
reader mode.

Currently an outer commit persists even an empty or read-only transaction. It
can create a backup, advance the stored revision, wait for a write lock, or fail
because another handle committed. These side effects are implementation limits,
not a requirement for future read-only transactions. Use ordinary reads when a
transaction scope is unnecessary; do not assume that read-only commit avoids I/O.

## Commit outcomes

These names describe outcomes, not additional result classes:

| Outcome | Meaning | Handle and transaction state |
|---|---|---|
| `committed` | An autocommit statement or outer commit returned successfully | Complete changes are published; no explicit layer remains |
| `not_committed` | Validation or persistence failed before file replacement | Live file stays unchanged; explicit work and its lock remain available for retry or rollback, while autocommit discards the failed statement and releases its lock |
| `indeterminate` | Replacement completed but a later save step failed | `IndeterminateCommitError` ends the outer transaction and disables the handle |

An inner `TransactionResult(success=True)` only confirms completion of that
savepoint. It says nothing about a durable outer commit.

After a transient prepublication I/O failure, fix the cause before retrying an
explicit commit, or call `rollback_transaction()` to discard it. A managed
scope whose final commit failed also leaves that outer transaction active.
Handle the exception outside the scope before choosing retry or rollback.
Resolve it promptly, because competing operations remain excluded.

Persisted revision guards remain in place for low-level storage and unlocked
access. If `ConcurrentWriteError` reports a stale revision, retrying the same
commit cannot resolve that conflict. Roll back the explicit transaction, open
a new handle, and re-evaluate the entire application operation against current
data. Do not reload internal storage underneath a pending transaction or
blindly retry a non-idempotent operation. Cooperating public operations with
locking enabled normally serialize instead of producing revision conflicts.

After `IndeterminateCommitError`, do not retry on the affected handle. Queries,
mutations, and new transactions are rejected. `close()` remains available.
The owning context can read the getter-only storage `revision` and
`schema_version` for diagnostics. These loaded values can precede the attempted
generation or reflect a later publication stage. They do not refresh the file.
Open a new handle and inspect persisted state before deciding what to do next.
The exception's `previous_revision` and `attempted_revision` identify generations,
not unique transaction IDs. Reopening cannot prove survival across power loss.
Failure publishing committed state to memory or releasing a lease after file
publication also reports an uncertain outcome and disables the affected handle.

## Ownership, locking, and lifecycle

A handle belongs to the thread and process that created it. Cross-thread or
inherited post-fork use raises `DatabaseOwnershipError`. Create a separate
handle in each thread or process that needs database access. Forked children
close inherited lock descriptors without unlocking the parent's transaction,
so a surviving child cannot keep a dead parent's lease alive.

The outer `BEGIN` acquires the exclusive file lock and refreshes committed
state before exposing a transaction view. It retains that lock through outer
commit or rollback. Nested savepoints and persistence/recovery helpers reuse
the owned lease. A rejected `close()` or retryable commit failure retains it;
successful completion, uncertain publication, abandonment, and process exit
release it.

Standalone public reads, schema inspection, query planning, and autocommit
writes hold the same exclusive lock across refresh, validation, execution, and
publication. Schema and query-plan caches are invalidated when a different
generation is loaded. Refresh compares both revision and a content fingerprint
so restoring a backup and reusing a revision cannot leave an old view cached.
An unchanged generation retains its in-memory state and indexes. Each refresh
reads and hashes the bounded snapshot, so even indexed reads incur file-reading
work proportional to the snapshot size.

This coarse model serializes operations across the entire database, including
unrelated tables and read-only work. Opening a second handle while a transaction
is active also waits. Avoid using another handle for the same file from the
thread holding the active transaction; complete that transaction first.

`lock_timeout` is a finite non-negative number of seconds, defaulting to 30.
Zero requests an immediate attempt, whose failure raises `DatabaseLockError`.
An expired positive timeout raises its `DatabaseLockTimeoutError` subclass.
Lock-acquisition failure before publication leaves the file unchanged. Disabling
locking removes the supported concurrent-access protection.

`close()` never implicitly commits or rolls back. It raises
`ActiveTransactionError` with the active depth if work remains pending, leaving
that work intact. Successful close is currently a lifecycle check, and an idle
handle remains reusable. An uncertain handle stays disabled even after close.
Abandoning active work emits a `ResourceWarning` and discards unpublished state.

## Durability scope

Saving verifies the exact temporary-file bytes before replacing the live file.
It requires file sync and, on POSIX, successful directory sync. Windows does
not provide directory sync. Backups and checksums support validation/recovery;
neither is a substitute for transaction isolation or proof of power-loss safety.

The tested scope is the Linux and Windows local-file behavior described in the
[compatibility policy](COMPATIBILITY.md#commit-outcomes). Process-exit tests do
not simulate loss of OS caches or hardware power. Network filesystems and live
file copies are outside the durability guarantee.

## Executable contract and validation scope

[test_transaction_semantics.py](tests/test_transaction_semantics.py) exercises
the contract through SQL, public methods, result objects, public exceptions,
and reopened handles. It exercises real lock contention and injects filesystem
failures through `os.replace` and POSIX directory `os.fsync`; assertions do not
inspect internal transaction state.
[Ownership](tests/test_ownership.py), [lock](tests/test_file_lock.py),
[conflict](tests/test_concurrent_writes.py), and
[process-exit](tests/test_commit_process_exit.py) tests cover the related
platform and concurrency boundaries. The contract tests preserve logical
read-only behavior without requiring revision increments or stale reads.

[Generated transaction histories](tests/test_transaction_state_machine.py)
compare every step with an independent catalog and row model. They mix CRUD,
table and index DDL, primary-key promotion, NULL and uniqueness constraints,
manual and managed nested scopes, rejected controls, and close/reopen cycles.
Checks cover public metadata, indexed query results, and committed state after
reopening. Opaque file-byte comparisons also check that failed statements,
guarded DDL no-ops, pending transactions, and rollbacks do not publish changes.
The bounded single-handle model complements the concurrency and failure tests;
it does not simulate crashes or power loss. See
[Contributing](CONTRIBUTING.md#testing-expectations) for budgets and replay.

[Multiprocess isolation tests](tests/test_serializable_isolation.py) cover
read-modify-write histories, write skew, uniqueness races, nested exclusion,
stable predicate reads, schema refresh, revision reuse after backup restore,
and process death. [Lifecycle tests](tests/test_serializable_lifecycle.py) cover
failed refresh, uncertain publication, and abandonment. These checks cover the
coarse locking model on supported CI systems. They do not complete the broader
power-loss and release gates in the
[ACID implementation plan](assement.md#acid-compliance-implementation-plan).
