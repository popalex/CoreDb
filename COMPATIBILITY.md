# Compatibility and versioning policy

This policy describes what users can rely on while CoreDb remains pre-alpha.
It is intentionally conservative because the database payload now has an
application-level version gate, ordered migration framework, and persistent
migration audit/rollback manifest. Migrated and current candidates receive full
persisted table/row/schema and migration-manifest invariant checks before
visibility and before save.

## Release versioning

CoreDb uses semantic version numbers beginning with `0.1.0`.

- Before `1.0`, minor releases may contain breaking API, SQL-semantics, or
  storage changes. Such changes must be called out in release notes.
- Patch releases are intended to preserve documented behavior within the same
  minor line, except when a compatibility break is required to correct a data
  corruption or security defect.
- A stable `1.0` release requires a versioned payload format, tested migrations,
  a defined public API, and a documented deprecation period.

There is currently no long-term-support release line.

## Unreleased transaction isolation change

Public `Database` operations now serialize through an exclusive file lock when
`use_locking=True`. An outer transaction refreshes at `BEGIN` and holds the lock
through commit or rollback; standalone operations refresh under the same lock.
Nested savepoints reuse it. This changes read and concurrency semantics without
changing the public signatures or payload format; existing files need no new
migration.

Existing handles now observe other committed generations at their next public
operation. Ordinary concurrent writers serialize rather than requiring a stale
snapshot retry. Competing reads, writes, schema inspection, and handle opens can
wait or raise a lock timeout, including operations on unrelated tables. A failed
explicit commit before publication retains its work and exclusion until retry
or rollback. Resolve pending work before opening another handle on the same file
from the owning thread.

Refresh validates the live generation's version even for reads. A newer
unsupported payload or schema therefore raises its version error instead of
serving the old loaded view. Low-level staging with `save=False`, direct state
mutation, and locking-disabled access remain outside the isolation guarantee.
See the [transaction contract](TRANSACTIONS.md) for the full scope and costs.

## Unreleased managed-scope validation

Manual SQL and direct `BEGIN`, `COMMIT`, or `ROLLBACK` controls inside
`Database.transaction()` now raise the exported `TransactionScopeError` before
changing state. This enforces a restriction that was already documented as
unsupported and prevents a context from completing the wrong transaction layer.
The exception exposes the attempted action and active depth. Nested managed
contexts, managed scopes inside manual parents, and manual resolution after a
failed final commit remain supported. Public method signatures and the payload
format do not change, and no migration is needed.

## Unreleased WHERE consistency fixes

Qualified predicates now read both the value and its type from the named table.
This changes JOIN results that previously used a same-named column from the
main table, including filters on NULL-padded outer rows. Qualified single-table
filters remain supported.

Direct `Database.select(..., where=...)` index lookups now use the shared token
parser. SQL NULL, booleans, quoted strings, and doubled quotes have the same
meaning as in SQL execution. Malformed or trailing predicate input is rejected
instead of being treated as an index key.

`BETWEEN` now combines its inclusive bounds with three-valued AND. A false
bound determines the result even when the other bound is unknown. For example,
`NOT (number BETWEEN NULL AND 1)` selects number 2, just like its expanded
comparison. This also changes matching UPDATE and DELETE operations. Public
signatures and the payload format stay unchanged; no migration is needed.

## Unreleased detached state inspection

`StorageEngine.get_state()`, `TransactionManager.get_current_state()`, and
executor `get_current_state()` methods now return detached plain dictionaries.
Their nested rows, schema metadata, indexes, catalogs, and migration history
where present are copies. Editing a snapshot changes only that copy; it does
not write, change transaction state, or invalidate query plans. A retained
snapshot stays usable after commit, rollback, or close and does not follow
later database changes.

Storage inspection describes the loaded storage generation. Transaction and
executor inspection describe the visible transaction layer, including pending
data and DDL. Existing field shapes remain unchanged; active transaction views
contain tables, indexes, index names, and primary keys. Inspection does not
refresh another handle's writes or add a new locking guarantee.

This changes low-level aliasing and lazy-proxy identity. Use ordinary Database
operations to make changes, rather than editing inspection results. Explicit
inspection copies the visible state; internal execution keeps private live
views and lazy copy-on-write. Raw component attributes and explicit low-level
mutation helpers remain provisional and outside the transaction guarantee.
Public SQL behavior and the payload format stay unchanged; no migration is
needed.

## Unreleased storage collection boundary

