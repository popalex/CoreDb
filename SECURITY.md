# Security policy

## Support status

CoreDb is an experimental educational project. No version is currently
approved or supported for production, critical, regulated, or irreplaceable
data. Security fixes are applied to the latest development line on a
best-effort basis; there is no response-time or long-term-support guarantee.

| Version | Security support |
|---|---|
| `main` / latest pre-alpha release | Best effort |
| Older commits and releases | Not supported |

Known limitations include missing persistent migration audit/rollback metadata
and unbounded resource use when opening large or hostile database files. Structural
parameter binding covers INSERT values, UPDATE assignments, and WHERE values in
SELECT, UPDATE, and DELETE. Placeholders cannot replace identifiers, joins,
projections, ordering, or DDL; those parts must not be assembled from untrusted
input. These limitations are documented publicly and must not be treated as
security guarantees.

## Reporting a vulnerability

Use GitHub's private **Report a vulnerability** form in the repository's
Security tab. Do not include exploit details, credentials, private data, or a
proof of concept in a public issue or discussion.

If private vulnerability reporting is unavailable, open a public issue that
only asks the maintainer to establish a private contact channel. Do not disclose
the vulnerability itself until a private channel is available.

Include, when possible:

- affected commit or version;
- operating system and Python version;
- impact and prerequisites;
- minimal reproduction steps using synthetic data;
- whether the issue can corrupt, disclose, or irreversibly lose data;
- any suggested mitigation.

The maintainer will validate the report, coordinate a fix and disclosure when
appropriate, and credit reporters who request attribution. Because there is no
service-level commitment, do not rely on CoreDb where a guaranteed security
response is required.

## Secret exposure

If a credential is committed, revoke or rotate it immediately. Removing it in a
later commit is insufficient because Git history preserves the value. After
rotation, rewrite affected history if necessary and rerun the repository's
full-history secret scan before making the repository public.

## SQL diagnostic data

Default query diagnostics contain operation, status, timing, and an opaque
fingerprint, not SQL text or bound/rejected values. Execution errors retain
structural details such as positions and column names without automatically
attaching the submitted statement. The `log_values=True` constructor option is
an explicit development-only escape hatch that can expose statement text and
DML values; never enable it for sensitive workloads.

## Repository secret scanning

The `Full-history secret scan` workflow fetches every branch and tag, verifies a
pinned Gitleaks binary by SHA-256, scans `git log --all`, and separately scans
the checked-out worktree. Output is redacted, and reports are not uploaded as
artifacts because a secret report can itself contain sensitive metadata.

Before the repository is made public, Gitleaks 8.30.1 was run locally against
all fetched refs and the worktree on 2026-07-15 and reported zero findings.
This is a point-in-time result, not proof that a future commit is safe; the CI
scan checks subsequent changes.

Run the same checks locally with a trusted Gitleaks installation:

```sh
git fetch --all --tags --prune
gitleaks git --log-opts="--all" --redact --no-banner .
gitleaks dir --redact --no-banner .
```

Do not add an allowlist merely to make CI green. Confirm that a finding is a
synthetic false positive, scope any exception to the narrowest path/commit/rule,
and explain it in review.
