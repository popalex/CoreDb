# Project instructions

## Writing

Apply the `unslop` skill to all prose, including chat replies, commit messages,
PR descriptions, documentation, and code comments. Read
`~/.codex/skills/unslop/SKILL.md` before finalizing text.

## Commit messages and pull requests

These are mandatory project rules. Follow the examples and requirements in
[CONTRIBUTING.md](CONTRIBUTING.md#commit-messages).

- Every commit must have a clear subject, a blank line, and a short body.
  Explain the problem or motivation and the resulting behavior. Subject-only
  messages are not acceptable. Usually two to four body sentences are enough.
- Use the same standard for squash and merge commit messages. Replace generated
  messages that only repeat a PR title, number, or list of commits.
- Every PR must explain the problem, the resulting behavior, and validation.
  Include compatibility, data-integrity, and migration effects when relevant.
  Use [.github/pull_request_template.md](.github/pull_request_template.md),
  including when creating a PR through the CLI or API.
- Keep descriptions concise and specific. Avoid file-by-file inventories,
  repeated test results, generic checklists, and the history of the conversation.
  Add a reproducer or design reasoning only when needed to assess the change.
- Report only checks actually performed. Distinguish local results from CI and
  state relevant untested conditions. Update the PR description when its scope
  or validation changes.

Read these rules before creating a commit, opening or editing a PR, or merging.
