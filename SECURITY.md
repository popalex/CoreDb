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

Known limitations include the absence of parameterized query binding, an
unversioned application payload format, and unbounded resource use when opening
large or hostile database files. These limitations are documented publicly and
must not be treated as security guarantees.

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
