# CoreDb Production-Grade Code Review

## 1. Executive summary

CoreDb is a well-tested educational embedded database, but it is not production-ready as a durable or concurrently accessed database platform.

The modular split—storage, transactions, indexes, parsing/planning, validation, and executors—is a good foundation. File handles and locks generally use context managers, writes use same-directory temporary files, and the test suite is substantial.

However, focused verification found several failures that can cause lost writes, unreopenable databases, broken constraints, incorrect query results, and memory/disk divergence:

- Numeric or nullable indexes make a persisted database fail to reopen.
- Two `Database` instances silently overwrite one another’s committed changes.
- A failed commit removes the transaction and mutates in-memory state even though disk persistence failed.
- Batch INSERT and multi-row UNIQUE updates are not atomic.
- Query-plan caching returns wrong results for string literals differing only by case.
- JOIN results vary by chosen algorithm and mishandle `NULL`, empty tables, and `SELECT *`.
- Parameter binding is absent; the regex parser cannot safely represent ordinary strings.
- Backup discovery fails for the relative paths used throughout the README.
- The transaction stack and database state have no thread or process ownership.

Verification:

- 707 tests passed, 3 skipped.
- Measured line coverage: 87%.
- Two auto-recovery integration tests are deliberately skipped.
- Several test functions are silently overwritten by duplicate names.
- No existing repository files were changed during the review.

Production-readiness score: **3/10**.

The project cannot approach 10 until persistence is recoverable and versioned, writes are atomic, concurrency either works or is explicitly rejected, SQL parsing/binding is structurally safe, and the critical failure paths are covered by restart, fault-injection, and multiprocess tests.

### Remediation status

The review above is the original baseline. The following findings have since
been implemented and independently committed; unresolved findings remain open
and this status does not imply that the project is production-ready.

