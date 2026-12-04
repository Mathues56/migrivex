# Developer Experience — Phase 04 Report

GitHub Action. Adds a static CI layer that reviews changed migrations between
two Git revisions and reports through annotations, a Job Summary and optional
SARIF. No engine was rebuilt, no seventh engine was created, version 0.2.0 is
unchanged, and nothing was pushed or published.

## Commands

| Command | Purpose |
| --- | --- |
| `migrivex ci --base REV --head REV [--policy MODE] [--json]` | Review changed migrations; JSON on stdout, exit code is the contract. |
| `migrivex ci ... --policy report-only\|fail-on-high\|fail-on-critical` | Policy gate. |
| `migrivex ci ... --fail-on-incomplete` | Turn incomplete coverage into a policy violation. |
| `migrivex ci ... --format summary\|sarif [--output FILE]` | Write a report file (or to stdout). |
| `migrivex ci ... --json-report FILE` | Always write the machine JSON, whatever `--format` is. |
| `migrivex ci ... --sarif FILE` | Also write a SARIF 2.1.0 log. |
| `migrivex ci ... --annotations` | Emit GitHub annotations (on stderr). |
| `migrivex ci ... --write-step-summary` | Append to `$GITHUB_STEP_SUMMARY`. |

## Audit outcome (REUSE / EXTEND / NEW)

- **REUSE:** `mcp_server` engines via the Migration Preflight V2 orchestrator
  (`MigrationPreflightEngine`, `DiagnosticLimits`, `serialize_result`,
  `validate_response`); `project.DEFAULT_DIRECTORIES`; the CLI dispatch shape;
  the developer layer's pattern for in-process commands and serialization.
- **EXTEND:** `cli.py` gained `CI_COMMANDS` and in-process dispatch;
  `scripts/check_bandit.py` gained four reviewed same-class findings;
  `SECURITY.md` count updated.
- **NEW:** `src/sql_toolkit/ci/` (model, git, change_detection,
  migration_selection, analysis_adapter, engine, policy, annotations, summary,
  sarif, serialization, commands); `action.yml`;
  `.github/workflows/action-validation.yml`; `tests/ci_fixtures.py` and three
  `test_ci_*.py` files.

No engine contract was changed. The preflight engine already consolidates AST,
structural state, operations, dependencies, compatibility, integrity, locks and
security impact, so CI reuses it rather than running the six engines
separately.

## Action architecture

Composite action (`action.yml`):

1. set up Python;
2. install Migrivex **from the action's own revision** (`github.action_path`),
   never from the analyzed project and never from an unpinned PyPI release;
3. resolve base/head (PR base commit on `pull_request`, else `HEAD~1`);
4. run `migrivex ci` once, writing the JSON report to `runner.temp`, plus the
   selected format, SARIF, annotations and Job Summary;
5. a dedicated **Enforce policy** step fails the job on a violation or an
   operational error, after the outputs are recorded.

## Change detection

`ci.git` + `ci.change_detection` list additions, modifications, removals and
renames between two validated revisions using `git diff --name-status -z`, keep
only `.sql` files directly inside the discovered migration directory, read
content with `git cat-file` (never touching the working tree), and mark the
change set incomplete when the history cannot be fully walked (shallow clone).

## Migration selection

`ci.migration_selection` separates candidates (added/modified/renamed) from
history (modified/removed base content), orders candidates by filename, and
models the apply sequence (each candidate analyzed against base history plus
the candidates before it). The lexicographic-order limitation is stated in the
result.

## Analysis integration

`ci.analysis_adapter` runs `MigrationPreflightEngine` per candidate, validates
the versioned JSON contract, and maps findings to the CI model preserving rule
id, severity, confidence, subject, dimension and evidence location. A candidate
that fails analysis contributes a reason and no findings — never a pass.

## Policy engine

`ci.policy` maps findings + coverage to `CiOutcome`. Default is `report-only`.
`fail-on-high` / `fail-on-critical` gate on severity; `fail-on-incomplete`
escalates partial coverage to a violation. A partial analysis is never reported
as `passed`.

## Exit codes

`0` passed, `1` setup error, `2` policy violation, `3` partial, `4` usage
error. Documented in `CI_POLICY.md` and enforced in tests.

## Annotations, Job Summary, SARIF

- Annotations: escalating levels, workflow-command escaping (`%`, CR, LF in
  messages; `:`/`,` in properties), real locations only, capped at 100, on
  stderr.
- Job Summary: version, revisions, changed files, coverage, severity counts,
  evidence (file/line), policy result, limitations; escaped and size-bounded.
- SARIF 2.1.0: rules per id, locations only when a line exists, severity →
  level mapping, deterministic ordering, provenance in run properties.

## Supply chain security

Explicit-argument, `shell=False` Git with validated revisions, minimal
non-interactive environment, bounded timeout and output; no
`pull_request_target`; no secrets; no SQL; no network; annotations escaped; CI
report paths are the workflow author's (trusted) and may be outside the project.

## Defects found and fixed

1. `--base -x` collided with the documented exit code: argparse's default
   usage exit is `2` (= policy violation). A custom parser now returns `4`
   (usage) with a JSON envelope.
2. `--annotations` with `--json` wrote workflow commands to **stdout**,
   corrupting the JSON. Annotations now go to **stderr**; a regression test
   asserts stdout stays parseable.
3. Removed migrations were not detected (Git reports the deleted path in the
   `new_path` slot for `D`); `_classify` now checks the path actually present.

## Verification

| Check | Result |
| --- | --- |
| unittest | **2283** (2225 baseline + 58 CI) |
| selftest | 103 / 103 |
| MCP regression | ok, 12 tools |
| ruff | clean |
| bandit | 0 High/Medium, gate exit 0 (17 reviewed low) |
| wheel + sdist | built |
| twine check | PASSED |
| isolated install | wheel installs; `migrivex ci` runs |
| action.yml | valid composite schema |
| workflow YAML | valid |
| SARIF | schema-keyed 2.1.0, deterministic, locations verified |
| git diff --check | clean |

## End-to-end (local)

Exercised against synthetic temporary repositories: no changes (`passed`),
added migration (`partial` with findings), destructive change (`CRITICAL`,
`policy-violation`), invalid revision (`setup-error`), missing migration
directory (`setup-error`), Unicode and space paths, rename, removal, and a
hostile filename carrying `::error::` (clean JSON, escaped annotation).

## Honest limits

- The action installs Migrivex from the repository containing `action.yml`; a
  consumer must pin the action reference. No tag is published as part of this
  phase.
- The remote GitHub Actions run of `action-validation.yml` has **not** been
  executed here. It is authored and YAML-validated locally only; its remote
  status is unknown until the workflow runs on GitHub.
- The lexicographic order of multiple new migrations is a model, not the real
  apply order.

## Boundaries

Version 0.2.0 unchanged. No SQL, no database, no credentials, no telemetry. No
`git add .`, no push, no tag, no release, no PyPI or Marketplace publication.
`assets/design-v3/` untouched.
