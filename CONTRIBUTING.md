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

Pull requests should explain:

- the problem and user-visible behavior;
- data-integrity, compatibility, and migration effects;
- tests run and any intentionally untested conditions;
- whether the public API or on-disk format changes.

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