| Finding | Status | Commit | Verification added |
|---|---|---|---|
| C1 — persisted numeric/nullable indexes | ✅ Done | `d94aeb0` | Restart tests for integer, nullable, boolean, and float indexes |
| C2 — multi-instance lost writes | ✅ Done | `de7b79b` | Typed revision conflicts plus deterministic two-process coverage |
| C3 — failed commit publication/durability | ✅ Done | `2f6852c`, `c875e6a` | Persistence-failure injection and retryable transaction-state regression |
| H1 — non-atomic DML and whole-table constraints | ✅ Done | `7c982c0` | Failed batch INSERT and multi-row UNIQUE update rollback tests |
| H2 — case-distinct literals alias in plan cache | ✅ Done | `ca504ef` | Case- and whitespace-distinct cache-key regressions |
| H3 — algorithm-dependent JOIN results | ✅ Done | `f141915` | NULL, wildcard, ambiguity, and empty-side JOIN regressions |
| Transactional index deletion noted in section 6 | ✅ Done | `2f6852c` | Drop-one-of-several-indexes transaction test |
| H4a — quote-aware typed tokenizer foundation | ✅ Done | `e80dafc`, `4cdf09c` | Typed token, literal-preservation, escaping, source-span, placeholder, malformed-input, and statement-boundary tests |
| H4b — typed scalar AST and tokenized INSERT parsing | ✅ Done | `1dcf9a7`, `451881a` | Typed literals/placeholders, quoted values and identifiers, multi-row input, exact cache keys, malformed tails, and execution regressions |
| H4c — structural INSERT parameter binding | ✅ Done | `90db037`, `eba0653` | Exact arity/type validation, fresh bound ASTs, multi-row ordering, injection-shaped strings, value-free caches/default logs, and failure atomicity |
| H4d — tokenized UPDATE assignments and structural SET binding | ✅ Done | `6e9f4fa`, `cd8a4ea` | Complex literals, quoted identifiers, exact arity, fresh ASTs, structural plans, value-free default logs, cache reuse, and failure atomicity |
| H4e — token-stream WHERE expression parser | ✅ Done | `14ec9d6`, `9aabdae` | Precedence, grouping, NOT, comparisons, LIKE/IN/BETWEEN, typed and escaped literals, qualified identifiers, malformed input, and evaluator compatibility |
| H4f — structural WHERE parameter binding | ✅ Done | `565ba94`, `0f5ce7e` | Source-ordered SELECT/UPDATE/DELETE predicate binding, complex operators, exact arity, injection-shaped strings, bound NULL provenance, value-free plans/default logs, cache reuse, and failure atomicity |
| H4g — tokenized DELETE statement parser | ✅ Done | `be1b18d`, `a21fb88` | Quoted identifiers, exact literal preservation/cache separation, structural predicate ASTs, strict statement boundaries, malformed-input rejection, and execution atomicity |
| H4h — tokenized SELECT statement parser | ✅ Done | `ae75ac9`, `351c398` | Projections, joins, predicates, ordering, pagination, quoted identifiers, exact cache separation, strict boundaries, malformed-input rejection, and execution compatibility |
| H4i — tokenized CREATE/DROP statement parser | ✅ Done | `a042ec1`, `9859652` | Table/index DDL, quoted identifiers, typed column constraints, strict boundaries, malformed-input rejection, full quoted-identifier lifecycle, and schema atomicity |
| SQL diagnostic redaction from sections 7/12 | ✅ Done | `48e43f7`, `ac51a34` | Default operation/timing/fingerprint logs, explicit value-logging opt-in, value-free parser/schema/constraint/type errors, and cache/WHERE diagnostic redaction |
| Bounded persisted input from sections 10/12 | ✅ Done | `1188126`, `7a52d64` | Configurable pre-read/pre-publish file-size and total-row ceilings, typed policy failures outside corruption recovery, identical recovery-candidate enforcement, boundary tests, and failure-atomic saves |
| H5 — shared-instance thread/process ownership | ✅ Done | `350df33`, `2c2791e` | Cross-thread, direct-storage, and fork-inheritance rejection tests |
| H6 — backup/recovery mechanics | ✅ Done | `bf3a962`, `d40c80d`, `1db1e06`, `c2bd9bb` | Relative paths, unlimited retention, payload validation, exclusive atomic auto/manual restore, and failure injection |
| Mandatory pre-write backup policy from H6 | ✅ Done | `7ef0b61`, `8e1866a` | Backup failure aborts autocommit and explicit commits before publication; disk/live state and revision remain unchanged, explicit commits stay retryable, and retention cleanup is separated |
| Versioned application payload envelope | ✅ Done | `ca7221d`, `45b2571` | Current v1 writes, legacy v0 loading and next-write upgrade, future-version rejection without auto-recovery or overwrite, and recovery-candidate validation |
| Ordered disposable-copy payload migrations | ✅ Done | `3e0563e`, `d09e0b6` | Registry-driven exact version steps, v0 normalization, deep-copy isolation, idempotent current preparation, candidate-shape validation, and typed failure without source mutation |
| Strict persisted-state invariant validation | ✅ Done | `bc42b55`, `3a7e6ac` | Table/column metadata, scalar row shapes/types, NULL/UNIQUE/primary-key constraints, global key mapping, index references, pre-save validation, and no partial publication on failed load/save |
| Durable migration publication | ✅ Done | `0f1a787`, `1848d70` | Exclusive-lock publication, verified original-generation backup, revision guard/advance, fsync/replace commit path, exact post-reopen validation, rollback on validation failure, and concurrent-opener coalescing |
| Persistent migration audit/rollback metadata | ✅ Done | `6b8058d`, `549e66b` | Payload v2 migration history with unique IDs, source/target versions and revisions, UTC timestamps, rollback backup basenames and SHA-256 links, strict manifest validation, v0/v1 fixtures, and reopen idempotency |
| Independent logical schema version from section 11 | ✅ Done | `13a1980`, `b6cc702` | Payload v3 with separately validated schema v1, ordered v2 migration, v0/v1/v2 compatibility fixtures, future-schema rejection without recovery/overwrite, recovery validation, and strict missing/malformed metadata checks |
| Exception-safe transaction lifecycle from section 5 | ✅ Done | `328db83`, `6f58280` | Public synchronous context manager, normal commit/reopen, body and BaseException rollback, nested unnamed-savepoint behavior, full inner-layer unwind, and retryable outer commit failure |
| Existing-data primary-key creation from section 6 | ✅ Done | `c18bf5a`, `2b2b4e6` | Pre-mutation NULL/duplicate/type validation, synchronized column/global metadata, row ordering with secondary-index rebuild, persistence/reopen, existing-key rejection, and transaction rollback atomicity |
| Mutable `insert_row` default from section 4 | ✅ Done | `0cd55c6`, `065b447` | Public/executor signatures use `None`, repeated omitted-value failures are isolated, caller lists remain unchanged, and failed direct calls leave state/revision/transaction depth untouched |
| Duplicate CREATE TABLE models from section 4 | ✅ Done | `9d69c68`, `2d21528` | One `CreateTableQuery` definition, explicit five-field `ColumnSchema` tuple contract, matching parser annotation, removal of dead `ColumnDefinition`, and parser/import/representation identity tests |
| Test collection integrity from section 15 | ✅ Done | `6190037` | Restored the shadowed UNIQUE-success test, removed weaker duplicate index tests, repaired the malformed tuple assertion, and added repository-wide duplicate-name and SyntaxWarning compile guards |
| QueryResult duplicate/mutation semantics from section 4 | ✅ Done | `216692e`, `63b0ac0` | Immutable internal tuple snapshots, fresh dictionary views, lossless duplicate-label tuple access, typed rejection of every lossy mapping path, SQL duplicate-projection coverage, and preserved list/tuple compatibility |
| Direct schema API cache invalidation from section 4 | ✅ Done | `09efd52`, `b7780dc` | Successful direct create/drop table, primary-key, and index mutations advance the cache generation exactly once; failures preserve populated caches, rollbacks remain safely empty, and drop/recreate cannot reuse an old-shape plan |
| Predicate-free DELETE semantics from section 7 | ✅ Done | `a0deed6`, `07aa3fb` | SQL and direct API deletes without a filter remove every row; reopen durability, secondary-index reset/reuse, explicit commit/rollback, and empty-table result counts are covered |
| SQL NULL predicate semantics from section 7 | ✅ Done | `cfe55bf`, `361bfac` | Tokenized `IS NULL`/`IS NOT NULL`, ordinary comparison and `IN` unknown propagation, three-valued `AND`/`OR`/`NOT`, bound NULL, quoted/qualified columns, DML filtering, malformed input, and plan rendering are covered |
| Immutable CI action references from section 16 | ✅ Done | `574a519`, `3e05e6c` | Every external action in both workflows is pinned to a verified 40-character commit, including the released pytest-results-action v0.9.0; a repository guard rejects mutable action and container references |
| Plan/parser/WHERE cache literal retention from section 7 | ✅ Done | `e03d5cb`, `8c49443` | Parsed queries admit only value-free structures, plan caches reject literal-bearing predicates and use opaque full SHA-256 keys, raw direct-API WHERE clauses are not retained, and parameterized template reuse remains covered |
| Unified lock exception hierarchy from section 13 | ✅ Done | `a025cc7`, `e161c5b` | Public `DatabaseLockError`/`DatabaseLockTimeoutError` now back the legacy storage names by identity, remain catch-compatible with formatted filename/timeout metadata, and distinguish immediate non-blocking failure from elapsed timeout |
| Null-shaped string conversion from section 14 | ✅ Done | `809af90`, `5ac6bd5` | Quoted SQL, direct, and bound `"NULL"` strings remain exact data distinct from actual null; literal/bound updates, predicates, constraints, incompatible numeric casts, and reopen durability are covered |
| Exact finite numeric conversion from section 14 | ✅ Done | `59710b8`, `9d1c8cd` | Fractional-to-integer truncation, NaN/infinity storage and boolean coercion, and float overflow are rejected through project exceptions; exact integral floats remain supported, failed DML is atomic, and persisted non-finite floats fail invariant validation |
| Installed package artifact gate from section 16 | ✅ Done | `a3f0271`, `a7fd6d4` | CI builds exactly one wheel and sdist, installs the wheel into a clean environment, imports outside the checkout, verifies distribution/import versions and bundled configuration, and runs parameterized persistence/reopen smoke coverage |
| Stale Docker automation from section 16 | ✅ Done | `f93b565` | Removed the always-green checkout-only Docker job and the Docker Dependabot ecosystem that had no Dockerfile or container manifest; remaining CI checks correspond to real source, package, and security gates |
| Bounded join intermediates from section 10 | ✅ Done | `7c334fb`, `62a395c` | A configurable positive row ceiling rejects oversized Cartesian products before allocation and bounds every optimized join strategy through one typed public failure; exact-boundary, strategy, configuration-precedence, and read-only failure semantics are covered |
| Canonical lock identities from section 9 | ✅ Done | `bf050e5`, `3d484e2` | Relative, user-expanded, absolute, and symlink database paths resolve to one storage and lock identity; alias contention, canonical diagnostics, symlink preservation, and reopen durability are covered |
| Planned ordinary SELECT index access from sections 3/10 | ✅ Done | `429ee62`, `663144a` | Equality and indexed-AND plans reduce candidates before full predicate evaluation; cached bound values, no-match behavior, transactional overlays, stable row order, and malformed-index fallback are covered |
| Strict configuration validation from the prioritized action plan | ✅ Done | `fe62ee9`, `b441200` | Config objects, dictionaries, JSON, and explicit overrides share exact boolean/numeric/range validation; missing/unknown keys, non-finite timeouts, coercion-shaped values, zero boundaries, unsupported sources, and pre-open failure semantics are covered |
| Windows CI and supported-OS metadata from sections 15/16 | ✅ Done | `85b9ba0`, `a23ce54`, `03556ed` | A pinned Windows/Python 3.12 job runs the complete suite including the native lock path with JUnit reporting; a repository contract protects the gate and package metadata advertises only gated Linux/Windows systems |
| Coarse-clock backup uniqueness exposed by Windows CI | ✅ Done | `a953be5`, `c285d0e` | Backup names retain sortable microsecond timestamps but are atomically reserved and advanced on collision, preventing rapid or concurrent backup overwrite; frozen-clock, retention, recovery, and canonical-path behavior are covered |
| Explicit nullable row shapes from section 14 | ✅ Done | `6a1cb07`, `e5d492b` | New SQL/direct rows initialize every schema column and legacy payloads normalize on disposable load/save copies; nullable indexes, transactions, reopen persistence, current-version compatibility, and missing NOT NULL rejection are covered |
| Active transaction lifecycle reporting from section 5 | ✅ Done | `1404756`, `9f6a2a6`, `621e8db`, `31879ef` | `close()` rejects active nested transaction layers without mutation through a public typed error, while abandoned handles warn and discard only unpublished state; reuse, context completion, subprocess-shutdown durability, idle finalization, and owner enforcement are covered |
| Public `Database.execute()` result union from section 4 | ✅ Done | `c700ba6`, `02ed11a` | Exported `ExecutionResult` and `ExplainResult` replace the `Any` return annotation and expose every SELECT, DML, DDL, transaction, and EXPLAIN variant; type introspection and representative runtime operations are covered |
| One-to-one index name/catalog identity from sections 6/17 | ✅ Done | `fa90bf4`, `f5ad132`, `91274bf`, `ee8ec5f` | New index names and `(table, column)` targets are unique and SQL DROP qualifiers are enforced without mutation; historical shared aliases retain physical data until the last drop, dangling aliases remain removable, and SQL/direct, cache, transaction, reopen, and repair paths are covered |
| Table DDL existence guards from section 6 | ✅ Done | `08aef9a`, `9297a4f`, `c76788b`, `879423f` | Tokenized `CREATE TABLE IF NOT EXISTS` and `DROP TABLE IF EXISTS` expose explicit created/dropped flags; guarded no-ops preserve files, revisions, transaction depth, and plan caches, while success, strict defaults, direct APIs, rollback, commit, and reopen are covered |
| Index DDL existence guards from section 6 | ✅ Done | `5e93145`, `07401de`, `ba9ec10`, `ae5a7cc` | Tokenized `CREATE INDEX IF NOT EXISTS` and `DROP INDEX IF EXISTS` expose explicit created/dropped flags with exact-identity semantics; no-ops preserve files, revisions, transaction depth, and plan caches, while conflicts, wrong-table qualifiers, strict defaults, direct APIs, rollback, commit, and reopen are covered |
| Enforced line-coverage CI floor from sections 15/16 | ✅ Done | `d95b768`, `e9153a9` | A dedicated Linux/Python 3.12 job measures the complete suite against only the `coredb` package and fails below the measured 89% floor; repository contracts pin the source scope, threshold, precision, runtime, dependency, commands, and required-gate behavior |
| Enforced Python lint checks from section 16 | ✅ Done | `885d06c`, `f4fc192`, `d82283c`, `a0aa4b2`, `85d5e50` | A Linux/Python 3.12 CI job runs Ruff on `coredb` and `tests` with Python 3.11 as the target and the `E4`, `E7`, `E9`, and `F` rules enabled; existing findings are resolved, intentional equality checks retain narrow suppressions, and a repository test checks the configuration and CI job |
| Test artifact isolation from section 15 | ✅ Done | `d76c418` | Each test runs in a separate temporary working directory; checkout-wide wildcard cleanup is removed, a subprocess regression covers repeated filenames and preserves a pre-existing checkout file, and two simultaneous full-suite runs pass |
| Directory-sync commit outcomes from section 13 and ACID Phase 3 | Done | `4484690` | Fault injection before and after replacement covers retryable unpublished state, typed uncertain outcomes, disabled handles, explicit/nested/autocommit and DDL paths, direct storage, descriptor cleanup, reopen state, and migration backup preservation |
| Written-candidate verification from ACID Phase 3 | Done | `4444221` | Reject short writes and read back exact serialized bytes before replacement; damaged, oversized, unreadable, and valid-but-wrong-generation candidates preserve existing data and retryable transactions, including migrations |
| Writer process exit from ACID Phase 5 | Done for ordinary commits | `db3ec72` | Abrupt exits at six commit boundaries cover explicit multi-operation and autocommit writes; fresh processes verify complete rows, schema, indexed results, and revision, then persist another write to prove lock release |
| Migration process exit from ACID Phases 4/5 | Done for publication and rollback | `40bbd4e` | All three legacy payload versions exit at 15 boundaries; fresh-process checks preserve complete generations, exact backups, audit references, idempotent reopening, and another successful write |
| Unsupported live versions in direct recovery from H6 and ACID Phase 4 | Done | `4ddadec` | Direct automatic recovery, corruption detection, and diagnostic helpers propagate payload/schema version errors; checksummed and raw files retain exact live and backup bytes without creating recovery artifacts |
| Recovery read-error classification from H6 and section 13 | Done | `cced14c` | Open/read and metadata failures propagate without restoring older data; backup selection/revalidation and diagnostic failures preserve original exceptions, exact file bytes, released locks, and subsequent recovery of confirmed corruption |
| Interrupted backup copying from ACID Phases 3/5 | Done for process exit | `2c6dd4c` | Explicit/autocommit writes exit after backup reservation, partial/complete copying, and backup return; migration versions 0/1/2 also exit during backup creation, with complete live generations, unchanged prior backups, validated recovery selection, audit links, and subsequent writes checked in fresh processes |
| General recovery process exit from ACID Phases 3/5 | Done for process exit | `d92c999` | Automatic/manual restore of missing or corrupt files and open-time recovery exit during corrupt-file preservation, temporary-file creation/copy/sync/validation, replacement, directory-sync return, and acknowledgement; fresh processes verify complete generations, skipped truncated backups, retained artifacts, idempotent recovery, and subsequent writes |
| Executable transaction specification from ACID Phase 0 | Done for the current contract | `75568fc` | A standalone transaction contract and 46 public API cases cover mixed data/schema commits, unnamed savepoints, statement failures, read-only logical state, primary-key promotion, I/O retry/rollback, uncertain outcomes, and real lock contention without inspecting internal state |
| Coarse serializable isolation from ACID Phase 2 | Implemented for the public API with locking enabled | `ef337e5`, `806ad82` | One exclusive lease covers refresh, validation, execution, and publication; outer transactions retain it through completion, nested savepoints reuse it, generation fingerprints detect restored revision reuse, and 36 new isolation/lifecycle cases cover concurrent histories, cancellation, fork, failure, and abandonment |
| Managed transaction scope ownership from ACID Phase 1 | Done | `ccc8786` | Public manual controls inside managed contexts raise `TransactionScopeError` before mutation; identity/depth exit checks protect parent layers, and 35 cases cover nested controls, lock preservation, manual parents, BaseException cleanup, and resolution after failed final commits |
| Generated consistency histories from ACID Phase 5 | Done for a bounded single-handle model | `54496df` | Hypothesis mixes CRUD, DDL, constraints, indexes, manual/managed savepoints, and reopen cycles against an independent catalog/row model; public metadata, indexed predicates, and exact committed-file preservation are checked after generated operations |
| Differential query properties from section 15 | Done for a bounded SQL subset | `1e7e5b4` | Independent predicate and JOIN models compare literal/bound SQL, direct selection, caches, indexes, NULLs, duplicates, and six JOIN variants; generated failures led to qualified value/type ownership, tokenized direct index keys, and three-valued BETWEEN fixes with persisted UPDATE/DELETE regressions |
| Detached inspection from section 4 and ACID Phase 1 | Done for inspection getters | `ae42f6f` | Storage, transaction, and executor getters return detached plain snapshots; 26 cases cover nested data/schema/index/catalog edits, migration history, transaction visibility, retained lifetime, no COW entries, and private live execution paths; raw attributes and explicit low-level mutators remain outside the guarantee |
| Storage collection boundary from section 4 and ACID Phase 1 | Done for five collection attributes | `35f6b79`, `44e9168` | Owner-checked getter-only collection copies isolate nested edits; set_state copies caller input before adoption; schema validation uses the private live callback; 28 new cases cover aliasing, assignment, ownership, uncertain outcomes, copy failures, and internal paths |
| Transaction stack boundary from section 4 and ACID Phase 1 | Done for stack inspection | `33633af` | Getter-only detached frame lists isolate inspection edits from pending data, scope ownership, and exclusion; private stack access preserves lazy reads, managed identity, retry/failure cleanup, and finalization; 20 cases cover nested edits, retained snapshots, copy failures, guards, lifecycle, and lock retention |
| Storage metadata boundary from section 4 and ACID Phase 1 | Done for revision and schema version | `731cf94` | Getter-only owner-checked diagnostics preserve uncertain-outcome inspection; private metadata drives publication and migration; set_state validates effective versions before adoption; 24 cases cover malformed/future metadata, unchanged state, defaults, retry, uncertainty, refresh, migration, and private paths |