`StorageEngine.tables`, `indexes`, `index_names`, `primary_keys`, and
`migration_history` now expose detached collection copies through getter-only
properties. Nested edits affect only the returned copy. Assigning or deleting
one of these attributes raises `AttributeError`. Reads now enforce the storage
handle's ownership and uncertain-outcome checks before returning data.

These properties describe loaded storage state, including its committed base
while an ordinary transaction is pending. Retained collections do not follow
later writes. Each read copies that collection, without refreshing the file or
adding a locking guarantee. Normal engine execution uses private live fields;
schema validation also binds the private state getter rather than copying an
inspection snapshot on every query.

The explicit low-level `set_state()` helper now copies supplied state before
adoption, so later edits to the input cannot alter loaded storage. It remains
an unsupported staging helper for application writes: it neither validates a
complete candidate nor persists or provides Database transaction semantics.
Use ordinary Database operations for application changes.

This changes low-level aliasing, assignment, and cross-context reads. Other raw
component state and explicit mutation helpers remain provisional. SQL APIs and
the payload format stay unchanged, and no migration is needed.

## Unreleased transaction stack inspection

`TransactionManager.transaction_stack` now returns a detached plain list of
savepoint frames through a getter-only property. Editing the list, its frames,
or nested pending data and metadata changes only that copy. Assignment and
deletion raise `AttributeError`. Reads check handle ownership and reject an
uncertain storage generation before copying.

Frames describe pending modifications at the instant of inspection. Use
`get_current_state()` for the merged visible database state. Retained frame
snapshots remain usable after commit, rollback, or close and do not follow later
changes. Inspection does not start or finish a scope, release its lock, or
refresh another handle's writes.

Engine control, lazy views, managed scope identity checks, and abandonment use
the private stack. Ordinary BEGIN and reads retain lazy copy-on-write behavior.
Use `transaction_depth()` or `is_in_transaction()` for lifecycle checks. Their
ownership checks and availability after an uncertain commit are unchanged.

This changes provisional stack aliasing, assignment, and cross-context access.
Other component state and explicit low-level mutation helpers remain outside
the transaction guarantee. SQL transaction APIs and the payload format stay
unchanged, with no migration needed.

## Unreleased storage metadata boundary

`StorageEngine.revision` and `schema_version` are now getter-only integer
properties. Assignment and deletion raise `AttributeError`, and reads require
the owning thread and process. Engine publication, migration, and transaction
cleanup use private metadata fields.

The owning context can still read these diagnostics after an uncertain commit.
They describe loaded memory without refreshing the file. A directory-sync
failure can leave the previous revision loaded. A later publication or lock
release failure can leave the incremented revision. Use the exception's
previous and attempted revisions and reopen to inspect persisted state before
deciding how to proceed.

`set_state()` validates the effective revision and schema version before
adopting any copied state. Revisions require an exact nonnegative integer.
Schema versions pass the existing compatibility gate. Malformed metadata raises
`CorruptionError`, and an unsupported future schema raises
`UnsupportedDatabaseSchemaVersionError`. These failures preserve all loaded
fields and file bytes. Omitted metadata retains its loaded value. The helper
remains low-level staging without full candidate validation or persistence.

This changes provisional scalar assignment, cross-context reads, and invalid
staging behavior. SQL APIs and the payload format stay unchanged. No migration
is needed. Component replacement and explicit low-level mutation helpers remain
outside the transaction guarantee.

## Supported environments

| Component | Support level |
|---|---|
| CPython 3.11, 3.12, and 3.13 | Tested in CI |
| CPython 3.14 and alternative interpreters | Unsupported until added to CI |
| Linux | Tested in CI on Python 3.11 through 3.13 |
| Windows | Tested in CI on Python 3.12; directory sync is not provided |
| macOS | Best effort; not tested in CI |
| `msgpack` 1.2.x | Supported runtime dependency |

Support means that the test suite is expected to pass. It does not make CoreDb
suitable for production or critical data.

## Recovery read failures

Corruption detection, automatic recovery's live-file check, backup selection,
and diagnostic reads propagate `OSError`, including permission and I/O failures.
Only `FileNotFoundError` during the initial metadata probe counts as a missing
path. A failure opening or reading an existing file is not evidence of corruption
and does not authorize restoring an older backup.

An unreadable newest backup stops selection rather than falling back to an older
generation. Failure revalidating the chosen backup also propagates before the
restore begins. These failures preserve live and backup contents; callers can
resolve the I/O problem and retry. Recovery still skips candidates with confirmed
corruption, and explicit recovery of a missing database remains supported.

