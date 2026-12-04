# CI security

The CI layer runs inside a privileged context (a workflow) over an **untrusted**
repository (the analyzed project). The design separates trusted action code
from untrusted data and never gives the untrusted side a way to influence what
runs.

## Trust boundary

- **Trusted:** the `action.yml` and the Migrivex package it installs, both from
  the action's own revision. The workflow author controls inputs.
- **Untrusted:** every file and Git object of the analyzed repository — paths,
  filenames, SQL text, commit messages and event payloads.

The action installs Migrivex from `${{ github.action_path }}` and never runs a
script from the analyzed project, never installs a dependency the project
declares, and never executes SQL.

## Git access

All Git calls go through `sql_toolkit.ci.git`:

- explicit argument lists, `shell=False`;
- revisions validated by `validate_revision` (hex/short refs only; a value
  starting with `-` is rejected; no whitespace or shell metacharacters);
- `--end-of-options` before `rev-parse`, and `--` before paths, so a revision
  or path can never be read as an option;
- a minimal, non-interactive environment (`GIT_TERMINAL_PROMPT=0`,
  `GIT_ASKPASS=""`, no credential helper), `GIT_OPTIONAL_LOCKS=0`;
- bounded output size and a wall-clock timeout;
- only read operations: `rev-parse`, `diff`, `cat-file`, `ls-tree`,
  `merge-base`, `rev-parse --is-shallow-repository`. Nothing is checked out,
  no hook is run.

## Workflow-command injection

GitHub expands `::command` lines from *both* stdout and stderr. A finding
message or a filename arrives from the analyzed repository, so it is escaped
before it is emitted:

- annotation **message** bodies: `%` → `%25`, CR → `%0D`, LF → `%0A`;
- annotation **properties** (`file`, `title`): additionally `:` → `%3A`,
  `,` → `%2C`.

A filename containing `\n::error::...` therefore cannot start a new command.
Annotations are written to **stderr** so they never corrupt the JSON on
stdout. The action-validation workflow includes an adversarial fixture that
proves a hostile filename still yields clean JSON.

## Job Summary

Values derived from the repository (paths, rule ids, messages) are escaped for
Markdown — newlines collapsed, backslash/backtick/pipe/angle-bracket escaped —
so they cannot break a table cell or inject HTML. The summary is size-bounded.

## Writes

- `--output`, `--json-report`, `--sarif` and `GITHUB_STEP_SUMMARY` write to
  paths chosen by the **workflow author** (trusted), which may legitimately be
  outside the project (e.g. `${{ runner.temp }}`). They are not confined to the
  analyzed repository, because the author already controls them. Relative paths
  resolve against the project.
- Nothing is written unless those options are given.

## Permissions and forks

- The action needs only `contents: read`.
- It never uses `pull_request_target`. On `pull_request`, the checked-out head
  is the untrusted code and is treated as data; the action code comes from the
  action reference, not the PR.
- No secrets are read. SARIF upload is left to the workflow and gated on
  `security-events: write`, which forks usually lack.

## What the layer never does

- No `shell=True`; no command read from a config file.
- No SQL executed, no database contacted, no credentials collected.
- No network connection during analysis.
- No telemetry.
- No unbounded subprocess: every Git call has a timeout and an output cap.