Latest post-remediation verification: **1683 tests passed, 1 platform-specific
test skipped, with 91.51% line coverage across 5,149 statements, 4,712 covered**.
Ruff passes for `coredb`, `tests`, and `scripts`. Wheel and source distribution
builds and the installed-wheel persistence, isolation, managed-scope, query,
snapshot, storage-property, stack, and metadata smoke checks pass. The focused
two-worker metadata/storage-boundary/commit-outcome/migration/access-path/
artifact run passes 87 cases. Astra review found no implementation or test
findings, independently passed 24 new and 73 related cases, and built and
installed a fresh wheel for the updated smoke checks. The combined main suite
also passed with Ruff 0.17.6, Hypothesis 6.170.17, and coverage 7.17.4 before
their dependency PRs merged. The
auto-recovery integration tests now run. The quote-aware
tokenizer, structural INSERT/UPDATE assignment binding, and shared tokenized
WHERE parser and binding and the supported DML/DDL statement migrations are
complete. The payload has an explicit compatibility gate, ordered
disposable-copy migrations, strict persisted-state validation, and durable
migration publication with validated audit/rollback metadata, but the other
open findings in this assessment remain production blockers. Default SQL
diagnostics and execution errors no longer expose submitted literals.
Persisted files and row collections now have configurable load/save/recovery
boundaries. Payload-layout and logical-schema compatibility now have independent
version gates. Explicit transactions now have an exception-safe lifecycle
context manager. Promoting an existing column to primary key is now validated
and failure-atomic. Successful schema mutations made through the direct Python
API now invalidate cached query plans just like SQL DDL mutations. Predicate-free
DELETE now consistently removes all rows through SQL and the direct API. NULL
predicates now use `IS NULL`/`IS NOT NULL`, and other comparisons preserve SQL's
unknown truth value through compound filters. GitHub Actions dependencies are
now pinned by immutable commit and protected by a repository-wide workflow guard.
SQL caches no longer retain submitted literal or bound values; safe parameterized
templates remain reusable. Lock failures now use one public exception hierarchy
without breaking the legacy storage-layer import names. Null conversion now
requires an actual null value rather than a null-shaped string. Numeric
conversion now requires exact integers and finite floating-point values.
Built distributions are now installed and exercised independently of the source
checkout on every pull request and main-branch build. Join intermediate
materialization now has a configurable row ceiling shared by nested-loop, hash,
sort-merge, and indexed strategies; known oversized Cartesian products fail
before allocation. File locks now canonicalize paths at the locking boundary so
relative and symlink aliases cannot create independent lock files for the same
database. Ordinary SELECT equality plans now execute their chosen index access
before applying the complete predicate instead of reporting an optimization
that still scanned the entire table. Configuration values are now validated
without truthiness, integer, or floating-point coercion before storage opens.
Windows now has a dedicated complete-suite CI gate instead of leaving its
locking implementation permanently skipped by Linux-only automation. Backup
creation now remains unique on platforms whose wall clock repeats across rapid
calls. Stored rows now represent omitted nullable columns as explicit `None`
values rather than missing dictionary keys. Database lifecycle checks now
reject pending explicit transactions deterministically, and abandoned active
transactions emit a resource warning instead of disappearing silently. The
main SQL execution API now publishes a complete result union instead of an
unconstrained `Any` return. Secondary-index names now map one-to-one to
physical table-column indexes for new operations, while historical aliases can
be removed without prematurely deleting their shared index data. Table DDL now
supports explicit existence guards whose no-op paths cause no persistence,
revision, transaction, or cache side effects. Secondary-index DDL now has the
same guarded no-op contract without hiding catalog identity conflicts.
The complete suite now has a required 89% `coredb` line-coverage floor in CI.