## Public Python API

The names exported by `coredb.__all__` are the intended public Python API.
Documented result objects and exception classes are part of that API.
`QueryResult` tuple views preserve projection order and duplicate labels.
Dictionary-style views require unique labels, return fresh dictionaries, and
raise `DuplicateResultColumnError` rather than silently dropping a duplicate.

Attributes exposing internal components, including `Database.storage`,
`Database.transactions`, executors, parser objects, and their mutable state,
are provisional low-level interfaces. Backup and recovery examples currently
use some of these interfaces because no dedicated administrative facade exists;
their signatures may change in a pre-1.0 minor release.

Before `1.0`, callers should pin an exact CoreDb version and avoid depending on
undocumented modules, mutable state layout, exception messages, or parser
implementation details.

Explicit transaction scopes should use `Database.transaction()`. Normal exit
commits, body failure rolls back that nested scope, and nested contexts have
unnamed-savepoint semantics. A persistence failure before file replacement
leaves the unpublished outer transaction active for explicit retry or rollback.
An uncertain outcome after replacement ends that transaction and disables the
handle as described below.

The [transaction contract](TRANSACTIONS.md) specifies autocommit, nested
savepoints, transactional DDL, read-only limitations, commit outcomes, ownership,
and coarse serializable isolation when locking is enabled on a supported local
filesystem.

When backups are enabled, successful pre-write backup creation is mandatory.
A backup failure aborts the candidate write; retention cleanup failure may be
logged after a valid new backup exists.

Persisted input is bounded by `max_database_size_bytes` (256 MiB by default)
and `max_total_rows` (1,000,000 by default). The same limits apply to live
files, saves, migrations, and recovery candidates. A policy rejection raises
`DatabaseResourceLimitError`; it is not classified as corruption and does not
authorize automatic replacement of the live file.

## Commit outcomes

Saving writes and flushes a temporary file and requires successful file `fsync`.
Before replacing the live database, it reads back the temporary file within the
configured size limit and compares every byte with the serialized, validated
candidate. This check also runs when checksums are disabled. A mismatch raises
`CorruptionError`; a short write or read failure raises an I/O error, and an
oversized temporary file raises `DatabaseResourceLimitError`. These failures
remove the temporary file without publishing its contents. Read-back adds one
bounded file read per save and does not prove that hardware persisted the data.

On POSIX, saving also requires successful directory open, `fsync`, and close.
Failure before successful replacement leaves
the live file unchanged. Explicit transactions remain available for retry or
rollback; autocommit discards its unpublished statement changes.

If replacement succeeds but the remaining save steps fail, CoreDb raises
`IndeterminateCommitError`. The new generation may already be visible, so the
operation must not be retried automatically. The exception exposes `filename`,
`previous_revision`, and `attempted_revision`; its initial cause preserves the
underlying failure. Revisions identify generations, not unique transactions or
idempotency keys.

An uncertain outer commit ends the transaction. The affected handle rejects
queries, mutations, new transactions, and storage reloads. `close()` and
transaction-depth inspection remain available, but closing does not make the
handle reusable. Open a new `Database` instance and inspect persisted state
before deciding whether further action is needed. Reopening shows the current
file contents; it does not prove survival across a future power failure.

Windows uses file `fsync` and replacement without directory sync. No Windows
directory-durability or power-loss guarantee is made. POSIX filesystems must
support directory sync for saves to report success. Fault-injection and reopen
tests cover these error paths. Subprocess tests also exit without Python cleanup
after temporary-file creation, file sync, candidate read-back, replacement,
directory-sync return, and commit acknowledgement. Fresh processes verify the
complete expected generation and can acquire the lock for another write.

These tests cover process exit on the CI hosts, not loss of OS caches or power.
Temporary files left by an interrupted writer are neither promoted nor removed
automatically; reopening uses the live database file.

Backup-copy subprocess tests exit after name reservation, a partial copy, a
complete copy, and backup return during explicit and autocommit writes. The live
generation and existing backups remain unchanged. Empty or partial backup files
can remain under their timestamped names; recovery validates and skips them,
selecting the newest complete valid backup. Retrying an ordinary open preserves
the healthy live generation even when an incomplete backup is newer.

Migration subprocess tests cover payload versions 0, 1, and 2 at 17 publication
and rollback boundaries, including backup verification and validation after
replacement. Reopening preserves a published migration or migrates the intact
original, without duplicating its audit record. The tests verify rollback-backup
bytes, audit references, and a subsequent write from a fresh process. Exits
after backup reservation and partial copying preserve the original payload;
reopening creates a complete rollback backup before publishing its migration.

