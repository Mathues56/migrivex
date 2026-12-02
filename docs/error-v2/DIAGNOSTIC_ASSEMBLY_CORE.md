# Diagnostic Assembly (Engine 06, Core 07)

Core 07 consolidates the six earlier cores into one final representation of a
diagnosis. It copies facts; it never derives a new cause.

## Status values

| Status | Meaning |
| --- | --- |
| `complete_within_model` | Assembled with no truncation and no incomplete dimension. **Does not** mean the root cause is confirmed or the live database was verified. |
| `partial` | At least one evidence dimension is incomplete (a source was not consulted or a stage did not run). |
| `unsupported` | No bounded hypothesis could be produced for the condition. |
| `invalid_request` | The request could not be parsed as an error. |
| `resource_limit` | A cap removed evidence or hypotheses that the report had. |
| `empty` | Nothing to diagnose. |

`complete_within_model` is deliberately named: it is complete *as a static
model*, nothing more.

## Assembly invariants

Three invariants are enforced, because a truncated or reordered diagnostic can
mislead:

1. **Every evidence id a hypothesis cites exists in the delivered evidence
   set**, or the hypothesis is downgraded and records
   `supporting_evidence_omitted`. A hypothesis that arrives claiming
   `supported_by_static_evidence` but lost every citation is turned into
   `unknown`; it is never left claiming support it no longer shows.
2. **A removed hypothesis takes its recommendations with it.** A
   recommendation whose category had hypotheses in the untruncated report and
   none in the delivered one is dropped as an orphan.
3. **A contradiction must still show its contra evidence.** A hypothesis that
   arrived `contradicted_by_available_evidence` but whose contra evidence was
   omitted becomes `unknown` with `contradiction_evidence_unavailable`.

## Ordering

Ordering is data, not a score (`diagnostic_catalog.py`):

- Hypotheses: state rank, then category, object, rule, id.
- Recommendations: destructive last, then status rank, then rule, id.

`STATE_RANK` orders states by how much the engine could establish, **not** by
how likely a cause is. There are no percentages anywhere in the output.

## Hypothesis linking

A recommendation's link to a hypothesis is conservative. The resolution
catalog is keyed by SQLSTATE, not by a root-cause rule, so the assembly only
asserts a link when **exactly one** kept hypothesis shares the recommendation's
category. Zero or several candidates yields `hypothesis: null` rather than a
guess.

## Coverage

Coverage is reported per dimension, never collapsed into a percentage. A stage
that never ran is `not_run` or `unknown`, and absence of findings is never
turned into absence of problems.

## Limitations

Limitations are merged from every stage report and augmented with the stages
that did not run (`no_correlation_report`, `no_evidence_report`). A diagnosis
that could not consult an engine says so in the delivered document.

## Public API

```python
from sql_toolkit.error_v2 import DiagnosticAssembly, DiagnosticRequest

result = DiagnosticAssembly().assemble(
    request=DiagnosticRequest(sqlstate="42P01", condition="undefined_table"),
    root_cause=root_cause_report,
    correlation=correlation_report,
    resolution=resolution_report,
    evidence=evidence_report,
)
```