## 2. Critical and high-priority issues

### C1. Persisted numeric indexes make the database unreopenable

- **Severity:** Critical
- **Classification:** Confirmed bug
- **Files:** `coredb/storage/storage_engine.py:175`, `coredb/indexes/index_manager.py:98`
- **Problem:** Index values are serialized as MessagePack map keys. Integer, float, boolean, and `None` keys are accepted during packing, but `msgpack.unpackb(..., raw=False)` defaults to `strict_map_key=True`, rejecting non-string/bytes map keys.
- **Why it matters:** Creating an index can turn an otherwise valid database into one that cannot start after a restart.
- **Failure conditions:** Any persisted index over an integer or nullable column; likely floats and booleans as well.
- **Observed result:** `ValueError: int is not allowed for map key when strict_map_key=True`.
- **Recommended fix:** Prefer not persisting derived indexes. Persist rows and index definitions, then rebuild index data on load. Alternatively encode entries as typed pairs such as `[[encoded_value, [row_ids...]], ...]` with an explicit type tag.
- **Trade-off:** Rebuilding indexes increases startup time. Typed index serialization increases format complexity and requires a migration.

Using `strict_map_key=False` is only a short-term compatibility workaround; it does not solve versioning, typed-key ambiguity, or stale derived indexes.

### C2. Separate instances silently lose committed writes

- **Severity:** Critical
- **Classification:** Confirmed data-loss bug
- **Files:** `coredb/storage/storage_engine.py:86`, `coredb/storage/storage_engine.py:194`
- **Problem:** The file lock covers `load()` or `save()` independently, not the full read-modify-write operation. Each instance holds a private full snapshot indefinitely.
- **Why it matters:** A later writer replaces the entire file with its stale snapshot, erasing changes committed by another writer.
- **Failure conditions:** Two processes, threads, or `Database` instances open the same file before either writes.
- **Observed result:** Instance 1 inserted row `1`; instance 2 inserted row `2`; reopening returned only row `2`.
- **Recommended fix:** Choose one supported concurrency model:

  - Simplest: single writer; acquire an exclusive lock, reload, apply, durably save, and release for every autocommit statement. Hold the exclusive lock for the entire explicit transaction.
  - More scalable: persist a generation number and perform optimistic compare-and-swap, returning a conflict when the file changed.
  - If concurrency is intentionally unsupported, detect a second opener and fail clearly.

- **Trade-off:** Whole-transaction locking reduces concurrency and makes long transactions block readers/writers. Optimistic concurrency needs delta application and conflict handling.

The README’s completed claim that locking “prevents database corruption from concurrent access” should be reopened: it prevents interleaved file writes, not lost updates.

### C3. Failed commits destroy transaction state and split memory from disk

- **Severity:** Critical
- **Classification:** Confirmed bug
- **Files:** `coredb/transactions/transaction_manager.py:81`, `coredb/storage/storage_engine.py:244`
- **Problem:** `commit_transaction()` pops the transaction, applies changes directly to live storage, and only then calls `save()`. If serialization, backup, locking, disk space, rename, or permissions fail, the transaction is gone while memory contains unpersisted changes.
- **Why it matters:** The caller cannot retry or roll back and cannot tell whether later operations will persist the failed transaction inadvertently.
- **Failure conditions:** Disk full, permission failure, MessagePack serialization failure, lock timeout, or filesystem error.
- **Observed result:** Injecting an `OSError` left `is_in_transaction() == False` and the inserted row present in `storage.tables`, while disk remained unchanged.
- **Recommended fix:** Build a candidate state without modifying published state, persist it durably, then publish and pop the transaction:

```python
def commit_transaction(self) -> TransactionResult:
    if not self.transaction_stack:
        raise InvalidSQLStatementError("No transaction in progress")

    candidate = self._build_candidate_state(self.transaction_stack[-1])
    self.storage.save_state(candidate)  # temp write, fsync, replace, dir fsync

    self.storage.set_state(candidate)
    self.transaction_stack.pop()
    return TransactionResult("commit", True, len(self.transaction_stack))
```

`save_state()` should flush and `os.fsync()` the temporary file before `os.replace()`, then fsync the directory on POSIX.

- **Trade-off:** Candidate-state construction increases temporary memory. A delta/WAL model avoids full copies but is substantially more complex.

The current atomic rename protects against some partial writes but, without fsync, does not provide durable commit across power loss.

### H1. Statements are not atomic and constraints can be violated

- **Severity:** High
- **Classification:** Confirmed bugs
- **Files:** `coredb/executors/dml_executor.py:71`, `coredb/executors/dml_executor.py:258`
- **Problems:**

  - Batch INSERT mutates one row at a time. A later invalid row leaves earlier rows in memory.
  - Inside an explicit transaction, a failed batch leaves the partial statement in the transaction.
  - Multi-row UPDATE validates each UNIQUE value against the original table, so setting several rows to the same value succeeds.
  - Any autocommit save failure leaves a mutated in-memory table.

- **Why it matters:** Failed statements can cause later, unrelated operations to persist unintended rows or constraint violations.
- **Failure conditions:** Duplicate key or conversion error after an earlier batch row; multi-row update of a UNIQUE column; persistence failure after mutation.
- **Observed results:** A duplicate-key batch left its first row in memory but not on disk. Updating two unique values to `'same'` produced two duplicate rows.
- **Recommended fix:** Execute every modifying statement against a statement-local delta/candidate table, validate the complete post-statement state, then publish it. Within an explicit transaction, use an internal savepoint around each statement.
- **Trade-off:** Copying a whole table per statement is expensive. A row-delta structure is preferable for scale but takes more engineering.

### H2. Query-plan cache aliases case-distinct literals

- **Severity:** High
- **Classification:** Confirmed correctness bug
- **Files:** `coredb/query_cache.py:147`, `coredb/executors/query_executor.py:381`
- **Problem:** Cache normalization lowercases the complete SQL string, including string literals. Cached plans contain the parsed WHERE AST and literal values.
- **Why it matters:** A query for `'alice'` can execute a cached predicate for `'Alice'`.
- **Failure conditions:** Queries differing only by literal case while the plan remains cached.
- **Observed result:** Querying `'Alice'` and then `'alice'` returned the `'Alice'` row both times.
- **Recommended fix:** Cache tokenized structural plans separately from bound values. Until parameters exist, preserve literal tokens exactly or disable plan caching for statements containing literals.
- **Trade-off:** Disabling the cache reduces parser reuse. Proper prepared-plan support is a larger but safer fix.

### H3. JOIN results are algorithm-dependent and incorrect

- **Severity:** High
- **Classification:** Confirmed correctness bugs
- **Files:** `coredb/executors/query_executor.py:73`, `coredb/executors/query_executor.py:193`, `coredb/executors/query_executor.py:454`
- **Problems:**

  - Nested-loop and hash joins match `NULL` with `NULL`; sort-merge and indexed joins do not.
  - `SELECT *` expands only left-table unqualified columns, while joined rows contain qualified keys, producing `None`.
  - LEFT/RIGHT nested-loop joins index `join_rows[0]` or `main_rows[0]` and crash when one side is empty.
  - Unqualified JOIN projections are accepted but return `None` rather than detecting ambiguity.
  - Different size/index thresholds can therefore change query semantics.

- **Observed results:** An inner join matched two `NULL` keys; `SELECT *` returned `(None, None)`; an empty right-side LEFT JOIN raised `IndexError`.
- **Recommended fix:** Define one semantic join contract and test every strategy against it. Reject `NULL` equality, derive null-filled columns from schema rather than the first row, and expand JOIN `*` to qualified columns from both schemas.
- **Trade-off:** Qualification may be a public result-column breaking change; introduce it under a documented version boundary.

### H4. Regex SQL parsing is unsafe and cannot support reliable binding

**Remediation status:** INSERT now consumes the quote-aware token stream,
produces typed literal or positional-placeholder nodes, and structurally binds
validated scalar parameters through `execute(sql, params)` without SQL text
substitution. UPDATE assignment lists now use the same token, AST, and binding
path. WHERE expressions use a shared token-stream parser and bind predicate
values for SELECT, UPDATE, and DELETE into an execution-specific AST so cached
plans retain placeholder structure rather than call-specific values. DELETE
and SELECT statements use the token cursor and construct their predicate AST
during statement parsing. CREATE/DROP TABLE and INDEX now use the same token
cursor for identifiers, types, constraints, and strict statement boundaries.

- **Severity:** High
- **Classification:** Confirmed correctness and security risk
- **Files:** `coredb/database.py:186`, `coredb/sql_parser.py:35`, `coredb/sql_parser.py:242`
- **Problems:**

  - Remaining statement-level regex parsing cannot represent a complete,
    consistently validated SQL grammar.
  - Unknown WHERE columns are silently accepted and return no rows.
  - `column = NULL` returns true for null rows, unlike SQL’s three-valued logic.
  - Several regexes are not end-anchored, allowing trailing garbage.