Recovery subprocess tests cover automatic and manual restoration of corrupt or
missing files, plus automatic recovery during database open. Exits interrupt
corrupt-file preservation, recovery-file creation and copying, file sync,
candidate validation, replacement, directory-sync return, and acknowledgement.
Before replacement the live path remains corrupt or missing; afterward it
contains the exact selected backup. A fresh process skips a newer truncated
backup and completes or repeats recovery without changing the restored revision.
It verifies rows, schema, indexed queries, backup bytes, repeated recovery, and
a subsequent durable write. Interrupted recovery files and saved corrupt-file
copies remain untouched; they are not promoted as backup candidates.

Backup and recovery process-exit tests do not simulate power loss or prove that
OS caches have reached persistent storage.
This contract does not change the file format or establish power-loss durability.

## SQL compatibility

CoreDb implements its own documented SQL subset. It is not a compatibility
layer for SQLite, PostgreSQL, MySQL, or another database backend. Behavior that
is not documented and tested by CoreDb must not be inferred from another SQL
engine.

Positional parameter binding is implemented for INSERT values, UPDATE
assignments, and WHERE predicate values in SELECT, UPDATE, and DELETE through
`Database.execute(sql, params)`. Placeholders cannot replace identifiers or
other statement structure, and parameters for DDL are rejected. Statement
structure assembled from untrusted input remains unsafe. Supported identifiers,
scalar types, `NULL` behavior, joins, ordering, and transactions may be narrower
than standard SQL.

SELECT and DELETE statements use the token parser, including quoted
identifiers, strict statement boundaries, and structural predicate ASTs.
SELECT retains CoreDb's restricted projection, JOIN, ordering, and pagination
subset. CREATE/DROP TABLE and INDEX also use the token parser with CoreDb's
restricted type and column-constraint grammar.

## On-disk format compatibility

The checksum envelope identifies the MessagePack container. The application
payload independently stores `payload_version`; current CoreDb writes version
3, accepts legacy unversioned payloads as version 0, and rejects newer versions
with `UnsupportedDatabaseVersionError` without automatic recovery or overwrite.
Payload v3 also stores independent logical `schema_version=1`; newer logical
schemas raise `UnsupportedDatabaseSchemaVersionError` under the same no-recovery,
no-overwrite rule. Direct `RecoveryManager` corruption checks, diagnostic reports,
and automatic recovery also propagate these version errors. An unsupported live
file is not corruption and must not be replaced with an older supported backup.
Legacy v0, v1, and v2 payloads are migrated in order to a
disposable v3 candidate.
Under an exclusive lock, CoreDb creates and verifies an original-generation
backup, publishes v3 through the normal fsync/replace protocol, and
reopens/validates the exact expected state. Post-publication validation failure
restores the verified original. If saving raises `IndeterminateCommitError`,
opening fails without restoring over the published generation; the verified
backup remains available for explicit recovery. Successful publication appends
a validated manifest record containing a unique migration ID, source/target versions and
revisions, UTC timestamp, rollback backup basename, and exact backup SHA-256.
Backup retention remains separately configurable, so the audit record can
outlive the physical rollback copy. Therefore:

- payload versions 0, 1, 2, and 3 with logical schema 1 are readable by the
  current development line;
- forward and backward compatibility between releases is not guaranteed;
- backup restore validates both integrity and supported payload version;
- opening the only copy of a database with a different CoreDb version is
  unsupported.

Use this upgrade procedure between CoreDb releases:

1. Stop every process that can access the database.
2. Record the currently installed CoreDb version.
3. Make and separately verify at least one copy of the database and its backups.
4. Test the new CoreDb version against a disposable copy.
5. Close and reopen the copy, then verify schema, row counts, constraints,
   indexes, and representative queries.
6. Retain the old package and untouched backup until the upgrade is accepted.

If validation fails, restore the untouched copy with the original CoreDb
version. Do not rely on an in-place downgrade.

## Deprecation and compatibility changes

When practical, a public API scheduled for removal will be documented for at
least one minor release before removal. Immediate changes remain possible for
security, data-loss, or corruption defects. Every release that changes public
behavior or persisted data must describe the change and required user action.

Compatibility bugs and migration concerns should be reported through GitHub
issues. Suspected security vulnerabilities must follow [SECURITY.md](SECURITY.md).
