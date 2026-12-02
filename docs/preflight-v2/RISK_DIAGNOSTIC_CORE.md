# Engine 04, Core 08 — Risk & Diagnostic Intelligence

Status: implemented. This core consolidates the seven earlier cores into one
deterministic diagnosis. It never executes SQL, never contacts a database,
never re-parses with a second parser and never re-builds a second graph.

## What the core is, and what it is not

It is a **consolidation layer**:

- one deterministic classification of the seven reports into catalogued
  findings (`PREFLIGHT-*`),
- one explicit coverage statement per domain,
- one versioned JSON contract,
- one shared analysis budget.

It is **not**:

- a probability score, a numeric risk index, or a 0–100 rating,
- an aggregation by summation,
- a safety guarantee, an audit, or a verification of a live database,
- a replacement for the seven cores: it reads their reports and never
  re-derives their facts.

## Severity and confidence

`RiskSeverity` is `CRITICAL`, `HIGH`, `MEDIUM`, `LOW`, `INFO`.
`RiskConfidence` is `STATIC_EVIDENCE`, `INFERRED`, `UNKNOWN`.

They are **independent**. A CRITICAL finding may be `STATIC_EVIDENCE`
(a declared `DROP TABLE` on a declared relation) or `INFERRED` (a narrowing
type change that may not fit existing values). A HIGH finding may be
`UNKNOWN` (an unresolved foreign-key target). Severity is never derived
from confidence and confidence never raises severity.

The aggregate severity of a result is the **highest severity present**, a
maximum — never a sum, never an average, never a product.

A finding is `CRITICAL` only when a rule that models a data-destroying
consequence carries direct evidence about an object the reconstructed
historical state declares. Only `PREFLIGHT-DATA-001` can reach CRITICAL, and
the contract validator rejects any response where a CRITICAL finding comes
from another rule.

## The rule catalog

37 rules with stable identifiers in ten families:

| Family | Rules | Focus |
| --- | --- | --- |
| `STRUCTURAL` | 4 | object removal, rename, unknown state, unresolved operation |
| `DATA` | 5 | relation/column removal, type narrowing, `DELETE`, new restriction |
| `COMPATIBILITY` | 4 | type conversion, external contract, dependents, version |
| `DEPENDENCY` | 3 | dependents, unknown impact, transitive chain |
| `INTEGRITY` | 4 | unresolved FK target, inconsistent FK, deferred validation, uniqueness removal |
| `LOCK` | 4 | blocking lock, conflict, rewrite, scan |
| `SECURITY` | 4 | potential weakening, contract change, review required, incomparable |
| `TRANSACTION` | 3 | `CONCURRENTLY` in a block, lock retention, unknown context |
| `OPERATIONAL` | 3 | declared timeout, unestimated duration, parse failure |
| `COVERAGE` | 3 | core not run, partial coverage, budget exhausted |

Every rule carries the upstream rule identifiers it consolidates
(`origin_rules`) so a finding is always traceable to the core that
established the fact. No upstream rule is restated under a new name and no
rule exists merely to inflate a count.

A rule fires only when its declared condition holds for the supplied
reports. The classifier reads what the cores produced and does not invent a
fact to reach a rule.

## Evidence

`RiskFinding.evidence` may not be empty. When an upstream finding carries no
location (several Core 03/04 findings are object-level), the evidence is
anchored on the candidate statement that produced it, taken from Core 02's
own record for that statement index. When even that is unavailable the
evidence is anchored at the start of the candidate file and the finding
records the limitation.

Upstream evidence from a different statement is never reused: an
observation about statement 3 is not evidence about statement 7.

## Identity and deduplication

A finding's identity is `(rule_id, dimension, subject, statement_index,
consequence, sorted evidence identity)`. Two observations collapse only when
every component agrees; they are then merged keeping the stronger severity
and the stronger confidence and the union of metadata. Different objects,
different statements and different consequences are never merged.

Correlation is reported separately: `resource_usage.correlated_subjects`
counts the subjects for which more than one rule reported a finding, so a
reader can see that several dimensions pointed at one object without the
findings themselves being folded together.

## Recommendations

Every finding carries zero or more `RiskRecommendation` values with three
mandatory parts: `action`, `rationale`, `verification`. A recommendation
never contains corrective SQL, never claims a migration is safe and never
suggests disabling a security mechanism.

## Where the facts come from

The classifier consumes the reports of Cores 01–07 as produced by the
orchestrator. It performs no parsing, no graph building and no security
analysis of its own. See `preflight_engine.py`.