- **Observed results:** `'Doe, Jane'` became three values; `'a   b'` was stored as `'a b'`; `SET value='a=b'` raised raw `ValueError`; a misspelled column silently returned no rows.
- **Why it matters:** Applications are forced toward interpolation, ordinary user data cannot be represented reliably, and attacker-controlled predicates can alter update/delete scope.
- **Recommended fix:** Introduce a tokenizer and typed AST with placeholders:

```python
Scalar = str | int | float | bool | None

def execute(
    self,
    sql: str,
    params: tuple[Scalar, ...] = (),
) -> QueryResult | InsertResult | UpdateResult | DeleteResult:
    ast = self.parser.parse(sql)
    bound = self.binder.bind(ast, params)
    return self.executor.execute(bound)
```

Binding must replace only value-placeholder nodes, never identifiers, and must not use string substitution.

- **Trade-off:** A real tokenizer/parser is meaningful work. Supporting a deliberately small SQL grammar is better than accepting a broad but ambiguous regex subset.

The README’s open “SQL Injection Prevention” TODO is correctly prioritized and should become a release blocker.

### H5. Transaction and state ownership are not thread- or process-safe

- **Severity:** High
- **Classification:** Confirmed architectural risk
- **Files:** `coredb/transactions/transaction_manager.py:36`, `coredb/where_clause.py:33`
- **Problem:** A shared `Database` has one global transaction stack, mutable storage dictionaries, mutable caches, and no lock or owner identity.
- **Why it matters:** One thread can join, commit, or roll back another thread’s transaction. Constraint checks race with mutation. Serialization can run while another thread mutates state. Forked instances inherit stale snapshots.
- **Failure conditions:** Any shared instance, fork after opening, or concurrent operations against the same file.
- **Recommended fix:** Make `Database` explicitly single-thread-owned and enforce owner thread/process IDs initially. For thread support, add a database-level `RLock` and transaction-local state; for multiprocess support, solve C2.
- **Trade-off:** Serialization limits throughput. Fine-grained locking is unsafe until transaction and index invariants are formalized.

### H6. Backup/recovery is unreliable for documented usage

- **Severity:** High
- **Classification:** Confirmed bugs and operational risk
- **Files:** `coredb/storage/backup_manager.py:65`, `coredb/storage/recovery_manager.py:63`, `README.md:248`
- **Problems:**

  - Relative database paths produce `./file.backup...`, which fails `startswith("file.backup.")`; backups cannot be listed, cleaned up, or recovered.
  - `backup_retention=0` deletes every backup, while documentation says it means unlimited.
  - Backup failure is logged and ignored before continuing the save.
  - Old-format backups are assumed valid without MessagePack validation.
  - Restore uses in-place `shutil.copy2`, not atomic replacement.
  - Auto-recovery runs while holding a shared lock, permitting multiple recovering readers.
  - Two end-to-end auto-recovery tests are skipped.

- **Recommended fix:** Normalize paths with `Path.resolve()`, use basename matching within a resolved parent, define and validate retention semantics, fully deserialize candidate backups, restore via temp-file/fsync/replace under an exclusive lock, and make “backup required” configurable.
- **Trade-off:** Strict backup mode makes writes unavailable when backup storage fails. That is preferable for deployments that promise recoverability.

## 3. Architecture and module boundaries

The top-level split is directionally good: `Database` orchestrates specialized executors and managers, and storage/recovery/checksum code is separated.

The boundaries are nevertheless porous:

- **Medium, architectural concern:** Executors, DDL code, and `IndexManager` all depend on a shared undocumented nested-dictionary schema. `coredb/executors/ddl_executor.py:114` reaches directly into `transaction_stack`; transaction code directly mutates storage internals. A schema change requires coordinated edits across most packages. Introduce typed `TableState`, `ColumnSchema`, `IndexDefinition`, and `DatabaseState` models, and expose transaction operations instead of the stack. Trade-off: conversion work and a file migration.
- **Medium:** Parsing and validation are duplicated across `SQLParser`, `SchemaValidator`, `WhereClauseEvaluator`, `QueryPlanner`, and `QueryExecutor`. This caused literal, JOIN, NULL, and identifier inconsistencies. Validation should consume one typed AST rather than reparsing SQL strings.
- **Suggestion:** Do not add a generic “database backend” framework yet. There is only one engine. Introduce a narrow `Storage` protocol for testing and format evolution, not PostgreSQL/SQLite-style adapters without a real requirement.
- **Suggestion:** Remove or temporarily simplify plan caching until it changes execution safely. Currently ordinary `Database.execute()` creates a plan, but `coredb/executors/query_executor.py:118` does not use `plan.access_method` for regular SELECT index access.

There is no domain/business layer, caching service, background-job subsystem, or CLI. That is acceptable for a database library, but these absences should be documented rather than represented by speculative abstractions.

## 4. Public API and abstraction design

- **Medium, remaining:** Inspection getters and the five storage collection
  properties now return detached snapshots in `ae42f6f` and `44e9168`;
  transaction stack inspection is detached in `33633af`. Revision and schema
  version are getter-only diagnostics in `731cf94`, and invalid staged metadata
  cannot partially replace loaded state. Component replacement and explicit
  low-level mutation helpers still expose ways around normal operation paths.
  Further component privatization and a narrow administrative API remain open.
- **Medium:** SQL and direct APIs behave differently. Direct `create_table()`/`create_index()` do not consistently invalidate plans; `insert_row()` returns `None`, while `insert()` returns `InsertResult`; several direct methods have weak `List`/`Dict` types.
- **Medium:** `Database.execute()` returns `Any`, making compatibility and static checking difficult. Use overloads where practical or a documented result union.
- **Low, confirmed:** `insert_row(..., values=[])` uses a mutable default in both `coredb/database.py:383` and `coredb/executors/dml_executor.py:101`. Change it to `None`.
- **Low:** `coredb/query_objects.py:139` defines `CreateTableQuery` twice and retains an unused `ColumnDefinition` class while the parser returns tuples.
- **Medium:** `QueryResult.rows` maps by column name, so duplicate projections collapse in dictionary form. It also shallow-copies a list of cached mutable dictionaries, creating inconsistent views after caller mutation. Prefer immutable row objects or tuples plus explicit duplicate-column behavior.
- **Medium:** There is no library version, compatibility policy, deprecation mechanism, or changelog. This is risky because result formats and JOIN naming already need breaking corrections.

## 5. Connections, pooling, and resource management

CoreDb has no driver connections, cursors, connection pool, or network backend. Those review categories are not applicable.

What exists is an in-memory database handle tied to a file:

- File handles and lock handles are normally context-managed correctly.
- Temporary files are cleaned after exceptions and `mkstemp()` gives restrictive initial permissions.
- No `close()` is needed for persistent connections, but explicit transactions need lifecycle management.
- An abandoned `Database` with an active transaction silently discards it without warning.
- No graceful-shutdown hook reports active transactions or pending state.

Add `Database.transaction()` as a context manager and optionally `Database.close()` to assert no active transaction. Keep the implementation synchronous: current operations are CPU-bound scans plus blocking filesystem I/O, so an async API would mostly hide blocking work. If serving async callers, run a serialized database worker rather than exposing fake async methods.

## 6. Transactions and data integrity

In addition to C2, C3, H1, and H5:

- **High, confirmed:** Dropping one of several indexes inside a transaction removes its name but leaves the underlying index data. `coredb/transactions/transaction_manager.py:115` overlays remaining entries instead of replacing the table’s index map.
- **Medium:** Nested `BEGIN TRANSACTION` acts like an unnamed savepoint, but there is no named SAVEPOINT API, isolation-level support, or explicit semantics.
- **High:** There is no isolation between instances and no snapshot revision. “ACID” in `README.md:61` is not supported by the implementation.
- **Medium:** Creating a primary key on existing data does not validate existing duplicates or nulls before sorting and registering it.
- **Medium:** DDL is autocommitted by default and has no `IF EXISTS`, `IF NOT EXISTS`, destructive-operation guard, or migration boundary.

A minimal safe transaction API would be:

```python
from contextlib import contextmanager
from collections.abc import Iterator

@contextmanager
def transaction(self) -> Iterator[None]:
    self.begin_transaction()
    try:
        yield
    except BaseException:
        self.rollback_transaction()
        raise
    else:
        self.commit_transaction()
```

This improves caller cleanup but must be combined with durable candidate-state commit; by itself it does not fix C3.

## 7. Query construction and SQL safety

The parser should be treated as a small custom language parser, not a SQL parser with backend-compatible semantics.

Additional concerns:

- **High:** Full SQL text is part of parser errors and logs, making safe parameterization and redaction impossible.
- **Medium:** Some invalid statements leak `IndexError`, `ValueError`, or `KeyError` instead of the project exception hierarchy.
- **Medium:** Identifier quoting is absent; identifiers are restricted to `\w+`, case-sensitive in stored metadata, and cannot represent reserved words.
- **Medium:** SQL NULL behavior is inconsistent: `= NULL` and `IN (..., NULL)` can match; there is no `IS NULL`.
- **Medium:** LIKE is always case-insensitive, unlike many SQL systems.
- **Medium:** DELETE without a WHERE clause does nothing while UPDATE without WHERE updates every row. This asymmetry should be explicitly specified or corrected.
- **Medium:** Plan and AST caches retain literal values, including potentially sensitive/high-cardinality input.

## 8. Database compatibility and adapter design

Supported backend: **one embedded Python/MessagePack engine**. There are no external database drivers or backend adapters.

| Capability | Current behavior |
|---|---|
| Parameters/prepared statements | None |
| Autocommit | Full-file save after most DDL/DML |
| Isolation levels | None |
| Savepoints | Unnamed nested transaction layers only |
| Upsert/RETURNING | Unsupported |
| Identifier quoting/namespaces | Unsupported |
| Boolean handling | Custom permissive casting |
| Dates/time zones/UUID/Decimal/JSON | Unsupported |
| Binary values | MessagePack can encode bytes internally, but SQL type/API does not support them |
| NULL ordering | Always first, including descending |
| NULL comparisons | Non-SQL semantics |
| Pagination | LIMIT/OFFSET after full materialization |
| Case sensitivity | Commands insensitive; identifiers effectively sensitive; LIKE insensitive |
| Error model | Custom errors plus leaked built-ins and separate lock errors |
| Migrations | None |

Do not claim compatibility with SQLite, PostgreSQL, MySQL, or DB-API 2.0. If multiple backends become a requirement, define semantics first and implement backend conformance tests before introducing adapters.

## 9. Concurrency, async behavior, and thread safety

- **High:** File locking is advisory and path-based. Different symlink/relative aliases can create different `.lock` files for the same database.
- **High:** A `Database` inherited across `fork()` carries stale state and is unsafe.
- **Medium:** Lock retry uses fixed 100 ms polling with no jitter or cancellation.
- **Medium:** Network-filesystem semantics for `flock` are undocumented and may not provide the expected guarantees.
- **High:** Retrying a failed mutating operation is unsafe because the caller cannot determine whether memory, disk, or both changed.
- **Medium:** There is no idempotency key or commit generation for duplicate-execution detection.

Keep the core synchronous. Async would materially help only if storage were moved to a real asynchronous driver or a dedicated worker process capable of overlapping independent requests safely.

## 10. Performance and memory usage

- **High, performance risk:** Every autocommit write serializes the entire database, computes a full checksum, writes the full database, and by default copies the previous full database as a backup.
- **High:** Load holds the file bytes, a checksum-sliced copy, and the unpacked state concurrently. Save similarly creates multiple database-sized byte buffers.
- **High:** First write in a transaction deep-copies an entire table—not a row—even for one-row updates.
- **Medium:** SELECT, JOIN, ORDER BY, LIMIT/OFFSET, and `QueryResult` all materialize full collections. LIMIT is applied only after projection and optional sorting.
- **Medium:** Cross joins can allocate an unbounded Cartesian product.
- **Medium:** UNIQUE and primary-key checks are O(n); batch insertion can become O(n²).
- **Medium:** Primary-key insertion and positional indexes require shifting row/index positions, typically O(n) per write.
- **Medium, confirmed:** Planned ordinary SELECT index access is not used by the executor, despite the README’s completed indexing claim.
- **Low:** `QueryResult` can hold tuples and then another full dictionary representation.

Before benchmarking advanced join algorithms, establish workload limits and benchmark full persistence cost, transaction copy cost, restart time, and indexed point lookups.

## 11. Schema management and migrations

- **High, architectural concern:** The on-disk state has no independent schema/version field or migration chain. The checksum header version describes the envelope, not table/index schema compatibility.
- **High:** Loaded state is accepted with `.get(..., {})` and no structural validation. Missing or incompatible fields fail later with unrelated runtime errors.
- **Medium:** There is no schema drift detection, migration ordering, rollback metadata, or pre-migration backup verification.
- **Medium:** Destructive DROP operations have no safety policy.
- **Medium:** Persisted derived indexes couple the file format to row positions and index implementation.

Introduce:

1. `format_version` and `schema_version` in the payload.
2. Strict load-time validation.
3. Ordered, idempotent migration functions.
4. Pre-migration backup plus post-migration verification.
5. Rebuildable derived indexes rather than persisted positional maps.

## 12. Security and secret handling

Confirmed positives:

- No pickle or unsafe code execution is used.
- No shell commands or subprocesses are used by the library.
- Temporary files are created securely with `mkstemp`.
- SQL is interpreted internally, so injection cannot escape into an external database driver.

Risks:

- **High:** `coredb/database.py:199` logs full SQL before the structured preview. `log_values=False` does not prevent values from appearing in query logs.
- **High:** Parser errors attach full SQL, potentially exposing personal data, tokens, or credentials.
- **Medium:** Backups and `.corrupted.*` copies duplicate sensitive database contents without encryption, retention for corrupted copies, or an access-control check.
- **Medium:** SHA-256 detects accidental corruption but provides no authenticity; an attacker able to rewrite the file can recompute the checksum.
- **Medium:** Config file paths and database paths are caller-controlled. That is acceptable for a library, but CLI/service boundaries must validate allowed locations.
- **Medium:** MessagePack decoding has no application-level file-size or row-count limit, creating a resource-exhaustion risk if an untrusted file is opened.

Log a normalized operation/fingerprint and timing by default; make literal SQL logging an explicit development-only option.

## 13. Error handling, logging, and observability

- **Medium:** `FileLockError` is separate from the central `DatabaseLockError` hierarchy, while the latter appears unused.
- **Medium:** Backup failures are swallowed; constraint/type fallback paths catch broad `Exception`; WHERE evaluation can convert programming errors into generic `WhereClauseError`.
- **Medium:** Some recovery functions return `False`, others raise, and docs describe exceptions that implementations swallow.
- **Medium:** There are timings at DEBUG level but no slow-query threshold, transaction ID, database revision, lock-wait metric, backup status, or persistence-size metric.
- **Medium:** No logging policy distinguishes SQL templates from bound values.
- **Suggestion:** Preserve causes with `raise ... from exc` consistently and classify failures into parse, schema, constraint, conflict, lock timeout, serialization, corruption, and indeterminate commit errors.

## 14. Type safety and code quality

- **Medium:** The supported type system is only `int`, `float`, `str`, and `bool`; dates, timezone-aware timestamps, UUID, Decimal, binary, and JSON are absent.
- **Medium, confirmed:** String `'NULL'` is converted to null, so that literal cannot be stored. The tests currently codify this surprising behavior.
- **Medium:** `int(1.9)` silently truncates direct API values; NaN/infinity are not rejected; Decimal precision is unavailable.
- **Medium:** Nullable omitted columns are represented as missing dictionary keys rather than explicit `None`, complicating invariants.
- **Low:** Types widely use raw `List`, `Dict`, and `Any`; storage and transaction dependencies are untyped.
- **Low:** Query/result classes contain substantial repetitive boilerplate that could be frozen dataclasses.
- **Low:** Naming and stale comments are inconsistent, including comments claiming index names are unsupported even though they are implemented.

Introduce `Protocol` boundaries only where they aid testing, `TypedDict`/dataclasses for state, a `Scalar` union, and explicit conversion policies.

## 15. Testing strategy and coverage gaps

The suite is a strong starting point: 707 passing tests and 87% line coverage are materially better than typical early-stage database projects.

Coverage quality is weaker than the count suggests:

- **High:** No reopen test after indexing numeric/nullable data.
- **High:** Concurrency tests assert that the final file is parseable, not that all committed writes survive.
- **High:** No disk-full, rename failure, serialization failure, or commit-outcome injection.
- **High:** No statement-atomicity or multi-row UNIQUE-update test.
- Differential JOIN tests now cover all four algorithms, both hash-build and
  index sides, NULLs, duplicate multiplicity, empty inputs, `SELECT *`, and
  qualified projection and filtering against an independent pairwise model.
- **High:** Auto-recovery end-to-end tests are skipped.
- **Medium:** Tests use fixed project-root filenames and leave `.lock` files; they are not safe for parallel execution or interrupted runs.
- **Medium:** Duplicate function names silently remove tests in `tests/test_database.py:75` and `tests/test_transactions.py:79`.
- **Medium:** The suite emitted a `SyntaxWarning` from a malformed tuple assertion.
- **Medium:** Windows locking is skipped and CI runs only Ubuntu.
- **Medium:** Generated transaction histories now cover a bounded CRUD, DDL,
  constraint, index, savepoint, and reopen model. Generated predicate tests also
  cover precedence, quoting, binding, NULL logic, and cache/index variants.
  Broader malformed-grammar generation and a persistent performance regression
  suite remain open.

