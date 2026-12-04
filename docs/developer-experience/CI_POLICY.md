# CI policy

`migrivex ci` turns the findings observed between two revisions into a stable
outcome. A policy never decides *whether the analysis ran*; it decides *what
result to report* once it has.

## The six states

| State | Meaning |
| --- | --- |
| **Analysis completed** | The pipeline ran over the change set and coverage was complete. |
| **Findings identified** | The analysis produced one or more findings (any severity). |
| **Policy violation** | A finding at or above the configured threshold, or `fail-on-incomplete` with incomplete coverage. |
| **Analysis partial** | The pipeline ran but coverage was incomplete (for example a component hit its budget, or the change set could not be fully walked). |
| **Operational failure** | The pipeline could not run (bad revision, missing migration directory, Git failure). Reported as `setup-error`. |
| **Invalid configuration** | A malformed request (unknown policy, bad argument). Reported as `usage-error`. |

Findings and a policy violation are distinct: findings exist with any policy
mode (including `report-only`), but only a `fail-on-*` policy turns a finding
into a violation.

## Modes

| Mode | Fails on |
| --- | --- |
| `report-only` (default) | Nothing found; fails only on an operational error. |
| `fail-on-high` | A `HIGH` or `CRITICAL` finding. |
| `fail-on-critical` | A `CRITICAL` finding. |

The default is **`report-only`** because it is the conservative choice: a new
user gets the report without a surprising red build, and turns the gate on
deliberately after reviewing the findings that apply to their project.

## Incomplete analysis

An incomplete analysis never becomes `passed`:

- With the default (`fail-on-incomplete = false`), the outcome is **`partial`**
  (exit code `3`). A workflow may tolerate this or not; the result states it.
- With `fail-on-incomplete = true`, the outcome is a **policy violation**
  (exit code `2`) with reason `incomplete_analysis`.

In both cases the report says `coverage_complete: false`. A partial result is
never presented as a safety approval, and the Job Summary states "Analysis:
partial".

## Exit codes

| Code | Outcome |
| ---: | --- |
| `0` | `passed` |
| `1` | `setup-error` |
| `2` | `policy-violation` |
| `3` | `partial` |
| `4` | `usage-error` |

## Severity and confidence

Severity is the consequence class if a finding is real (`CRITICAL` … `INFO`).
Confidence is how firmly it is established (`STATIC_EVIDENCE`, `INFERRED`,
`UNKNOWN`) and is preserved from the engine that produced it. A finding with
`UNKNOWN` confidence is not "safe"; it is an admission that the consequence
could not be established. Policy thresholds are on **severity**, and the
confidence is always shown so a reader can weigh it.

## What a policy never does

- It never sums, averages or scores severities.
- It never infers live database state.
- It never converts a hypothesis into a confirmed fact.
- It never reports a partial analysis as an approval.
