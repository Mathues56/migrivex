# GitHub Action

The official Migrivex Action reviews the PostgreSQL migrations changed between
two Git revisions and reports findings as annotations, a Job Summary and an
optional SARIF log. It is **static**: it never executes SQL, never connects to a
database, never runs the analyzed repository's code and never sends telemetry.

## What it is

A composite action defined in `action.yml` at the repository root. It installs
Migrivex **from the action's own revision** (the repository that contains
`action.yml`), then runs `migrivex ci`. It never installs anything from the
analyzed project.

## Usage

```yaml
name: Migration Review

on:
  pull_request:

permissions:
  contents: read

jobs:
  migrivex:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0          # full history so the base commit is reachable
          persist-credentials: false

      - uses: Mathues56/migrivex@v0.2.0
        with:
          policy: fail-on-high
```

> **Reference the action by a commit SHA or a released tag you have verified.**
> The example above is illustrative. Until a tag is published, pin the action
> to the commit that contains this file. Do not use a moving branch.

Using the action from this repository during development (no publication
required):

```yaml
      - uses: ./
        with:
          policy: report-only
```

## Inputs

| Input | Default | Meaning |
| --- | --- | --- |
| `project` | `.` | Project directory containing the migrations. |
| `migrations` | *(auto)* | Migration directory relative to `project`. Defaults to the auto-discovered directory. |
| `base` | *(auto)* | Base revision. On a `pull_request`, defaults to the PR base commit; otherwise `HEAD~1`. |
| `head` | `HEAD` | Head revision. |
| `policy` | `report-only` | `report-only`, `fail-on-high` or `fail-on-critical`. |
| `fail-on-incomplete` | `false` | Turn an incomplete analysis into a policy violation. |
| `format` | `json` | Report format written to `output`: `json`, `summary` or `sarif`. |
| `output` | *(none)* | File to write the selected report to. |
| `sarif-file` | *(none)* | Also write a SARIF 2.1.0 log to this path. |
| `annotations` | `true` | Emit GitHub annotations for findings. |
| `step-summary` | `true` | Append a Markdown report to the Job Summary. |

## Outputs

| Output | Meaning |
| --- | --- |
| `analysis-status` | `ok`, `partial` or `blocked`. |
| `policy-status` | `passed`, `policy-violation`, `partial`, `setup-error` or `usage-error`. |
| `changed-files` | Number of migration files changed between the revisions. |
| `finding-count` | Number of findings observed. |
| `report-path` | Path of the selected report file, if one was written. |
| `sarif-path` | Path of the SARIF file, if one was written. |

The outputs are read from a JSON report the action writes to
`${{ runner.temp }}`, so they are available even when the policy fails.

## Behaviour

The action runs the review, records the outputs, and then has a dedicated
**Enforce policy** step:

- `policy-violation` → the job fails with an error annotation.
- `setup-error` / `usage-error` → the job fails (the review could not run).
- `passed` / `partial` → the job succeeds. A `partial` result is **not** an
  approval; it means coverage was incomplete and is reported as such.

## Permissions

The action needs only `contents: read`. It does not need `security-events:
write` unless you choose to upload the SARIF to Code Scanning yourself:

```yaml
permissions:
  contents: read
  security-events: write   # only if you upload SARIF below
```

```yaml
      - uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: migrivex.sarif
        if: always()
```

The upload is never performed by the action itself — it is the workflow's
choice, gated on permissions the repository may not grant forks.

## Exit codes (`migrivex ci`)

| Code | Meaning |
| ---: | --- |
| `0` | Analysis completed and the policy passed. |
| `1` | Setup error (bad revision, no migration directory, Git failure). |
| `2` | Policy violation. |
| `3` | Analysis completed but partial (incomplete coverage). |
| `4` | Usage error (bad arguments, unknown policy). |

## Limitations

- Only the **stdio** server and the local CLI are involved; no network service.
- The comparison is over the migration directory at each revision; the real
  application order of several new migrations in one change is modelled
  lexicographically and that limitation is stated in the result.
- A shallow clone that lacks the base commit yields an incomplete change set,
  reported as `partial`, never as a pass.
- A clean result is not a safety guarantee: it is static analysis of declared
  text only.