Recommended balance:

- Unit tests for tokenizer, binder, types, index encoding, and migration functions.
- Integration tests that always close and reopen the database.
- Transaction tests with statement savepoints and injected storage failures.
- Multiprocess concurrency/conflict tests.
- Property-based state-machine tests comparing operations against a simple reference model.
- Failure-injection tests around every persistence stage.
- Benchmarks for full-file save, point lookup, bulk writes, joins, restart, and transaction memory.
- Compatibility fixtures containing files from every released format version.

## 16. Packaging, deployment, and operational readiness

- **High:** There is no `pyproject.toml`, package version, build configuration, wheel test, or installable project metadata.
- **Medium:** Runtime and development dependencies are mixed in `requirements.txt`; only `msgpack` is a runtime dependency.
- **Medium:** There is no declared minimum Python version or supported-OS metadata. CI implies Python 3.11–3.13 and Linux, while code/comments claim cross-platform behavior.
- **Medium:** The CI uses `pmeier/pytest-results-action@main`, an unpinned mutable third-party action.
- **Medium:** CI has no type check, linting, package build/install, coverage threshold, Windows job, security scan, or artifact compatibility test.
- **Low:** Dependabot contains a Docker ecosystem entry but the repository has no Dockerfile.
- **Medium:** README recovery APIs do not match function signatures or return shapes, defaults are documented incorrectly, and retention zero is documented opposite to behavior.
- **Medium:** The TODO marks ACID, concurrency locking, indexing, schema validation, joins, and corruption recovery complete even though confirmed defects remain.

The open aggregate, GROUP BY, foreign-key, plugin, JSON, and advanced-caching roadmap items are feature work, not current production blockers. Parameter binding, failure tests, benchmarks, and property tests are correctly identified and should precede new SQL features.

## 17. Refactoring roadmap

1. **Establish a safe single-writer transaction core.** Add owner enforcement, candidate-state commit, statement savepoints, durable replacement, and file generations.
2. **Fix the persistent format.** Version the payload, validate on load, stop persisting derived positional indexes, and add migrations.
3. **Replace regex splitting with tokenizer → AST → binder → validator → executor.** Remove duplicate WHERE/JOIN/value parsing.
4. **Make index and constraint updates operate on a validated candidate state.** Use stable row IDs rather than list positions.
5. **Hide mutable internals.** Introduce typed state models and a narrow storage protocol; stop external mutation through `db.storage`.
6. **Correct all join strategies against one reference implementation.** Optimize only after semantic conformance tests pass.
7. **Reintroduce plan caching after parameter binding.** Cache structure, never literal-bound ASTs.
8. **Package and version the library.** Add `pyproject.toml`, compatibility fixtures, CI across supported OSes, and documented limits.

## ACID compliance implementation plan

CoreDb should not claim generic “ACID compliance” yet. The initial verifiable
target should be narrower and explicit:

> Every autocommit statement and explicit transaction is atomic, preserves all
> declared database invariants, executes at serializable isolation, and remains
> committed after process or power failure when used on a supported local
> filesystem.

Network filesystems, copied live files, storage hardware that lies about flush
completion, and unsupported operating systems must remain outside that guarantee
until independently tested. Backups and checksums improve recovery but are not a
substitute for any ACID property.

### Current position

| Property | Current foundation | Work still required before claiming it |
|---|---|---|
| Atomicity | Modifying statements build candidate state; outer commits persist before publishing; managed contexts own their layer and reject escaping controls; failures before replacement remain rollbackable; uncertain saves disable the handle | Route every DDL/DML path through one unit of work and prove failure behavior at every mutation and persistence boundary |
| Consistency | Types, primary keys, UNIQUE/NOT NULL constraints, and rebuilt indexes are validated in several execution paths | Centralize whole-candidate validation, strictly validate/version loaded state, make migrations transactional, and eliminate direct mutable-state escape hatches |
| Isolation | Public operations refresh under an exclusive lease; outer transactions retain it through completion; nested scopes reuse it; modeled multiprocess histories cover lost updates, write skew, uniqueness races, and predicate stability | Extend OS/filesystem stress and history coverage before the full ACID release claim; direct mutable internals and unlocked access remain outside this guarantee |
| Durability | Commit fsyncs a same-directory temporary file and atomically replaces the database; POSIX directory-sync failure raises a typed uncertain outcome and disables the handle | Add transaction IDs, broader crash and power-loss testing, and filesystem/OS durability guarantees; Windows still lacks directory sync |

### Phase 0 — specify transaction semantics

Before changing storage code, write an executable transaction specification:

1. Define autocommit, explicit transactions, nested transactions, read-only
   transactions, savepoints, and DDL transaction behavior.
2. Select **serializable** as the initial isolation level. Coarse serialization
   is acceptable; correctness is more valuable than early write concurrency.
3. Define commit outcomes as `committed`, `not_committed`, or `indeterminate`.
   Never report a definite failure after the durable commit point may have been
   crossed.
4. Define process/thread connection ownership, lock timeout behavior, and what
   happens after a process fork or connection failure.
5. Document which local filesystems and operating systems provide the initial
   durability guarantee.

Deliverable: a transaction-semantics document plus black-box tests that express
each guarantee without depending on internal dictionaries.

The current contract is now specified in [TRANSACTIONS.md](TRANSACTIONS.md)
with 46 public API cases in `tests/test_transaction_semantics.py`, committed in
`75568fc`. The tests verify logical results and reopen behavior without requiring
stale reads, read-only revision increments, or internal state layouts. The
document now describes the coarse serializable implementation below, including
its changed read/timeout behavior and the unsupported low-level access paths.

### Phase 1 — one atomic unit-of-work path

Introduce a single internal `UnitOfWork`/candidate-state path used by every
mutating SQL and direct Python operation:

1. Start from one immutable base revision.
2. Apply all row, schema, index-catalog, and constraint changes only to private
   candidate state.
3. Validate the complete candidate, including cross-row UNIQUE/primary-key
   rules, before persistence.
4. Persist the candidate once. Publish it to live memory only after a definite
   durable success.
5. On any pre-commit exception, discard the candidate and preserve both the
   published in-memory state and the on-disk state.
6. Implement statement savepoints inside explicit transactions so a failed
   statement cannot partially mutate its surrounding transaction.
7. Replace mutable `db.storage` state exposure with read-only snapshots and a
   narrow administrative API.

Nested transactions should initially be documented savepoints, not independent
durable transactions. Only the outer transaction may publish a commit.

Managed context ownership is enforced in `ccc8786`. Public manual controls are
rejected before changing a managed scope, and context exit validates the exact
layer it created. Guard cleanup remains separate from transaction completion,
so an outer commit failure still permits manual retry or rollback after the
context exits. This closes the scope-control gap without completing the broader
unit-of-work and private-state changes above.

Public inspection is detached in `ae42f6f`. Storage, transaction, and executor
getters copy their visible state into plain dictionaries, so editing inspection
results cannot mutate live state or retain a lazy proxy tied to a completed
scope. Engine execution uses private live accessors to preserve lazy reads and
copy-on-write. The five storage collections also use detached getter-only
properties in `44e9168`, and `set_state()` owns a copy of supplied collections.
The schema validator callback uses private live access in `35f6b79` to avoid
unnecessary inspection copies. Transaction stack inspection is detached in
`33633af`, with private stack access for scope identity, lazy views, and
abandonment. Loaded revision and schema metadata use getter-only diagnostics in
`731cf94`, and staged metadata is validated before any adoption. Other raw
component state, explicit low-level mutators, and unit-of-work consolidation
remain open.

### Phase 2 — enforce serializable isolation

Use a deliberately simple locking model for the first ACID release:

1. At the outermost `BEGIN`, acquire the database transaction lock and reload
   the newest committed revision before exposing the snapshot.
2. Hold that lock until outermost `COMMIT` or `ROLLBACK`; nested savepoints must
   not acquire a second OS lock.
3. For autocommit, hold the same lock across reload, validation, mutation, and
   durable publication—not only across the final file replacement.
4. Define reads during a writer transaction. The simplest serializable model is
   to use the same exclusive transaction lock for all explicit transactions and
   autocommit statements. It sacrifices concurrency but prevents dirty reads,
   non-repeatable reads, phantoms, write skew, and lost updates.
5. Make lock ownership exception-safe and release it during connection close,
   rollback, cancellation, and orderly shutdown. OS process exit must also
   release the kernel lock.
6. Keep persisted revisions as corruption/stale-state guards, even when locking
   should prevent ordinary revision conflicts.

Only introduce shared read locks or MVCC after the coarse serializable model
passes the full correctness suite. Lock upgrades should be avoided because they
create preventable deadlock paths.

