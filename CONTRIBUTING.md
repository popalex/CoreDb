# Contributing to CoreDb

CoreDb welcomes focused bug fixes, tests, documentation improvements, and
small database-engine features. Read the warning in [README.md](README.md)
before contributing: the project is experimental and is not suitable for
critical or production data.

## Development setup

CoreDb supports Python 3.11 through 3.13.

```sh
git clone https://github.com/popalex/CoreDb.git
cd CoreDb
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -e ".[test]"
python -m pytest
```

## Before opening a change

- Search existing issues and pull requests before starting substantial work.
- Open an issue before proposing a breaking API, SQL-semantics, or file-format
  change so compatibility and migration implications can be discussed.
- Do not include real credentials, private database files, personal data, or
  generated backups in fixtures or commits.
- Add tests that reproduce a bug before or alongside its fix.
- For persistence changes, include close-and-reopen tests. For transaction or
  locking changes, include failure and concurrency coverage where practical.

## Commit and pull-request scope

Keep commits atomic: each commit must represent one coherent change that can be
reviewed and reverted independently. Do not combine unrelated fixes, broad
formatting, generated files, and documentation changes in a single commit.
Atomic does not mean one line per commit; tests and documentation that directly
belong to the same behavior should normally travel with that behavior.

## Commit messages

Every commit must have a clear subject, a blank line, and a short body explaining
the problem or motivation and the resulting behavior. Subject-only messages are
not acceptable. Usually two to four body sentences are enough. Use concrete
language; avoid vague subjects such as "fix issues" or file-by-file inventories.

Use this style:

```text
Distinguish failed commits from uncertain outcomes

Keep transactions retryable when saving fails before file replacement.
If directory sync fails afterward, report an uncertain outcome and
disable the handle to prevent unsafe retries.
```

Include design reasoning, compatibility effects, or issue references when they
help explain the change. Scale detail to the change rather than filling a fixed
checklist. Squash and merge commit messages must follow the same rule; replace
generated messages that only repeat a PR title, number, or list of commits.

## Pull-request descriptions

Every PR must have a clear title and a concise description that explains the
problem, the resulting behavior, and validation. Use the
[PR template](.github/pull_request_template.md), including for CLI and API
submissions. Write for a reviewer who has not read the conversation.

- Start with the failing behavior or motivation, then explain what changes and
  why. A small fix may need only one or two paragraphs.
- Report relevant tests and their results. Distinguish local checks from CI;
  report only checks actually performed and state relevant untested conditions.
- Include compatibility, data-integrity, and migration effects when relevant.
  For persistence or public API changes, explicitly state whether the API or
  on-disk format changes and describe any platform limitations.
- Add a reproducer or design reasoning when the change needs it. Avoid
  file-by-file inventories, generic checklists, and repeated test results.
- Link related issues. Keep the title and description current as scope and
  validation change; describe the final implementation without recounting the
  conversation or abandoned approaches unless they explain a tradeoff.

These message requirements are mandatory. Review commit messages and the PR
description before submitting or merging.

## Testing expectations

Run the lint checks and full suite before requesting review:

```sh
python -m ruff check coredb tests
python -m pytest
```

CI enforces Ruff's `E4`, `E7`, `E9`, and `F` rules for Python 3.11 and later.

Each test runs in its own temporary working directory. Keep database files,
backups, and locks there or under `tmp_path`. Locate repository files relative
to `__file__` when a test needs them. Tests must not delete files from the
checkout during cleanup.

Use batch inserts or a committed transaction to seed fixtures when individual
commits are not the behavior under test. The Windows CI job reports the 20
slowest test phases to help identify expensive setup.

Windows CI runs the complete suite in two worker processes. To run the same
parallel test configuration locally:

```sh
python -W error::SyntaxWarning -m pytest --numprocesses=2 --durations=20
```

The Linux test and coverage jobs run serially.

The [transaction state machine](tests/test_transaction_state_machine.py) compares
generated SQL and transaction histories with an independent in-memory model.
Its default budget is 30 examples of up to 35 steps. Hypothesis shrinks failures
to shorter histories and prints replay information. To replay a seeded run:

```sh
python -m pytest tests/test_transaction_state_machine.py --hypothesis-seed=20261102
```

For a larger local run, raise the example and step budgets:

```sh
COREDB_STATEFUL_EXAMPLES=150 COREDB_STATEFUL_STEPS=60 python -m pytest tests/test_transaction_state_machine.py --hypothesis-seed=20261102
```

Set those environment variables with your shell's syntax on Windows. Keep the
same dependency versions and budgets when replaying. For an unseeded failure,
paste Hypothesis's printed `@reproduce_failure` decorator above the local
`machine()` factory in the test and add its import temporarily. Database files
and Hypothesis artifacts stay under `tmp_path`; the example database is disabled.
See the [Hypothesis stateful testing guide](https://hypothesis.readthedocs.io/en/latest/stateful.html)
for generation and shrinking behavior.

The [predicate](tests/test_predicate_properties.py) and
[JOIN](tests/test_join_properties.py) property tests use separate Python models.
They check literal and bound predicates, SQL and direct selection, disabled and
warm plan caches, indexed and scanned rows, and every JOIN algorithm. Each
generated case runs 30 examples by default, plus fixed boundary regressions.
To raise that budget and replay the run:

```sh
COREDB_QUERY_EXAMPLES=150 python -m pytest tests/test_predicate_properties.py tests/test_join_properties.py --hypothesis-seed=20261102
```

These tests also keep Hypothesis artifacts under `tmp_path` with the example
database disabled. Their printed replay decorator belongs above the inner
`check()` function. The generated models cover a bounded SQL subset; they do
not establish compatibility with a full SQL implementation.

Changes to packaging should also build and inspect release artifacts:

```sh
python -m pip install build
python -m build
```

Never update a test merely to hide a regression. Platform-specific skips must
state the unsupported condition and should be covered by CI on that platform
when support is claimed.

## Security reports

Do not report suspected vulnerabilities in a public issue. Follow the private
reporting process in [SECURITY.md](SECURITY.md).

By contributing, you agree that your contribution is licensed under the
project's [MIT License](LICENSE).
