# Migrivex V2 — Engine 05 — Core 06 Report

```
Implementation status: complete — Evidence Preservation Core implemented,
  integrated, tested and validated. No earlier engine was rebuilt.

Directed Core 05 audit:
  A. Group atomicity — CONFIRMED DEFECT, FIXED. `build_groups` existed and
     the policy docs said a policy is never budgeted without its table, but
     `select` and `verify` never received the groups. Group keys are now
     wired into both, the group includes the parent table itself as a member,
     admission is whole-group-or-none, and the verifier drops a whole optional
     group rather than a member. Regression tests cover all three.
  B. Requirement association vs satisfaction — CONFIRMED DEFECT, FIXED.
     Core 05 counted a requirement satisfied when a category-linked unit was
     selected. Core 06 verifies the (kind, attribute) fact
     (`evidence_validator.verify_requirement`); a category link alone is
     UNSATISFIED, an unverifiable category is UNSUPPORTED.
  C. Token estimate spread framing — no change required. The estimator was
     already documented as a heuristic with spread, not a bound; Core 06 keeps
     it framed that way in metrics and coverage.
  D. Evidence after recount — CONFIRMED DEFECT, FIXED. Post-recount decisions
     marked a unit selected even when the verifier had dropped it;
     `_decisions` now emits selected=True only for keys in the kept set.

Evidence registry:
  identity_from(evidence) returns None for a record without a usable
  file/line/column — no position is invented. record_from_unit preserves each
  origin; deduplicate keys on the full record key including the engine, so two
  engines that saw the same site remain two records. Bounded by max_records,
  max_evidence and max_identities, with every truncation named in resources.

Provenance tracking:
  ProvenanceTracker observes membership at RANKING, EXPANSION, COMPRESSION and
  BUDGET, records first/last stage per identity, and reports the stage a key
  disappeared after. Losses are attributed there, once.

Structural identity validation:
  The identity key is the eight-field tuple (kind, schema, name, subobject,
  signature length + joined signature, generation, quoted). Two schemas or two
  generations of one name never collapse. historical_continuity is a reported
  dimension: if both generations of an object were admitted and only one
  survives selection, coverage is PARTIAL with reason
  generation_collapsed_in_selection.

Requirement verification:
  REQUIREMENT_FACTS maps each category to the fact that establishes it.
  SATISFIED requires the fact among selected units; UNSATISFIED with reason
  linked_units_selected_but_no_supporting_fact when only the link exists.
  Supported categories: table_definition, object_identity, rls_state,
  policies, roles, grants, security_evidence, dependencies,
  direct_dependencies, constraints, integrity_evidence, columns, indexes,
  column_type. Unverifiable categories return UNSUPPORTED, never satisfied.

Evidence continuity:
  original_evidence = preserved_evidence + omitted_evidence holds on every
  row (invariant-checked). A unit whose evidence site is outside the supplied
  history is a source_unavailable loss, not a silent omission.
  unavailable_evidence counts selected units that declare no evidence at all.

Loss detection:
  Twelve kinds: source_unavailable, retrieval_omission, expansion_omission,
  representation_omission, budget_omission, mandatory_evidence_missing,
  broken_reference, ambiguous_identity, conflicting_evidence,
  unsupported_fact, coverage_incomplete, resource_limit. Each maps to exactly
  one stage. Deduplicated by (identity, kind, stage, reason), capped by
  max_losses with the truncation reported.

Reference integrity:
  Every unit with evidence is validated against the registry. A reference
  that does not resolve is a broken_reference loss and PARTIAL references
  coverage. A registry cap (invalid_references scenario) is detected.

Conflict preservation:
  A conflict is two values for one SINGLE-VALUED attribute (security.rls,
  column_type.type). Set-valued attributes — several roles on one policy,
  several foreign keys on one table — are several true statements and never
  conflict. A preserved conflict is also a conflicting_evidence loss and a
  limitation (conflicts_preserved_not_resolved); it is never resolved.

  DEFECT FOUND AND FIXED DURING THIS CORE: conflict detection happened to
  group on (kind, attribute, ordinal) across all subjects, so a policy granted
  to two roles was reported as a "conflict" whose origins collapsed to one,
  and `EvidenceConflict` (which required two origins) raised TaskV3Error —
  crashing the audit. Two corrections: (1) conflicts are restricted to
  single-valued attributes via structural_normalizer.conflicting_values, used
  by the compressor, the deduplicator and the engine alike; (2) the contract
  now requires two VALUES and at least one ORIGIN, so a single-engine conflict
  is representable without repeating an origin to reach a count.

Security V2 integration:
  `audit(..., security=report)` consumes a Motor 03 report; never re-runs it.
  Incomplete coverage becomes a coverage_incomplete loss and PARTIAL security
  coverage. Absent — NOT_RUN, never "complete".

Preflight V2 integration:
  Same treatment for Motor 04 via `preflight=report`. Absent — NOT_RUN.

Budget feedback:
  Budget omissions from Core 05 decisions become budget_omission losses at
  BUDGET. A mandatory requirement left without a supporting fact is a
  mandatory_evidence_missing loss at EVIDENCE. Bytes/tokens themselves are not
  re-measured here; Core 05's verification stands.

Coverage propagation:
  Eleven dimensions reported separately, never merged into one percentage:
  structural_identity, facts, dependencies, evidence, requirements, security,
  preflight, historical_continuity, representation, budget, references.
  A previously missing three (dependencies, historical_continuity,
  representation) are now emitted — they were declared in COVERAGE_DIMENSIONS
  but never produced.

Resource accounting:
  evidence_examined, work and truncations are reported. Limits bound every
  collection; each truncation is named.

Determinism:
  Sorted iteration everywhere; identical input produces an identical report.
  Covered by DeterminismTest and confirmed across repeated benchmark runs.

Fact Recall: 0.193 pooled (internal retention over declared facts; two
  budget-pressure scenarios render 299 and 867 facts under a 100–400 token
  window). Not ground truth.
Evidence Recall: 0.906 pooled (internal retention over registry evidence
  sites). Not ground truth, and not a claim of 100 %.
Mandatory Requirement Recall: 0.381 pooled (mandatory requirements from Task
  Intelligence that carry their supporting fact). Not ground truth.
Detected omissions: 8 / 8 introduced by the benchmark.
Undetected omissions: 0 introduced; detection of unknown losses is not claimed.
Broken references: 0 in the default scenarios; the invalid_references scenario
  reports exactly the references its registry cap broke.
Budget violations: none — every selection fit the window; pressure scenarios
  report their omissions instead of exceeding it.

Benchmark:
  scripts/benchmark_evidence_preservation_v3.py — 12 scenarios, 1.2–6.5 ms,
  traced peak ≤ 47 KB, all deterministic. Detection rate of introduced
  omissions 1.0; invariant failures 0. Pooled evidence recall 0.906, pooled
  mandatory recall 0.381, pooled fact recall 0.215. These are reported as
  separate quantities; no 100 % evidence recall is asserted.

New tests: 43 (42 in tests/test_context_v3_evidence.py, 1 net new
  set-valued regression in tests/test_context_v3_compression.py; two existing
  conflict fixtures were corrected to use a single-valued attribute)
Total tests: 1,770
Selftests: 103
MCP regression: 47 stdio checks over 10 tools, unchanged
Ruff: clean (src tests scripts)
Bandit: 0 Medium, 0 High (5 Low, pre-existing, reviewed in SECURITY.md);
  scripts/check_bandit.py passes
Dependency integrity: pip check clean; no new production dependency
Wheel validation: wheel and sdist built in a temp dir, twine check PASSED for
  both, all 36 context_v3 modules present, installed in an independent venv
  without tiktoken and exercised there (adapter_available() false, run
  succeeded as ESTIMATED, 11 coverage dimensions emitted)

Known limitations:
  The audit sees only what earlier cores declared; absence in the registry is
  not proof of absence in the database. Verification is a fact-presence check,
  not a correctness or enforcement proof. Most non-structural categories are
  UNSUPPORTED. Conflicts are detected only on single-valued attributes and are
  preserved, never resolved. Provenance is positional and does not track file
  revisions. Metrics are internal retention, not ground-truth recall.
  Benchmark detection covers only the omissions it introduced. Synthetic
  fixtures only.

Modified files:
  src/sql_toolkit/context_v3/evidence_model.py (new)
  src/sql_toolkit/context_v3/evidence_registry.py (new)
  src/sql_toolkit/context_v3/provenance_tracker.py (new)
  src/sql_toolkit/context_v3/evidence_validator.py (new)
  src/sql_toolkit/context_v3/loss_analyzer.py (new)
  src/sql_toolkit/context_v3/evidence_engine.py (new)
  src/sql_toolkit/context_v3/structural_normalizer.py (SINGLE_VALUED,
    conflicting_values)
  src/sql_toolkit/context_v3/semantic_deduplicator.py (conflicts_in delegates)
  src/sql_toolkit/context_v3/compression_rules.py (deduplicate_facts uses the
    single-valued predicate)
  src/sql_toolkit/context_v3/budget_selector.py (group-aware selection)
  src/sql_toolkit/context_v3/budget_verifier.py (group-aware verification)
  src/sql_toolkit/context_v3/token_budget_engine.py (groups wired, kept-based
    decisions)
  src/sql_toolkit/context_v3/__init__.py (exports)
  tests/test_context_v3_evidence.py (new)
  tests/test_context_v3_compression.py (conflict fixture + set-valued test)
  scripts/benchmark_evidence_preservation_v3.py (new)
  docs/context-v3/EVIDENCE_PRESERVATION_CORE.md, PROVENANCE_CONTRACT.md,
    REQUIREMENT_VERIFICATION.md, V2_ENGINE_05_CORE_06_REPORT.md (new)
  docs/context-v3/ARCHITECTURE.md, ROADMAP.md, BENCHMARK_METHODOLOGY.md,
    LIMITATIONS.md (updated)
  CHANGELOG.md, README.md, README.pt-BR.md

Remaining blockers: none for Core 06.

Next core: Cache & Retrieval Intelligence

SQL executed: NO
Database modified: NO
External AI APIs used: NO
New production dependencies: NO
Git commit: NO
Git push: NO
Release published: NO
```