Implemented for public SQL and ordinary `Database` operations in `ef337e5`
and `806ad82`, with the contract and compatibility effects documented in
[TRANSACTIONS.md](TRANSACTIONS.md). Sixteen spawned-process cases exercise
serialized histories and exclusion, thirteen transaction lifecycle cases cover
failure/abandonment boundaries, and seven low-level lease cases cover nested
reuse, cancellation, and inherited descriptors. The installed-wheel smoke also
checks refresh and transaction exclusion. This completes the coarse locking
implementation for the stated scope; it does not close the remaining durability,
private-state, and release-validation gaps.

### Phase 3 — make the commit protocol crash-durable

Directory-sync outcome handling is implemented in `4484690`, with the public
contract in [COMPATIBILITY.md](COMPATIBILITY.md#commit-outcomes). It uses the
previous and attempted revisions without changing the payload format. This
completes the directory-sync error handling portion. Written-candidate
verification is implemented in `4444221`: short writes fail and a bounded
read-back must match the validated serialization before replacement. Transaction
IDs, power-loss tests, and the rest of this phase remain open. Process-exit
tests in `db3ec72` cover six ordinary-commit boundaries for explicit and
autocommit writes. Migration publication and rollback process-exit tests in
`40bbd4e` cover all three legacy payload versions at 15 boundaries. Interruption
during backup copying is now covered by `2c6dd4c`, extending migration coverage
to 17 boundaries and adding four backup-copy boundaries for explicit and
autocommit writes. General recovery process-exit tests in `d92c999` cover
automatic/manual restoration and recovery during database open. They verify
recovery before and after replacement, unchanged backup bytes, retained partial
artifacts, repeated recovery, and subsequent commits from fresh processes.
Power-loss testing remains open; abrupt process exit does not discard OS caches.

Retain full-snapshot/shadow-file commits for the first implementation; this
matches the existing architecture and is easier to verify than adding a WAL
prematurely. The protocol should be:

1. Serialize a versioned candidate containing format version, monotonically
   increasing revision, transaction ID, schema version, and checksum.
2. Create the temporary file in the database directory with restrictive
   permissions.
3. Write all bytes, flush Python buffers, and require successful file `fsync`
   (or the documented platform equivalent).
4. Re-read and validate that exact temporary file.
5. Atomically replace the database file. This operation is the logical commit
   point.
6. Require successful directory metadata sync on platforms where it is needed.
   If the replace succeeded but final sync outcome is unknown, raise a typed
   `IndeterminateCommitError` containing the transaction ID and do not retry the
   transaction automatically.
7. On startup, validate the committed revision and deterministically choose the
   newest complete state. Never silently restore an older backup over a valid
   newer commit.

Offer explicit durability modes only if needed: `FULL` should be the documented
ACID default; any reduced-sync mode must be named and documented as not
crash-durable. The mandatory-backup policy is separate from commit durability.

### Phase 4 — versioned state and transactional migrations

1. Add independent envelope, payload-format, and logical schema versions.
2. Strictly validate all required fields, types, revision monotonicity, table
   schemas, and row shapes before state becomes visible.
3. Store derived indexes as rebuildable metadata rather than authoritative
   state, then validate rebuilt indexes against rows.
4. Implement ordered, idempotent migrations that operate on a disposable copy
   and publish through the same durable commit protocol.
5. Require a verified pre-migration copy and post-migration reopen/invariant
   check. Failed migrations must leave the original generation untouched.
6. Maintain compatibility fixtures for every released format.

### Phase 5 — prove each ACID property

Required acceptance tests:

- **Atomicity:** inject failures before and after every serialization, write,
  flush, replace, directory-sync, validation, and publication boundary. After
  restart, observe exactly the old or new complete state—never a mixture.
- **Consistency:** use property-based state-machine tests over CRUD, DDL,
  constraints, indexes, nested savepoints, and reopen cycles. Validate every
  committed state against a simple reference model. The generated transaction
  test now checks this bounded model after every step and on reopen. It also
  checks indexed predicates and exact file preservation for failed statements,
  guarded DDL no-ops, pending scopes, and rollbacks. The default budget is 30
  histories of up to 35 steps, with configurable larger runs and replay.
- **Isolation:** record concurrent multiprocess histories and verify
  serializability/linearizability. Cover dirty reads, non-repeatable reads,
  phantoms, lost updates, write skew, uniqueness races, timeouts, and process
  death while holding a transaction.
- **Durability:** terminate writer subprocesses at deterministic commit barriers
  and reopen from a fresh process. Add VM/filesystem power-cut tests where
  feasible; monkeypatched `fsync` tests alone do not prove durability.
- **Recovery:** corrupt or truncate the live file, temporary files, manifest,
  and backups independently. Recovery must be deterministic, revision-aware,
  locked, idempotent, and observable.
- **Compatibility:** open every historical format fixture with every supported
  migration path and reject unsupported future formats clearly.

Run the suite repeatedly on every supported OS/filesystem combination. Windows
or macOS cannot be advertised as durability-supported while their lock and
flush paths are skipped in CI.

### Phase 6 — release gate and later scalability

Do not publish an ACID claim until:

1. Transaction and crash guarantees are documented in the public API.
2. Every acceptance test above is mandatory and green in CI.
3. Failure outcomes use stable, typed exceptions and are observable in logs
   without exposing SQL literals or data.
4. Release artifacts, old-format fixtures, upgrades, downgrade rejection, and
   recovery are tested from installed wheels.
5. Independent review confirms that the implementation matches the documented
   commit point and isolation model.

After this coarse-locking release is correct, measure contention. If workloads
justify more concurrency, introduce WAL plus MVCC as a separate architecture
project with the same history-based tests. Do not weaken isolation implicitly;
new levels should be explicit API choices with documented anomalies.

## Prioritized action plan

### Fix immediately

- Fix numeric/nullable index persistence or stop persisting index contents.
- Prevent multi-instance lost writes; enforce single-writer ownership until conflict handling exists.
- Make commit publish only after durable save succeeds.
- Make modifying statements atomic and enforce UNIQUE/PK constraints against the complete candidate state.
- Disable unsafe plan-cache normalization.
- Correct JOIN `NULL`, empty-side, and `SELECT *` behavior.
- Add parameter binding or explicitly prohibit untrusted SQL construction.

### Fix before production

- Add payload versioning, load validation, migration tests, fsync, and atomic recovery.
- Fix relative-path backups and retention-zero semantics.
- Make transactions thread/process-owned and add a transaction context manager.
- Remove full SQL/value logging by default.
- Fix transactional index deletion and index-name/catalog consistency.
- Add restart, multiprocess, and fault-injection tests.
- Add installable packaging and a compatibility/version policy.

### Improve soon

- Use typed state models and hide mutable internals.
- Add stable row IDs and rebuildable indexes.
- Stream or bound large SELECT/JOIN results and push down LIMIT where safe.
- Validate configuration ranges and reject string booleans.
- Consolidate exception classes and add operational metrics.
- Correct README examples and reopen inaccurate completed TODO items.

### Optional enhancements

- Aggregates, GROUP BY, foreign keys, JSON, plugins, result caching, and automatic index recommendations.
- Async support only after a storage architecture exists that can benefit from it.
- Multiple backend adapters only after backend-neutral semantics are formally defined.

## Five highest-risk failure scenarios

1. An integer index is created successfully; the service restarts and can no longer open the database.
2. Two workers commit different rows; the later full-file save silently erases the earlier commit.
3. Disk fills during COMMIT; the transaction disappears, memory contains the write, and disk does not.
4. A batch or multi-row update fails partially or creates duplicate UNIQUE values, later persisted by another operation.
5. A cached predicate or size-dependent JOIN algorithm returns incorrect rows without raising an error.

## Five most valuable refactoring opportunities

1. Durable candidate-state transaction/unit-of-work core.
2. Tokenized parser with typed AST and parameter binder.
3. Stable row IDs plus rebuildable derived indexes.
4. Versioned storage and atomic recovery pipeline.
5. Typed, private state boundaries instead of shared mutable dictionaries.

## Five most important missing tests

1. Persist/reopen indexes for every supported value type, including `None`.
2. Multiprocess committed-write preservation and concurrent UNIQUE/PK races.
3. Fault injection at serialization, backup, fsync, replace, and commit publication.
4. Batch/UPDATE statement atomicity and complete post-update constraint validation.
5. Bounded differential JOIN/cache/parser properties are now implemented in
   `1e7e5b4`, including NULLs, empty tables, literals, binding, and every JOIN
   strategy. Broader grammar generation remains open.

## Production-readiness score

**3/10**

A score of 10 would require demonstrated crash durability, deterministic transaction semantics, safe concurrency, versioned migrations, secure parameter binding, bounded resource behavior, backend-consistent query semantics, installable releases, and failure-path tests. The current happy-path breadth is promising, but the storage and transaction invariants need to become the center of the design before additional SQL features are added.
