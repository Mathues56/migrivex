"""Deterministic consolidation of the seven preflight cores into findings.

The classifier never parses SQL, never builds a graph and never re-runs a
core: it reads the reports the orchestrator already produced and selects a
declared catalog rule whenever that rule's stated condition holds. Severity
is chosen independently of confidence, is never summed, and never reaches
CRITICAL unless a rule that models a data-destroying consequence carries
direct evidence about an object the reconstructed historical state declares.

Evidence is never invented. When an upstream finding carries no location
(several Core 03/04 findings are object-level), the evidence is anchored on
the candidate statement that produced it, taken from Core 02's own record
for that statement index. When even that is unavailable the evidence is
anchored at the start of the candidate file and the finding says so.
"""

import hashlib
from collections import defaultdict

from .compatibility_model import CompatibilityReport
from .diagnostic_collector import structural_key
from .impact_model import ImpactKind, ImpactReport
from .integrity_model import IntegrityReport
from .lock_model import (
    LockReport,
    LockScope,
    RewriteStatus,
    ScanStatus,
)
from .model import CoverageState, SchemaState
from .operation_model import KnowledgeLevel, OperationKind, OperationReport
from .operation_rules import evaluate
from .risk_catalog import get_rule
from .risk_model import (
    RiskConfidence,
    RiskEvidence,
    RiskFinding,
    RiskRecommendation,
    RiskSeverity,
)
from .security_impact_model import (
    SecurityImpactDirection,
    SecurityImpactReport,
)

_MAX_EVIDENCE = 8
_MAX_LIMITATIONS = 8
_MAX_ORIGIN_RULES = 8

_ORIGINS = ("historical", "candidate")

#: Operations that remove declared structure.
_REMOVAL_KINDS = frozenset({
    OperationKind.DROP_TABLE,
    OperationKind.DROP_COLUMN,
    OperationKind.DROP_INDEX,
    OperationKind.DROP_CONSTRAINT,
    OperationKind.DROP_POLICY,
})

_RENAME_KINDS = frozenset({
    OperationKind.RENAME_COLUMN,
    OperationKind.RENAME_OBJECT,
})

#: Removal kinds whose severity depends on whether the removed object is
#: declared in the reconstructed historical state. They are emitted by the
#: DATA pass, which resolves that question, and never by the STRUCTURAL pass.
_DATA_OWNED_KINDS = frozenset({
    OperationKind.DROP_TABLE,
    OperationKind.TRUNCATE,
    OperationKind.DROP_COLUMN,
})

#: Operation kinds whose statement drops an object of an unidentified kind.
_UNRESOLVED_DROP_AST = "DropStmt"

#: Security families that describe the candidate's own posture. Structural,
#: integrity and coverage correlations are surfaced by the dimension rules
#: instead, so one fact is never reported twice under two dimensions.
_POSTURE_PREFIXES = (
    "SECIMPACT-RLS-",
    "SECIMPACT-POLICY-",
    "SECIMPACT-AUTH-",
    "SECIMPACT-FUNCTION-",
    "SECIMPACT-VIEW-",
    "SECIMPACT-SUPABASE-",
)

_POSTURE_EXACT = frozenset({
    "SECIMPACT-TRANSACTION-001",
    "SECIMPACT-TRANSACTION-002",
    "SECIMPACT-TRANSACTION-003",
})

#: Lock requirement rule id by operation kind. The ids are verbatim Core 06
#: catalog identifiers; the classifier selects the one the operation kind
#: names rather than inventing a new name.
_LOCK_RULE_BY_KIND = {
    "DROP_TABLE": ("LOCK-TABLE-ACCESS-EXCLUSIVE",),
    "TRUNCATE": ("LOCK-TABLE-ACCESS-EXCLUSIVE",),
    "LOCK_TABLE": ("LOCK-TABLE-ACCESS-EXCLUSIVE",),
    "ADD_COLUMN": ("LOCK-COLUMN-ACCESS-EXCLUSIVE",),
    "DROP_COLUMN": ("LOCK-COLUMN-ACCESS-EXCLUSIVE",),
    "RENAME_COLUMN": ("LOCK-COLUMN-ACCESS-EXCLUSIVE",),
    "RENAME_OBJECT": ("LOCK-COLUMN-ACCESS-EXCLUSIVE",),
    "ALTER_COLUMN_TYPE": ("LOCK-COLUMN-ACCESS-EXCLUSIVE",),
    "SET_NOT_NULL": ("LOCK-COLUMN-ACCESS-EXCLUSIVE",),
    "DROP_NOT_NULL": ("LOCK-COLUMN-ACCESS-EXCLUSIVE",),
    "SET_DEFAULT": ("LOCK-COLUMN-ACCESS-EXCLUSIVE",),
    "DROP_DEFAULT": ("LOCK-COLUMN-ACCESS-EXCLUSIVE",),
    "ADD_CONSTRAINT": ("LOCK-CONSTRAINT-ACCESS-EXCLUSIVE",),
    "DROP_CONSTRAINT": ("LOCK-CONSTRAINT-ACCESS-EXCLUSIVE",),
    "VALIDATE_CONSTRAINT": (
        "LOCK-CONSTRAINT-VALIDATE-SHARE-UPDATE-EXCLUSIVE",
    ),
    "DROP_INDEX": ("LOCK-INDEX-DROP-ACCESS-EXCLUSIVE",),
    "REINDEX": ("LOCK-INDEX-REINDEX",),
    "INSERT": ("LOCK-TABLE-ROW-EXCLUSIVE",),
    "UPDATE": ("LOCK-TABLE-ROW-EXCLUSIVE",),
    "DELETE": ("LOCK-TABLE-ROW-EXCLUSIVE",),
    "ANALYZE": ("LOCK-TABLE-SHARE-UPDATE-EXCLUSIVE",),
}

#: One consequence token per rule. Two rules never share a token, so the
#: finding identity of two different observations is never the same.
_CONSEQUENCES = {
    "PREFLIGHT-STRUCTURAL-001": "declared_object_removed",
    "PREFLIGHT-STRUCTURAL-002": "declared_object_renamed",
    "PREFLIGHT-STRUCTURAL-003": "structural_state_unestablished",
    "PREFLIGHT-STRUCTURAL-004": "operation_semantics_unresolved",
    "PREFLIGHT-DATA-001": "declared_relation_removed_with_data_loss",
    "PREFLIGHT-DATA-002": "declared_column_removed_with_data_loss",
    "PREFLIGHT-DATA-003": "existing_values_may_not_survive_type_change",
    "PREFLIGHT-DATA-004": "rows_deleted_by_dml",
    "PREFLIGHT-DATA-005": "existing_rows_must_satisfy_new_restriction",
    "PREFLIGHT-DEPENDENCY-001": "declared_dependents_reference_target",
    "PREFLIGHT-DEPENDENCY-002": "impact_on_other_objects_unknown",
    "PREFLIGHT-DEPENDENCY-003": "transitive_chain_reaches_target",
    "PREFLIGHT-INTEGRITY-001": "foreign_key_target_unresolved",
    "PREFLIGHT-INTEGRITY-002": "foreign_key_structurally_inconsistent",
    "PREFLIGHT-INTEGRITY-003": (
        "constraint_not_validated_against_existing_rows"
    ),
    "PREFLIGHT-INTEGRITY-004": "declared_uniqueness_removed",
    "PREFLIGHT-LOCK-001": "blocking_lock_required",
    "PREFLIGHT-LOCK-002": "required_lock_conflicts_with_concurrent_access",
    "PREFLIGHT-LOCK-003": "table_rewrite_possible",
    "PREFLIGHT-LOCK-004": "table_scan_possible",
    "PREFLIGHT-OPERATIONAL-001": "declared_timeout_only",
    "PREFLIGHT-OPERATIONAL-002": "duration_and_contention_not_estimated",
    "PREFLIGHT-OPERATIONAL-003": "candidate_parse_incomplete",
    "PREFLIGHT-SECURITY-001": "security_posture_may_weaken",
    "PREFLIGHT-SECURITY-002": "security_contract_changed",
    "PREFLIGHT-SECURITY-003": "security_change_requires_review",
    "PREFLIGHT-SECURITY-004": "security_posture_not_comparable",
    "PREFLIGHT-TRANSACTION-001": "concurrently_inside_transaction_block",
    "PREFLIGHT-TRANSACTION-002": "locks_retained_until_transaction_end",
    "PREFLIGHT-TRANSACTION-003": (
        "security_change_transaction_context_unknown"
    ),
    "PREFLIGHT-COMPATIBILITY-001": "no_documented_safe_conversion",
    "PREFLIGHT-COMPATIBILITY-002": "external_contract_changed",
    "PREFLIGHT-COMPATIBILITY-003": "declared_dependents_affect_client",
    "PREFLIGHT-COMPATIBILITY-004": "version_dependent_change_unverified",
    "PREFLIGHT-COVERAGE-001": "core_not_executed",
    "PREFLIGHT-COVERAGE-002": "core_coverage_partial",
    "PREFLIGHT-COVERAGE-003": "shared_budget_exhausted",
}

#: Contextual next steps. Never corrective SQL, never a safety claim, never
#: a suggestion to disable a security mechanism.
_RECOMMENDATIONS = {
    "PREFLIGHT-STRUCTURAL-001": (
        RiskRecommendation(
            "Enumerate every declared object that references the removed "
            "object before the change is applied.",
            "A removal is a structural fact; the set of dependents is a "
            "separate, declared question.",
            "Re-run the analysis with the dependency report and confirm each "
            "reported dependent is accounted for.",
        ),
    ),
    "PREFLIGHT-STRUCTURAL-002": (
        RiskRecommendation(
            "Confirm that every declared reference to the old name is "
            "updated in the same change.",
            "Renames break declared references; the model cannot see clients "
            "outside the analyzed text.",
            "Re-run the analysis and check that no compatibility finding "
            "still names the previous identifier.",
        ),
    ),
    "PREFLIGHT-STRUCTURAL-003": (
        RiskRecommendation(
            "Supply the complete migration history so the declared "
            "structural state can be reconstructed.",
            "An incomplete history means the observed classification is not "
            "an upper bound on the risk.",
            "Re-run the analysis with the full history and confirm the "
            "structural_state coverage domain reports a complete state.",
        ),
    ),
    "PREFLIGHT-STRUCTURAL-004": (
        RiskRecommendation(
            "Review the statement core 02 could not fully classify.",
            "An unresolved operation can hide a structural effect.",
            "Re-read the statement and confirm its effect matches the "
            "reported operation kind.",
        ),
    ),
    "PREFLIGHT-DATA-001": (
        RiskRecommendation(
            "Confirm that the rows of the removed relation are either "
            "exported or no longer needed.",
            "Dropping a declared relation removes its data; this core only "
            "observes the declaration.",
            "Compare the relation named here with the declared historical "
            "state and confirm the data requirement with the owner.",
        ),
    ),
    "PREFLIGHT-DATA-002": (
        RiskRecommendation(
            "Confirm that the removed column is exported or unused before "
            "the change is applied.",
            "Dropping a column discards its values; no value is read here.",
            "Check the column against the declared historical state and "
            "confirm no downstream reader depends on it.",
        ),
    ),
    "PREFLIGHT-DATA-003": (
        RiskRecommendation(
            "Verify that existing values fit the new type before applying "
            "the change.",
            "The type pair is known but the stored values are not.",
            "Counting non-conforming values on a copy of the data answers "
            "the question the static model cannot.",
        ),
    ),
    "PREFLIGHT-DATA-004": (
        RiskRecommendation(
            "Confirm that deleting every row of the relation is intended.",
            "The statement declares no predicate; the model cannot know "
            "whether the intent was a scoped delete.",
            "Re-read the statement and confirm the absence of a WHERE "
            "clause is deliberate.",
        ),
    ),
    "PREFLIGHT-DATA-005": (
        RiskRecommendation(
            "Verify that existing rows satisfy the new restriction before "
            "the constraint is validated.",
            "Validation fails on violating rows and leaves the constraint "
            "unvalidated.",
            "Counting violating rows on a copy of the data establishes the "
            "answer.",
        ),
    ),
    "PREFLIGHT-DEPENDENCY-001": (
        RiskRecommendation(
            "Review each declared dependent reported by the impact analysis.",
            "A declared dependency is not proof of breakage, but it is "
            "proof of a relationship.",
            "Re-run the analysis and confirm every reported dependent is "
            "either updated or intentionally left.",
        ),
    ),
    "PREFLIGHT-DEPENDENCY-002": (
        RiskRecommendation(
            "Resolve the target identity so its dependents can be "
            "established.",
            "An unresolved target means impact on other objects is unknown, "
            "not absent.",
            "Re-run the analysis with a schema-qualified target and confirm "
            "the impact resolves.",
        ),
    ),
    "PREFLIGHT-DEPENDENCY-003": (
        RiskRecommendation(
            "Walk the reported transitive chain and confirm each hop is "
            "reviewed.",
            "A chain longer than one hop is easy to miss in review.",
            "Re-read the reported path and confirm each object on it was "
            "considered.",
        ),
    ),
    "PREFLIGHT-INTEGRITY-001": (
        RiskRecommendation(
            "Declare the referenced relation so the foreign key target can "
            "be resolved.",
            "An unresolved target leaves referential intent unverified.",
            "Re-run the analysis with the referenced table declared and "
            "confirm the target resolves.",
        ),
    ),
    "PREFLIGHT-INTEGRITY-002": (
        RiskRecommendation(
            "Reconcile the declared foreign-key columns and types on both "
            "sides.",
            "A structural mismatch means the constraint does not describe "
            "the relation it names.",
            "Re-read both declarations and confirm the column count and "
            "types agree.",
        ),
    ),
    "PREFLIGHT-INTEGRITY-003": (
        RiskRecommendation(
            "Confirm the deferred validation is scheduled before the "
            "constraint is relied on.",
            "A NOT VALID constraint does not check existing rows.",
            "Re-run the analysis after declaring VALIDATE and confirm the "
            "validation finding is gone.",
        ),
    ),
    "PREFLIGHT-INTEGRITY-004": (
        RiskRecommendation(
            "Confirm nothing relies on the uniqueness the constraint "
            "guaranteed.",
            "Removing a unique or primary-key constraint relaxes a declared "
            "invariant.",
            "Compare the removed constraint with the declared constraints "
            "reported for the same relation.",
        ),
    ),
    "PREFLIGHT-LOCK-001": (
        RiskRecommendation(
            "Schedule the change for a window where the required lock can "
            "be acquired.",
            "The lock mode is documented; contention and duration are not "
            "estimated here.",
            "Observing lock waits on a comparable environment answers what "
            "the static model cannot.",
        ),
    ),
    "PREFLIGHT-LOCK-002": (
        RiskRecommendation(
            "Plan for concurrent readers or writers being blocked while the "
            "lock is held.",
            "The required mode conflicts with a documented concurrent "
            "access pattern.",
            "Confirm the maintenance window against the access pattern of "
            "the relation named here.",
        ),
    ),
    "PREFLIGHT-LOCK-003": (
        RiskRecommendation(
            "Confirm whether the conversion rewrites the table before "
            "scheduling it.",
            "Whether this specific type pair rewrites is not verified.",
            "Re-running the analysis with a declared PostgreSQL version "
            "narrows the answer where the model supports it.",
        ),
    ),
    "PREFLIGHT-LOCK-004": (
        RiskRecommendation(
            "Plan for a full table scan while the operation runs.",
            "A scan reads every existing row and may fail on violating "
            "data.",
            "Estimating the relation size on a comparable environment "
            "answers what the static model cannot.",
        ),
    ),
    "PREFLIGHT-OPERATIONAL-001": (
        RiskRecommendation(
            "Confirm the declared timeout is the value the deployment "
            "expects.",
            "Only the declared value is observed; the effective server "
            "setting is unknown.",
            "Re-reading the deployment configuration establishes the "
            "effective value.",
        ),
    ),
    "PREFLIGHT-OPERATIONAL-002": (
        RiskRecommendation(
            "Treat duration, contention and downtime as unmeasured until "
            "observed.",
            "This core estimates none of them.",
            "Measuring on a comparable environment supplies what the static "
            "model cannot.",
        ),
    ),
    "PREFLIGHT-OPERATIONAL-003": (
        RiskRecommendation(
            "Fix the parse failure before relying on this analysis.",
            "Statements after a parse failure are not analyzed.",
            "Re-run the analysis after the statement parses and confirm the "
            "operations coverage domain is complete.",
        ),
    ),
    "PREFLIGHT-SECURITY-001": (
        RiskRecommendation(
            "Review the declared security change with the owner of the "
            "affected relation.",
            "The direction is a declared potential weakening, not an "
            "observed exposure.",
            "Confirm the effective permissions after the change through a "
            "mechanism outside this analysis.",
        ),
    ),
    "PREFLIGHT-SECURITY-002": (
        RiskRecommendation(
            "Confirm every declared consumer of the changed security "
            "contract is updated.",
            "The contract is declared; effective behaviour is not verified.",
            "Re-run the analysis and confirm no consumer still relies on "
            "the previous contract.",
        ),
    ),
    "PREFLIGHT-SECURITY-003": (
        RiskRecommendation(
            "Review the declared security change with a person who owns the "
            "authorization model.",
            "The model records the change; it does not judge it.",
            "Confirm the authorization model matches the intent after the "
            "change.",
        ),
    ),
    "PREFLIGHT-SECURITY-004": (
        RiskRecommendation(
            "Treat the security comparison as inconclusive rather than "
            "clean.",
            "An incomplete snapshot means the observed classification is "
            "not an upper bound.",
            "Re-run the analysis with the security intake complete and "
            "confirm the security coverage domain completes.",
        ),
    ),
    "PREFLIGHT-TRANSACTION-001": (
        RiskRecommendation(
            "Move the CONCURRENTLY operation outside the declared "
            "transaction block.",
            "PostgreSQL rejects CONCURRENTLY inside a transaction block.",
            "Re-running the analysis after the change confirms the "
            "transaction finding is gone.",
        ),
    ),
    "PREFLIGHT-TRANSACTION-002": (
        RiskRecommendation(
            "Keep the enclosing transaction short so the lock is released "
            "promptly.",
            "Locks are held until the enclosing transaction ends.",
            "Reviewing the statements in the same block establishes how "
            "long the lock is held.",
        ),
    ),
    "PREFLIGHT-TRANSACTION-003": (
        RiskRecommendation(
            "Declare the transaction context of the security-related "
            "change.",
            "The absence of a declared BEGIN proves nothing.",
            "Re-reading the deployment script establishes the context.",
        ),
    ),
    "PREFLIGHT-COMPATIBILITY-001": (
        RiskRecommendation(
            "Identify a documented conversion for the declared type pair "
            "or declare an explicit conversion.",
            "No documented safe path exists in the consulted catalog.",
            "Re-running the analysis with an explicit conversion confirms "
            "the model records it.",
        ),
    ),
    "PREFLIGHT-COMPATIBILITY-002": (
        RiskRecommendation(
            "Confirm external consumers of the changed contract are "
            "updated.",
            "The contract is declared; clients outside the analyzed text "
            "are unknown.",
            "Re-running the analysis after the client update confirms the "
            "contract finding is resolved.",
        ),
    ),
    "PREFLIGHT-COMPATIBILITY-003": (
        RiskRecommendation(
            "Review the declared dependent objects together with the "
            "resolved impact report.",
            "Compatibility adds the client-facing consequence of a "
            "dependency the impact analysis already resolved.",
            "Confirm each reported dependent is updated or intentionally "
            "left.",
        ),
    ),
    "PREFLIGHT-COMPATIBILITY-004": (
        RiskRecommendation(
            "Declare the target PostgreSQL version so version-gated cases "
            "can be evaluated.",
            "Without a version the model withholds version-specific "
            "conclusions.",
            "Re-running the analysis with a declared version narrows the "
            "result where the catalog supports it.",
        ),
    ),
    "PREFLIGHT-COVERAGE-001": (
        RiskRecommendation(
            "Treat the absent component as unmeasured, not as clean.",
            "A component that did not run established nothing.",
            "Re-run the analysis so the component executes and reports "
            "coverage.",
        ),
    ),
    "PREFLIGHT-COVERAGE-002": (
        RiskRecommendation(
            "Treat the partial component as bounded rather than complete.",
            "A partial report cannot support the conclusions of a complete "
            "one.",
            "Re-run the analysis with a larger budget and confirm the "
            "component reports complete coverage.",
        ),
    ),
    "PREFLIGHT-COVERAGE-003": (
        RiskRecommendation(
            "Raise the shared budget or reduce the input size, then re-run.",
            "The ledger refused work, so the analysis is truncated.",
            "Confirm the resource_usage ledger reports no refused work after "
            "the re-run.",
        ),
    ),
}


def _severity_order():
    return {str(value): index for index, value in enumerate(RiskSeverity)}


def _text(value):
    return isinstance(value, str) and bool(value)


def _flatten_text(values):
    """Flatten nested tuples into one tuple of non-empty strings.

    Upstream cores sometimes nest a shared limitation tuple inside a
    per-requirement tuple; the consolidated contract requires flat strings.
    """

    flat = []

    for value in values:
        if isinstance(value, str):
            if value:
                flat.append(value)
        elif isinstance(value, (tuple, list)):
            flat.extend(_flatten_text(value))

    return tuple(dict.fromkeys(flat))


def _as_evidence(item, origin_rule, origin_core):
    """Convert one upstream evidence object, or return ``None``."""

    file = getattr(item, "file", None)
    line = getattr(item, "line", None)
    column = getattr(item, "column", None)

    if not _text(file):
        return None

    if type(line) is not int or line < 1:
        return None

    if type(column) is not int or column < 1:
        return None

    origin = getattr(item, "origin", "candidate")

    if origin not in _ORIGINS:
        origin = "candidate"

    statement_kind = getattr(item, "statement_kind", None)

    if not _text(statement_kind):
        statement_kind = getattr(item, "statement_type", None)

    if not _text(statement_kind):
        statement_kind = None

    offset = getattr(item, "offset", None)

    if type(offset) is not int or offset < 0:
        offset = None

    generation = getattr(item, "generation", None)

    if type(generation) is not int or generation < 1:
        generation = None

    return RiskEvidence(
        file=file,
        line=line,
        column=column,
        origin_rule=origin_rule,
        origin_core=origin_core,
        statement_kind=statement_kind,
        offset=offset,
        origin=origin,
        generation=generation,
    )


def _operation_evidence(record, origin_rule, origin_core):
    evidence = None if record is None else record.evidence

    if evidence is None:
        return None

    return _as_evidence(evidence, origin_rule, origin_core)


def _evidence_order(evidence):
    """Total ordering over evidence, tolerating an absent generation.

    ``RiskEvidence.identity_key`` ends with ``generation``, which is
    ``None`` when the upstream report did not name one. ``None`` and ``int``
    are not comparable, so the optional field is normalized for ordering
    only; the identity itself is never altered.
    """

    key = evidence.identity_key()

    return (*key[:-1], -1 if key[-1] is None else key[-1])


def _dedupe(evidence):
    seen = {}
    for item in evidence:
        seen.setdefault(item.identity_key(), item)

    return tuple(
        sorted(seen.values(), key=_evidence_order)
    )


def _finding_id(rule_id, dimension, subject, statement_index, consequence,
                evidence):
    key = (
        rule_id,
        str(dimension),
        subject,
        statement_index,
        consequence,
        tuple(sorted(_evidence_order(item) for item in evidence)),
    )

    digest = hashlib.sha256(repr(key).encode("ascii")).hexdigest()

    return f"PF-{digest[:16]}"


def _qualified_parts(qualified):
    if not _text(qualified):
        return None

    parts = qualified.split(".")

    if len(parts) == 2 and all(parts):
        return parts[0], parts[1], None

    if len(parts) == 3 and all(parts):
        return parts[0], parts[1], parts[2]

    if len(parts) == 1 and parts[0]:
        return None, parts[0], None

    return None


class RiskClassifier:
    """Consolidate seven core reports into declared catalog findings."""

    def __init__(self, limits=None):
        self.limits = limits

    # -- public API -----------------------------------------------------

    def classify(
        self,
        *,
        candidate_filename,
        operations,
        candidate_operations,
        state,
        impact,
        compatibility,
        integrity,
        lock,
        security,
        state_coverage=None,
        sources=(),
        budget_exhausted=(),
    ):
        """Return the consolidated findings for one analyzed candidate.

        ``state_coverage`` is the Core 01 :class:`CoverageState` for the
        reconstructed history. The structural state object itself carries
        no completeness statement, so completeness is supplied separately
        rather than inferred.
        """

        self._validate(
            candidate_filename, operations, state, impact, compatibility,
            integrity, lock, security, state_coverage,
        )

        builder = _Builder(
            candidate_filename,
            operations,
            tuple(candidate_operations or ()),
            state,
            impact,
            compatibility,
            integrity,
            lock,
            security,
            state_coverage,
            tuple(sources or ()),
            tuple(budget_exhausted or ()),
        )

        return builder.build()

    # -- validation -----------------------------------------------------

    @staticmethod
    def _validate(
        candidate_filename, operations, state, impact, compatibility,
        integrity, lock, security, state_coverage,
    ):
        if not _text(candidate_filename):
            raise TypeError("Candidate filename required")

        checks = (
            (operations, OperationReport, "OperationReport"),
            (state, SchemaState, "SchemaState"),
            (impact, ImpactReport, "ImpactReport"),
            (compatibility, CompatibilityReport, "CompatibilityReport"),
            (integrity, IntegrityReport, "IntegrityReport"),
            (lock, LockReport, "LockReport"),
            (security, SecurityImpactReport, "SecurityImpactReport"),
        )

        for value, kind, name in checks:
            if not isinstance(value, kind):
                raise TypeError(f"{name} required")

        if state_coverage is not None and not isinstance(
            state_coverage, CoverageState
        ):
            raise TypeError("CoverageState required")


class _Builder:
    """One classification pass over already-produced reports."""

    def __init__(self, filename, operations, candidate_operations, state,
                 impact, compatibility, integrity, lock, security,
                 state_coverage, sources, budget_exhausted):
        self.filename = filename
        self.operations = operations
        self.candidate = candidate_operations
        self.state = state
        self.state_coverage = state_coverage
        self.impact = impact
        self.compatibility = compatibility
        self.integrity = integrity
        self.lock = lock
        self.security = security
        self.sources = sources
        self.budget_exhausted = budget_exhausted

        self.by_index = {}
        self.signals = {}

        for record in candidate_operations:
            if record.evidence is None:
                continue

            index = record.evidence.statement_index
            self.by_index.setdefault(index, record)
            self.signals.setdefault(index, evaluate(record))

        self.impacts_by_index = {}
        for item in impact.impacts:
            self.impacts_by_index.setdefault(
                item.statement_index, []
            ).append(item)

        self.compat_by_rule = defaultdict(list)
        for item in compatibility.findings:
            self.compat_by_rule[item.rule_id].append(item)

        self.integrity_by_rule = defaultdict(list)
        for item in integrity.findings:
            self.integrity_by_rule[item.rule_id].append(item)

        self.security_by_rule = defaultdict(list)
        for item in security.findings:
            self.security_by_rule[item.rule_id].append(item)

        self.integrity_by_target = defaultdict(list)
        for item in integrity.findings:
            if _text(item.target):
                self.integrity_by_target[item.target].append(item)

        self.lock_by_index = {
            item.statement_index: item for item in lock.operations
        }

        self.findings = []

    # -- emission -------------------------------------------------------

    def anchor(self, statement_index, origin_rule, origin_core,
               upstream=()):
        """Return evidence anchored to ``statement_index``.

        Upstream evidence wins; otherwise Core 02's own record for that
        statement; otherwise the start of the candidate file.
        """

        converted = []

        for item in upstream:
            evidence = _as_evidence(item, origin_rule, origin_core)

            if evidence is not None:
                converted.append(evidence)

        if converted:
            return _dedupe(converted)[:_MAX_EVIDENCE]

        record = self.by_index.get(statement_index)
        evidence = _operation_evidence(record, origin_rule, origin_core)

        if evidence is not None:
            return (evidence,)

        if self.candidate:
            first = self.candidate[0]
            evidence = _operation_evidence(
                first, origin_rule, "operation_intelligence"
            )

            if evidence is not None:
                return (evidence,)

        return (
            RiskEvidence(
                file=self.filename,
                line=1,
                column=1,
                origin_rule=origin_rule,
                origin_core=origin_core,
            ),
        )

    def emit(self, rule_id, subject, statement_index, message, *,
             evidence, severity=None, confidence=None, origin_rules=(),
             origin_cores=(), conditions=(), unknowns=(), limitations=()):
        rule = get_rule(rule_id)

        if rule is None:
            raise KeyError(f"Unregistered preflight rule: {rule_id}")

        if not subject:
            raise ValueError("Finding subject required")

        evidence = _dedupe(evidence)[:_MAX_EVIDENCE]

        if not evidence:
            raise ValueError("Finding evidence required")

        merged_limitations = _flatten_text(
            (*rule.limitations, *limitations)
        )[:_MAX_LIMITATIONS]

        observed_origins = _flatten_text(origin_rules)[:_MAX_ORIGIN_RULES]

        observed_cores = _flatten_text(origin_cores)

        consequence = _CONSEQUENCES[rule_id]

        finding = RiskFinding(
            finding_id=_finding_id(
                rule_id, rule.dimension, subject, statement_index,
                consequence, evidence,
            ),
            rule_id=rule_id,
            dimension=rule.dimension,
            severity=rule.severity if severity is None else severity,
            confidence=(
                rule.confidence if confidence is None else confidence
            ),
            subject=subject,
            statement_index=statement_index,
            message=message,
            consequence=consequence,
            evidence=evidence,
            recommendations=_RECOMMENDATIONS.get(rule_id, ()),
            origin_rules=observed_origins or rule.origin_rules,
            origin_cores=observed_cores,
            conditions=_flatten_text(conditions),
            unknowns=_flatten_text(unknowns),
            limitations=merged_limitations,
        )

        self.findings.append(finding)

        return finding

    # -- convenience ----------------------------------------------------

    def _upstream(self, bucket, statement_index, target=None):
        """Upstream findings of one bucket at a statement index."""

        result = []

        for item in bucket:
            if item.statement_index != statement_index:
                continue

            if target is not None and item.target != target:
                continue

            result.append(item)

        return tuple(result)

    def _upstream_evidence(self, items):
        evidence = []

        for item in items:
            evidence.extend(getattr(item, "evidence", ()) or ())

        return tuple(evidence)

    def _upstream_evidence_at(self, bucket, statement_index, rule_ids):
        """Evidence of the named rules recorded for one statement.

        An upstream finding about a different statement is a different
        object; anchoring one statement's evidence on another statement's
        location would invent a fact.
        """

        evidence = []

        for rule_id in rule_ids:
            for item in bucket.get(rule_id, ()):
                if item.statement_index != statement_index:
                    continue

                evidence.extend(getattr(item, "evidence", ()) or ())

        return tuple(evidence)

    def _confidence_for(self, record):
        if record is None:
            return RiskConfidence.STATIC_EVIDENCE

        if record.knowledge == KnowledgeLevel.RECOGNIZED:
            return RiskConfidence.STATIC_EVIDENCE

        if record.knowledge == KnowledgeLevel.PARTIAL:
            return RiskConfidence.INFERRED

        return RiskConfidence.UNKNOWN

    # -- build ----------------------------------------------------------

    def build(self):
        self._structural()
        self._data()
        self._dependency()
        self._integrity()
        self._lock()
        self._operational()
        self._security()
        self._transaction()
        self._compatibility()
        self._coverage()

        order = _severity_order()

        unique = {}

        for finding in self.findings:
            unique.setdefault(structural_key(finding), finding)

        return tuple(sorted(
            unique.values(),
            key=lambda item: (
                order[str(item.severity)],
                item.rule_id,
                item.statement_index,
                item.subject,
                item.finding_id,
            ),
        ))

    # -- STRUCTURAL -----------------------------------------------------

    def _structural(self):
        for record in self.candidate:
            if record.evidence is None:
                continue

            index = record.evidence.statement_index
            target = record.target or record.kind.value

            if record.kind in _DATA_OWNED_KINDS:
                # DROP TABLE / TRUNCATE / DROP COLUMN are reported once, by
                # the DATA pass, which knows whether the object is declared
                # in the reconstructed state.
                continue

            if (
                record.kind in _REMOVAL_KINDS
                or record.ast_type == _UNRESOLVED_DROP_AST
            ):
                upstream_rules = [
                    rule_id for rule_id in (
                        "COMP-OBJECT-DROP-TABLE", "COMP-COLUMN-DROP",
                    )
                    if any(
                        item.statement_index == index
                        for item in self.compat_by_rule.get(rule_id, ())
                    )
                ]

                upstream_rules.extend(
                    item.rule_id
                    for item in self.integrity_by_rule.get(
                        "INT-INDEX-DROPPED", ()
                    )
                    if item.statement_index == index
                )

                security_rules = [
                    item.rule_id
                    for item in self.security.findings
                    if (
                        item.rule_id.startswith("SECIMPACT-STRUCTURAL-")
                        or item.rule_id == "SECIMPACT-VIEW-102"
                    )
                    and item.statement_index == index
                ]

                self.emit(
                    "PREFLIGHT-STRUCTURAL-001", target, index,
                    (
                        "The candidate declares the removal of "
                        f"{target} ({record.kind.value})."
                    ),
                    evidence=self.anchor(
                        index, "declared_removal",
                        "operation_intelligence",
                        upstream=(
                            *self._upstream_evidence_at(
                                self.compat_by_rule, index,
                                ("COMP-OBJECT-DROP-TABLE", "COMP-COLUMN-DROP"),
                            ),
                            *self._upstream_evidence_at(
                                self.integrity_by_rule, index,
                                ("INT-INDEX-DROPPED",),
                            ),
                        ),
                    ),
                    confidence=self._confidence_for(record),
                    origin_rules=tuple(
                        dict.fromkeys(
                            (*upstream_rules, *security_rules)
                        )
                    ),
                    origin_cores=(
                        "operation_intelligence", "compatibility",
                        "integrity", "security_impact",
                    ),
                    conditions=(f"operation:{record.kind.value}",),
                    unknowns=record.unknowns,
                )

            if record.kind in _RENAME_KINDS:
                names = [
                    item.rule_id
                    for item in self.compat_by_rule.get(
                        "COMP-OBJECT-RENAME", ()
                    )
                ]

                names.extend(
                    item.rule_id
                    for item in self.compat_by_rule.get(
                        "COMP-COLUMN-RENAME", ()
                    )
                )

                names.extend(
                    item.rule_id
                    for item in self.security.findings
                    if item.rule_id == "SECIMPACT-STRUCTURAL-004"
                    and item.statement_index == index
                )

                self.emit(
                    "PREFLIGHT-STRUCTURAL-002", target, index,
                    (
                        "The candidate declares a rename of "
                        f"{target} ({record.kind.value})."
                    ),
                    evidence=self.anchor(
                        index, "object_renamed", "operation_intelligence",
                    ),
                    confidence=self._confidence_for(record),
                    origin_rules=tuple(dict.fromkeys(names)),
                    origin_cores=(
                        "operation_intelligence", "compatibility",
                        "security_impact",
                    ),
                    conditions=(f"operation:{record.kind.value}",),
                )

        self._structural_state()

        for record in self.candidate:
            if record.evidence is None:
                continue

            if record.knowledge == KnowledgeLevel.RECOGNIZED:
                continue

            index = record.evidence.statement_index

            self.emit(
                "PREFLIGHT-STRUCTURAL-004",
                record.target or record.kind.value,
                index,
                (
                    "Core 02 classified this statement only as "
                    f"{record.knowledge.value}; its full effect is not "
                    "established."
                ),
                evidence=self.anchor(
                    index, "effect_depends_on_unknowns",
                    "operation_intelligence",
                ),
                confidence=self._confidence_for(record),
                origin_cores=("operation_intelligence",),
                conditions=(record.knowledge.value,),
                unknowns=record.unknowns,
            )

    def _structural_state(self):
        upstream = tuple(
            self.integrity_by_rule.get("INT-STATE-INCOMPLETE", ())
        )

        compat = tuple(
            self.compat_by_rule.get("COMP-STATE-UNKNOWN", ())
        )

        incomplete = (
            self.state_coverage is not None
            and not self.state_coverage.complete
        )

        if not upstream and not compat and not incomplete:
            return

        reasons = (
            ()
            if self.state_coverage is None
            else tuple(self.state_coverage.reasons)
        )

        if upstream:
            index = upstream[0].statement_index
            origin_rule = "INT-STATE-INCOMPLETE"
            origin_core = "integrity"
        elif compat:
            index = compat[0].statement_index
            origin_rule = "COMP-STATE-UNKNOWN"
            origin_core = "compatibility"
        else:
            index = self._first_index()
            origin_rule = reasons[0] if reasons else "coverage_incomplete"
            origin_core = "migration_state"

        self.emit(
            "PREFLIGHT-STRUCTURAL-003",
            "structural_state",
            index,
            (
                "The declared structural state is not fully established; "
                "absence of a finding is not evidence that a risk is "
                "absent."
            ),
            evidence=self.anchor(
                index, origin_rule, origin_core, upstream=(*upstream, *compat),
            ),
            origin_rules=tuple(
                dict.fromkeys((
                    *(item.rule_id for item in upstream),
                    *(item.rule_id for item in compat),
                ))
            ),
            origin_cores=tuple(
                dict.fromkeys((
                    *(("integrity",) if upstream else ()),
                    *(("compatibility",) if compat else ()),
                    *(("migration_state",) if incomplete else ()),
                ))
            ),
            conditions=(*reasons, *({"state_incomplete"} if incomplete else ())),
        )

    def _first_index(self):
        for record in self.candidate:
            if record.evidence is not None:
                return record.evidence.statement_index

        return -1

    # -- DATA -----------------------------------------------------------

    def _data(self):
        active = self._active_relations()

        for record in self.candidate:
            if record.evidence is None:
                continue

            index = record.evidence.statement_index
            target = record.target

            if record.kind in (
                OperationKind.DROP_TABLE, OperationKind.TRUNCATE
            ):
                self._data_removal(record, active, index, target)

            if record.kind == OperationKind.DROP_COLUMN:
                self._column_removal(record, index, target)

            if record.kind == OperationKind.ALTER_COLUMN_TYPE:
                self._type_change(record, index, target)

        self._row_delete()
        self._new_restriction()

    def _active_relations(self):
        return {
            (table.identity.schema, table.identity.name)
            for table in self.state.active_tables
        }

    def _relation_declared(self, active, qualified):
        parts = _qualified_parts(qualified)

        if parts is None:
            return False

        schema, name, _ = parts

        if schema is None:
            return any(item[1] == name for item in active)

        return (schema, name) in active

    def _data_removal(self, record, active, index, target):
        kind = record.kind.value
        declared = self._relation_declared(active, target)

        if record.kind == OperationKind.DROP_TABLE:
            trigger = "declared_removal"
        else:
            trigger = "truncate_table"

        self.emit(
            "PREFLIGHT-DATA-001" if declared else "PREFLIGHT-STRUCTURAL-001",
            target or kind,
            index,
            (
                f"The candidate declares {kind} on {target}, a relation the "
                "reconstructed historical state declares."
                if declared else
                f"The candidate declares {kind} on {target}."
            ),
            evidence=self.anchor(
                index, trigger, "operation_intelligence",
                upstream=self._upstream_evidence_at(
                    self.compat_by_rule, index,
                    ("COMP-OBJECT-DROP-TABLE",),
                ),
            ),
            confidence=RiskConfidence.STATIC_EVIDENCE,
            origin_rules=(
                ("COMP-OBJECT-DROP-TABLE", trigger)
                if declared else (trigger,)
            ),
            origin_cores=(
                "operation_intelligence", "migration_state",
                "compatibility",
            ),
            conditions=(
                f"operation:{kind}",
                (
                    "historical_object_present"
                    if declared else "historical_object_unknown"
                ),
            ),
            unknowns=record.unknowns,
        )

    def _column_removal(self, record, index, target):
        parts = _qualified_parts(target)
        present = False

        if parts is not None:
            schema, table_name, column_name = parts

            if column_name is not None:
                tables = self.state.tables

                for table in tables:
                    if table.identity.name != table_name:
                        continue

                    if schema is not None and table.identity.schema != schema:
                        continue

                    if not table.active:
                        continue

                    if table.column(column_name) is not None:
                        present = True
                        break

        self.emit(
            "PREFLIGHT-DATA-002" if present else "PREFLIGHT-STRUCTURAL-001",
            target or "DROP COLUMN",
            index,
            (
                f"The candidate declares DROP COLUMN on {target}, a column "
                "the reconstructed historical state declares."
                if present else
                f"The candidate declares DROP COLUMN on {target}."
            ),
            evidence=self.anchor(
                index, "declared_removal", "operation_intelligence",
                upstream=self._upstream_evidence_at(
                    self.compat_by_rule, index, ("COMP-COLUMN-DROP",),
                ),
            ),
            confidence=RiskConfidence.STATIC_EVIDENCE,
            origin_rules=(
                ("COMP-COLUMN-DROP", "declared_removal")
                if present else ("declared_removal",)
            ),
            origin_cores=("operation_intelligence", "migration_state"),
            conditions=(
                "column_drop",
                (
                    "historical_column_present"
                    if present else "historical_column_unknown"
                ),
            ),
        )

    def _type_change(self, record, index, target):
        for rule_id in (
            "COMP-TYPE-NARROW", "COMP-TYPE-MODIFIER",
        ):
            for item in self._upstream(
                self.compat_by_rule.get(rule_id, ()), index
            ):
                self.emit(
                    "PREFLIGHT-DATA-003",
                    item.target or target or record.kind.value,
                    index,
                    (
                        "The declared type change may not accommodate the "
                        "values already stored in the column."
                    ),
                    evidence=self.anchor(
                        index, rule_id, "compatibility",
                        upstream=item.evidence,
                    ),
                    confidence=RiskConfidence.INFERRED,
                    origin_rules=(rule_id,),
                    origin_cores=("compatibility", "operation_intelligence"),
                    conditions=item.conditions,
                    unknowns=("stored_values_not_inspected",),
                )

    def _row_delete(self):
        for record in self.candidate:
            if record.evidence is None:
                continue

            index = record.evidence.statement_index
            rules = {
                signal.rule for signal in self.signals.get(index, ())
            }

            if "delete_without_where" not in rules:
                continue

            self.emit(
                "PREFLIGHT-DATA-004",
                record.target or "DELETE",
                index,
                (
                    "The candidate declares a DELETE with no predicate; "
                    "every row of the relation is targeted."
                ),
                evidence=self.anchor(
                    index, "delete_without_where",
                    "operation_intelligence",
                ),
                origin_rules=("delete_without_where",),
                origin_cores=("operation_intelligence",),
                conditions=("delete_without_where",),
                unknowns=("intent_not_established",),
            )

    def _new_restriction(self):
        for record in self.candidate:
            if record.evidence is None:
                continue

            index = record.evidence.statement_index
            analysis = self.lock_by_index.get(index)

            if analysis is None or analysis.scan is None:
                continue

            if analysis.scan.status not in (
                ScanStatus.SCAN_REQUIRED_WITHIN_MODEL,
                ScanStatus.SCAN_POSSIBLE,
            ):
                continue

            conditions = analysis.scan.conditions

            if not (
                "set_not_null" in conditions
                or any(
                    item.startswith("constraint:")
                    and item.split(":", 1)[1] in (
                        "check", "foreign_key", "unique", "primary_key",
                    )
                    for item in conditions
                )
            ):
                continue

            if "not_valid" in conditions:
                continue

            origins = [
                item.rule_id
                for item in self.compat_by_rule.get("COMP-NULL-SET", ())
                if item.statement_index == index
            ]

            origins.extend(
                _scan_origin_rule(item) for item in conditions
                if _scan_origin_rule(item) is not None
            )

            self.emit(
                "PREFLIGHT-DATA-005",
                record.target or record.kind.value,
                index,
                (
                    "The declared change requires existing rows to satisfy "
                    "a restriction that is not verified here."
                ),
                evidence=self.anchor(
                    index, origins[0] if origins else "COMP-NULL-SET",
                    "lock",
                ),
                confidence=RiskConfidence.INFERRED,
                origin_rules=tuple(dict.fromkeys(origins)),
                origin_cores=("lock", "compatibility"),
                conditions=conditions,
                unknowns=("existing_rows_not_inspected",),
                limitations=analysis.scan.limitations,
            )

    # -- DEPENDENCY -----------------------------------------------------

    def _dependency(self):
        for item in self.impact.impacts:
            index = item.statement_index
            subject = item.target or item.operation_kind

            resolved = bool(item.direct or item.transitive)

            if resolved:
                self.emit(
                    "PREFLIGHT-DEPENDENCY-001",
                    subject,
                    index,
                    (
                        "Core 03 reported declared dependents of the "
                        "candidate target."
                    ),
                    evidence=self.anchor(
                        index, "COMP-DEPENDENCY-DIRECT", "impact",
                        upstream=(
                            *(rel.evidence for rel in item.direct),
                            *(rel.evidence for rel in item.transitive),
                        ),
                    ),
                    confidence=RiskConfidence.STATIC_EVIDENCE,
                    origin_rules=(
                        "COMP-DEPENDENCY-DIRECT",
                        "COMP-DEPENDENCY-TABLE-LEVEL",
                        *(
                            ("SECIMPACT-STRUCTURAL-006",)
                            if self.security_by_rule.get(
                                "SECIMPACT-STRUCTURAL-006"
                            ) else ()
                        ),
                    ),
                    origin_cores=("impact", "compatibility", "security_impact"),
                    conditions=(
                        *({"cascade": item.cascade} if item.cascade else ()),
                    ),
                    unknowns=item.unknowns,
                )

            elif (
                item.impact_kind == ImpactKind.UNKNOWN_IMPACT
                or not item.resolved
            ):
                unknowns = tuple(dict.fromkeys((
                    *item.unknowns,
                    *({"impact_unresolved"} if not item.resolved else ()),
                )))

                self.emit(
                    "PREFLIGHT-DEPENDENCY-002",
                    subject,
                    index,
                    (
                        "The impact of this candidate operation on other "
                        "objects could not be established."
                    ),
                    evidence=self.anchor(
                        index, "target_schema_not_stated", "impact",
                    ),
                    confidence=RiskConfidence.UNKNOWN,
                    origin_cores=("impact",),
                    conditions=(item.impact_kind.value,),
                    unknowns=unknowns or ("impact_unresolved",),
                )

            depths = [
                path.depth for path in item.paths
                if type(path.depth) is int and path.depth > 1
            ]

            if depths:
                self.emit(
                    "PREFLIGHT-DEPENDENCY-003",
                    subject,
                    index,
                    (
                        "A declared dependency chain longer than one hop "
                        "reaches the candidate target."
                    ),
                    evidence=self.anchor(
                        index, "COMP-DEPENDENCY-DIRECT", "impact",
                        upstream=tuple(
                            evidence
                            for path in item.paths
                            if type(path.depth) is int and path.depth > 1
                            for evidence in path.evidence
                        ),
                    ),
                    confidence=RiskConfidence.INFERRED,
                    origin_rules=("COMP-DEPENDENCY-DIRECT",),
                    origin_cores=("impact",),
                    conditions=(f"max_depth:{max(depths)}",),
                )

    # -- INTEGRITY ------------------------------------------------------

    def _integrity(self):
        for rule_id in (
            "INT-FK-TARGET-UNKNOWN", "INT-FK-TARGET-AMBIGUOUS",
        ):
            for item in self.integrity_by_rule.get(rule_id, ()):
                self.emit(
                    "PREFLIGHT-INTEGRITY-001",
                    item.target or "foreign_key",
                    item.statement_index,
                    (
                        "A declared foreign-key target could not be "
                        "resolved in the reconstructed state."
                    ),
                    evidence=self.anchor(
                        item.statement_index, rule_id, "integrity",
                        upstream=item.evidence,
                    ),
                    confidence=RiskConfidence.UNKNOWN,
                    origin_rules=(rule_id,),
                    origin_cores=("integrity",),
                    conditions=item.conditions,
                )

        for rule_id in (
            "INT-FK-COLUMN-COUNT-MISMATCH", "INT-FK-TYPE-UNKNOWN",
        ):
            for item in self.integrity_by_rule.get(rule_id, ()):
                self.emit(
                    "PREFLIGHT-INTEGRITY-002",
                    item.target or "foreign_key",
                    item.statement_index,
                    (
                        "A declared foreign key is structurally "
                        "inconsistent with the relation it names."
                    ),
                    evidence=self.anchor(
                        item.statement_index, rule_id, "integrity",
                        upstream=item.evidence,
                    ),
                    confidence=RiskConfidence.STATIC_EVIDENCE,
                    origin_rules=(rule_id,),
                    origin_cores=("integrity",),
                    conditions=item.conditions,
                )

        for rule_id in (
            "INT-FK-NOT-VALID", "INT-CHECK-NOT-VALID",
        ):
            for item in self.integrity_by_rule.get(rule_id, ()):
                self.emit(
                    "PREFLIGHT-INTEGRITY-003",
                    item.target or "constraint",
                    item.statement_index,
                    (
                        "The declared constraint is not validated against "
                        "the rows that already exist."
                    ),
                    evidence=self.anchor(
                        item.statement_index, rule_id, "integrity",
                        upstream=item.evidence,
                    ),
                    confidence=RiskConfidence.STATIC_EVIDENCE,
                    origin_rules=(rule_id,),
                    origin_cores=("integrity",),
                    conditions=item.conditions,
                )

        self._integrity_removal()

    def _integrity_removal(self):
        for record in self.candidate:
            if record.evidence is None:
                continue

            if record.kind != OperationKind.DROP_CONSTRAINT:
                continue

            index = record.evidence.statement_index

            security = tuple(
                item for item in self.security.findings
                if item.rule_id == "SECIMPACT-INTEGRITY-002"
                and item.statement_index == index
            )

            declared = tuple(
                item for item in self.integrity_by_target.get(
                    record.target or "", ()
                )
                if item.rule_id in (
                    "INT-UNIQUE-DECLARED", "INT-PK-DECLARED",
                )
            )

            if not security and not declared:
                continue

            self.emit(
                "PREFLIGHT-INTEGRITY-004",
                record.target or "DROP CONSTRAINT",
                index,
                (
                    "The candidate removes a constraint on a relation that "
                    "declared a primary key or unique constraint."
                ),
                evidence=self.anchor(
                    index, "INT-PK-MISSING", "integrity",
                    upstream=(
                        *(item.evidence for item in security),
                        *(item.evidence for item in declared),
                    ),
                ),
                confidence=RiskConfidence.STATIC_EVIDENCE,
                origin_rules=(
                    "INT-PK-MISSING", "SECIMPACT-INTEGRITY-002",
                ),
                origin_cores=("integrity", "security_impact"),
                conditions=("drop_constraint", "uniqueness_declared"),
            )

    # -- LOCK -----------------------------------------------------------

    def _lock(self):
        for analysis in self.lock.operations:
            index = analysis.statement_index
            subject = analysis.target or analysis.operation_kind
            record = self.by_index.get(index)

            table_modes = tuple(
                requirement for requirement in analysis.requirements
                if requirement.scope == LockScope.TABLE
            )

            if table_modes:
                self.emit(
                    "PREFLIGHT-LOCK-001",
                    subject,
                    index,
                    (
                        "The operation requires a table lock: "
                        + ", ".join(
                            sorted({
                                requirement.mode.value
                                for requirement in table_modes
                            })
                        )
                        + "."
                    ),
                    evidence=self.anchor(
                        index, "LOCK-TABLE-ACCESS-EXCLUSIVE", "lock",
                        upstream=tuple(
                            evidence
                            for requirement in table_modes
                            for evidence in requirement.evidence
                        ),
                    ),
                    confidence=RiskConfidence.INFERRED,
                    origin_rules=_lock_requirement_rules(
                        analysis, record
                    ),
                    origin_cores=("lock",),
                    conditions=_flatten_text(
                        condition
                        for requirement in table_modes
                        for condition in requirement.conditions
                    ),
                    unknowns=analysis.unknowns,
                    limitations=_flatten_text(
                        limitation
                        for requirement in table_modes
                        for limitation in requirement.limitations
                    ),
                )

            conflict_rules = {
                signal.rule_id for signal in analysis.signals
                if signal.rule_id in (
                    "LOCK-CONFLICT-READS", "LOCK-CONFLICT-WRITES",
                )
            }

            if conflict_rules:
                self.emit(
                    "PREFLIGHT-LOCK-002",
                    subject,
                    index,
                    (
                        "The required lock mode conflicts with a documented "
                        "concurrent access pattern."
                    ),
                    evidence=self.anchor(
                        index, "LOCK-CONFLICT-READS", "lock",
                        upstream=tuple(
                            evidence
                            for signal in analysis.signals
                            if signal.rule_id in conflict_rules
                            for evidence in signal.evidence
                        ),
                    ),
                    confidence=RiskConfidence.INFERRED,
                    origin_rules=tuple(sorted(conflict_rules)),
                    origin_cores=("lock",),
                    conditions=_flatten_text(
                        condition
                        for signal in analysis.signals
                        if signal.rule_id in conflict_rules
                        for condition in signal.conditions
                    ),
                    limitations=_flatten_text(
                        limitation
                        for signal in analysis.signals
                        if signal.rule_id in conflict_rules
                        for limitation in signal.limitations
                    ),
                )

            rewrite = analysis.rewrite

            if rewrite is not None and rewrite.status in (
                RewriteStatus.REWRITE_REQUIRED_WITHIN_MODEL,
                RewriteStatus.REWRITE_POSSIBLE,
                RewriteStatus.UNKNOWN,
            ):
                self.emit(
                    "PREFLIGHT-LOCK-003",
                    subject,
                    index,
                    rewrite.reason,
                    evidence=self.anchor(
                        index, "REWRITE-TYPE-CHANGE", "lock",
                    ),
                    confidence=(
                        RiskConfidence.STATIC_EVIDENCE
                        if rewrite.status
                        == RewriteStatus.REWRITE_REQUIRED_WITHIN_MODEL
                        else RiskConfidence.INFERRED
                    ),
                    origin_rules=_rewrite_origin_rules(analysis, record),
                    origin_cores=("lock",),
                    conditions=rewrite.conditions,
                    limitations=rewrite.limitations,
                )

            scan = analysis.scan

            if scan is not None and scan.status in (
                ScanStatus.SCAN_REQUIRED_WITHIN_MODEL,
                ScanStatus.SCAN_POSSIBLE,
            ):
                self.emit(
                    "PREFLIGHT-LOCK-004",
                    subject,
                    index,
                    scan.reason,
                    evidence=self.anchor(
                        index, "SCAN-CREATE-INDEX", "lock",
                    ),
                    confidence=(
                        RiskConfidence.STATIC_EVIDENCE
                        if scan.status
                        == ScanStatus.SCAN_REQUIRED_WITHIN_MODEL
                        else RiskConfidence.INFERRED
                    ),
                    origin_rules=_scan_origin_rules(scan.conditions),
                    origin_cores=("lock",),
                    conditions=scan.conditions,
                    limitations=scan.limitations,
                )

    # -- OPERATIONAL ----------------------------------------------------

    def _operational(self):
        for timeout in self.lock.timeouts:
            index = timeout.get("statement_index", -1)
            setting = timeout.get("setting", "timeout")

            self.emit(
                "PREFLIGHT-OPERATIONAL-001",
                str(setting),
                index,
                (
                    f"The migration declares {setting} = "
                    f"{timeout.get('declared_value')!r}."
                ),
                evidence=self.anchor(
                    index, "TIMEOUT-DECLARED", "lock",
                ),
                confidence=RiskConfidence.STATIC_EVIDENCE,
                origin_rules=("TIMEOUT-DECLARED",),
                origin_cores=("lock",),
                conditions=(
                    f"setting:{setting}",
                    f"scope:{timeout.get('scope')}",
                ),
                limitations=(str(timeout.get("limitation")),),
            )

        index = self._first_index()

        if index >= 0:
            self.emit(
                "PREFLIGHT-OPERATIONAL-002",
                "execution_environment",
                index,
                (
                    "Duration, contention and downtime cannot be estimated "
                    "from migration text alone."
                ),
                evidence=self.anchor(
                    index, "EXECUTION-UNKNOWN-ENVIRONMENT", "lock",
                ),
                confidence=RiskConfidence.UNKNOWN,
                origin_rules=("EXECUTION-UNKNOWN-ENVIRONMENT",),
                origin_cores=("lock",),
                conditions=("always",),
            )

        if self.operations.parse_failed:
            self.emit(
                "PREFLIGHT-OPERATIONAL-003",
                self.filename,
                index if index >= 0 else 0,
                (
                    "The analyzed migration text could not be parsed "
                    "completely; every statement after the failure is "
                    "unanalyzed and no conclusion covers it."
                ),
                evidence=self.anchor(
                    index, "parse_error", "operation_intelligence",
                ),
                confidence=RiskConfidence.STATIC_EVIDENCE,
                origin_rules=("parse_error",),
                origin_cores=("operation_intelligence",),
                conditions=(
                    "parse_error",
                    (
                        "candidate_statements_unanalyzed"
                        if not self.candidate else "candidate_partially_parsed"
                    ),
                ),
                limitations=("evidence_anchored_at_candidate_file_start",),
            )

    # -- SECURITY -------------------------------------------------------

    def _security(self):
        directions = {
            SecurityImpactDirection.POTENTIAL_WEAKENING: (
                "PREFLIGHT-SECURITY-001",
            ),
            SecurityImpactDirection.SECURITY_CONTRACT_CHANGED: (
                "PREFLIGHT-SECURITY-002",
            ),
            SecurityImpactDirection.REVIEW_REQUIRED: (
                "PREFLIGHT-SECURITY-003",
            ),
        }

        for item in self.security.findings:
            if not _is_posture_rule(item.rule_id):
                continue

            targets = directions.get(item.direction)

            if targets is None:
                continue

            rule_id = targets[0]

            self.emit(
                rule_id,
                item.subject,
                item.statement_index,
                item.message,
                evidence=self.anchor(
                    item.statement_index, item.rule_id,
                    "security_impact", upstream=item.evidence,
                ),
                confidence=(
                    RiskConfidence.STATIC_EVIDENCE
                    if rule_id == "PREFLIGHT-SECURITY-002"
                    else RiskConfidence.INFERRED
                ),
                origin_rules=(item.rule_id,),
                origin_cores=("security_impact",),
                conditions=item.conditions,
                limitations=item.limitations,
                unknowns=(
                    () if item.knowledge.value != "unknown"
                    else ("declared_change_only",)
                ),
            )

        self._security_coverage()

    def _security_coverage(self):
        coverage = self.security.coverage

        inconclusive = tuple(
            item for item in self.security.comparisons
            if item.comparison is not None
            and item.comparison.value == "INCONCLUSIVE_COMPARISON"
        )

        reasons = () if coverage is None else coverage.reasons
        incomplete = coverage is None or not coverage.complete

        if not incomplete and not inconclusive:
            return

        index = self._first_index()

        self.emit(
            "PREFLIGHT-SECURITY-004",
            "security_posture",
            index,
            (
                "The security posture could not be compared between the "
                "historical and proposed snapshots."
            ),
            evidence=self.anchor(
                index, "SECIMPACT-COVERAGE-001", "security_impact",
                upstream=tuple(
                    evidence
                    for item in (*self.security.findings, *inconclusive)
                    if item.rule_id.startswith("SECIMPACT-")
                    for evidence in item.evidence
                ),
            ),
            confidence=RiskConfidence.UNKNOWN,
            origin_rules=tuple(
                rule_id for rule_id in (
                    "SECIMPACT-COVERAGE-001", "SECIMPACT-COVERAGE-003",
                )
                if self.security_by_rule.get(rule_id)
            ) or ("SECIMPACT-COVERAGE-001",),
            origin_cores=("security_impact",),
            conditions=(*reasons[:8], *(
                ("inconclusive_comparison",) if inconclusive else ()
            )),
        )

    # -- TRANSACTION ----------------------------------------------------

    def _transaction(self):
        for analysis in self.lock.operations:
            index = analysis.statement_index
            subject = analysis.target or analysis.operation_kind

            by_rule = defaultdict(list)
            for signal in analysis.signals:
                by_rule[signal.rule_id].append(signal)

            concurrent = by_rule.get("LOCK-TRANSACTION-CONCURRENT", ())
            retention = by_rule.get("LOCK-TRANSACTION-RETENTION", ())

            if concurrent:
                self.emit(
                    "PREFLIGHT-TRANSACTION-001",
                    subject,
                    index,
                    (
                        "A CONCURRENTLY operation is declared inside a "
                        "transaction block, which PostgreSQL rejects."
                    ),
                    evidence=self.anchor(
                        index, "LOCK-TRANSACTION-CONCURRENT", "lock",
                        upstream=tuple(
                            evidence
                            for signal in concurrent
                            for evidence in signal.evidence
                        ),
                    ),
                    confidence=RiskConfidence.STATIC_EVIDENCE,
                    origin_rules=(
                        "LOCK-TRANSACTION-CONCURRENT",
                        "SECIMPACT-TRANSACTION-001",
                    ),
                    origin_cores=("lock", "security_impact"),
                    conditions=concurrent[0].conditions,
                )

            if retention:
                self.emit(
                    "PREFLIGHT-TRANSACTION-002",
                    subject,
                    index,
                    (
                        "Locks taken by this operation are held until the "
                        "enclosing transaction ends."
                    ),
                    evidence=self.anchor(
                        index, "LOCK-TRANSACTION-RETENTION", "lock",
                        upstream=tuple(
                            evidence
                            for signal in retention
                            for evidence in signal.evidence
                        ),
                    ),
                    confidence=RiskConfidence.INFERRED,
                    origin_rules=(
                        "LOCK-TRANSACTION-RETENTION",
                        "SECIMPACT-TRANSACTION-002",
                    ),
                    origin_cores=("lock", "security_impact"),
                    conditions=retention[0].conditions,
                )

        for item in self.security_by_rule.get(
            "SECIMPACT-TRANSACTION-003", ()
        ):
            self.emit(
                "PREFLIGHT-TRANSACTION-003",
                item.subject,
                item.statement_index,
                item.message,
                evidence=self.anchor(
                    item.statement_index, item.rule_id,
                    "security_impact", upstream=item.evidence,
                ),
                confidence=RiskConfidence.UNKNOWN,
                origin_rules=(item.rule_id,),
                origin_cores=("security_impact",),
                conditions=item.conditions,
                limitations=item.limitations,
            )

    # -- COMPATIBILITY --------------------------------------------------

    def _compatibility(self):
        self._compat_group(
            "PREFLIGHT-COMPATIBILITY-001",
            ("COMP-TYPE-CROSS", "COMP-TYPE-UNRESOLVED"),
            (
                "The declared type change has no documented safe conversion "
                "path."
            ),
            RiskConfidence.INFERRED,
        )

        self._compat_group(
            "PREFLIGHT-COMPATIBILITY-002",
            ("COMP-EXTERNAL-CONTRACT",),
            "A declared external contract changed.",
            RiskConfidence.INFERRED,
        )

        self._compat_group(
            "PREFLIGHT-COMPATIBILITY-004",
            ("COMP-VERSION-UNKNOWN",),
            (
                "A version-dependent change was evaluated without a declared "
                "PostgreSQL version."
            ),
            RiskConfidence.UNKNOWN,
        )

        self._compat_dependents()

    def _compat_group(self, rule_id, origins, message, confidence):
        for origin in origins:
            for item in self.compat_by_rule.get(origin, ()):
                self.emit(
                    rule_id,
                    item.target or item.operation_kind,
                    item.statement_index,
                    message,
                    evidence=self.anchor(
                        item.statement_index, origin, "compatibility",
                        upstream=item.evidence,
                    ),
                    confidence=confidence,
                    origin_rules=(origin,),
                    origin_cores=("compatibility",),
                    conditions=item.conditions,
                    limitations=item.limitations,
                )

    def _compat_dependents(self):
        groups = {}

        for origin in (
            "COMP-DEPENDENCY-DIRECT", "COMP-DEPENDENCY-TABLE-LEVEL",
        ):
            for item in self.compat_by_rule.get(origin, ()):
                index = item.statement_index
                resolved = any(
                    impact.resolved or impact.direct or impact.transitive
                    for impact in self.impacts_by_index.get(index, ())
                )

                if not resolved:
                    # The unresolved case is reported once, by
                    # PREFLIGHT-DEPENDENCY-002.
                    continue

                key = (index, item.target or item.operation_kind)

                groups.setdefault(key, []).append((origin, item))

        # One finding per statement and target: the two upstream rules
        # describe the same dependent relationship at different levels, and
        # reporting both would be two alerts for one fact.
        for (index, subject), items in groups.items():
            origins = tuple(dict.fromkeys(
                origin for origin, _ in items
            ))

            conditions = []
            limitations = []
            evidence = []

            for _, item in items:
                conditions.extend(item.conditions)
                limitations.extend(item.limitations)
                evidence.extend(item.evidence)

            message = (
                "Declared dependent objects reference the candidate target "
                "and may need to change with it."
            )

            if len(origins) > 1:
                message = (
                    "Declared dependent objects reference the candidate "
                    "target, both directly and at table level, and may need "
                    "to change with it."
                )

            self.emit(
                "PREFLIGHT-COMPATIBILITY-003",
                subject,
                index,
                message,
                evidence=self.anchor(
                    index, origins[0], "compatibility", upstream=evidence,
                ),
                confidence=RiskConfidence.STATIC_EVIDENCE,
                origin_rules=(
                    *origins, "INT-DEPENDENCY-DECLARED",
                ),
                origin_cores=("compatibility", "impact"),
                conditions=conditions,
                limitations=limitations,
            )

    # -- COVERAGE -------------------------------------------------------

    def _coverage(self):
        for source in self.sources:
            if not source.ran:
                index = self._first_index()

                self.emit(
                    "PREFLIGHT-COVERAGE-001",
                    source.core,
                    index,
                    (
                        f"The {source.core} component did not run for this "
                        "analysis; it established nothing."
                    ),
                    evidence=self.anchor(
                        index, "coverage_incomplete", _origin_core(source.core),
                    ),
                    confidence=RiskConfidence.UNKNOWN,
                    origin_cores=(_origin_core(source.core),),
                    conditions=("not_run",),
                    limitations=("not_run_is_not_clean",),
                )
                continue

            if source.complete:
                continue

            index = self._first_index()

            self.emit(
                "PREFLIGHT-COVERAGE-002",
                source.core,
                index,
                (
                    f"The {source.core} component ran with partial coverage; "
                    "its conclusions are bounded."
                ),
                evidence=self.anchor(
                    index, "coverage_incomplete", _origin_core(source.core),
                ),
                confidence=RiskConfidence.UNKNOWN,
                origin_cores=(_origin_core(source.core),),
                conditions=(*source.reasons[:8],),
                limitations=(
                    "observed_classification_is_not_an_upper_bound",
                ),
            )

        if self.budget_exhausted:
            index = self._first_index()

            self.emit(
                "PREFLIGHT-COVERAGE-003",
                "shared_budget",
                index,
                (
                    "The shared analysis budget refused work; the analysis "
                    "is truncated rather than complete."
                ),
                evidence=self.anchor(
                    index, "coverage_incomplete", "migration_state",
                ),
                confidence=RiskConfidence.UNKNOWN,
                origin_cores=("migration_state",),
                conditions=tuple(self.budget_exhausted[:8]),
                limitations=(
                    "truncated_analysis_is_not_complete_analysis",
                ),
            )


def _is_posture_rule(rule_id):
    return rule_id in _POSTURE_EXACT or rule_id.startswith(
        _POSTURE_PREFIXES
    )


def _origin_core(core):
    from .risk_model import CORE_NAMES

    if core in CORE_NAMES:
        return core

    if core == "dependency_graph":
        return "dependency_graph"

    return "operation_intelligence"


def _lock_requirement_rules(analysis, record):
    kind = analysis.operation_kind
    rules = list(_LOCK_RULE_BY_KIND.get(kind, ()))

    flags = () if record is None else record.flags

    if kind == "CREATE_INDEX":
        rules = (
            ("LOCK-INDEX-CONCURRENTLY-NO-BLOCK",)
            if "concurrent" in flags
            else ("LOCK-TABLE-SHARE",)
        )
    elif kind == "REINDEX":
        rules = ("LOCK-INDEX-REINDEX",)
    elif kind == "VACUUM":
        rules = (
            ("LOCK-MAINTENANCE-VACUUM-FULL",)
            if "full" in flags
            else ("LOCK-TABLE-SHARE-UPDATE-EXCLUSIVE",)
        )
    elif kind == "REFRESH_MATERIALIZED_VIEW":
        rules = ("LOCK-MAINTENANCE-REFRESH-MATVIEW",)

    conditions = {
        condition
        for requirement in analysis.requirements
        for condition in requirement.conditions
    }

    if kind == "ADD_CONSTRAINT" and "foreign_key" in conditions:
        rules = [*rules, "LOCK-CONSTRAINT-FK-REFERENCED"]

    return tuple(dict.fromkeys(rules))


def _rewrite_origin_rules(analysis, record):
    flags = () if record is None else record.flags
    status = analysis.rewrite.status if analysis.rewrite else None

    if analysis.operation_kind == "VACUUM" and "full" in flags:
        return ("LOCK-MAINTENANCE-VACUUM-FULL",)

    if analysis.operation_kind == "ADD_COLUMN":
        return ("REWRITE-ADD-COLUMN",)

    if status == RewriteStatus.UNKNOWN:
        return ("REWRITE-NOT-CHECKED",)

    return ("REWRITE-TYPE-CHANGE",)


def _scan_origin_rules(conditions):
    mapping = (
        ("set_not_null", "SCAN-SET-NOT-NULL"),
        ("constraint:check", "SCAN-ADD-CHECK"),
        ("constraint:foreign_key", "SCAN-ADD-FK"),
        ("constraint:primary_key", "SCAN-ADD-PRIMARY-UNIQUE"),
        ("constraint:unique", "SCAN-ADD-PRIMARY-UNIQUE"),
        ("validate_constraint", "SCAN-VALIDATE-CONSTRAINT"),
        ("index_build", "SCAN-CREATE-INDEX"),
    )

    return tuple(dict.fromkeys(
        rule_id for condition, rule_id in mapping
        if condition in conditions
    ))


def _scan_origin_rule(condition):
    for candidate, rule_id in (
        ("set_not_null", "SCAN-SET-NOT-NULL"),
        ("constraint:check", "SCAN-ADD-CHECK"),
        ("constraint:foreign_key", "SCAN-ADD-FK"),
        ("constraint:primary_key", "SCAN-ADD-PRIMARY-UNIQUE"),
        ("constraint:unique", "SCAN-ADD-PRIMARY-UNIQUE"),
        ("validate_constraint", "SCAN-VALIDATE-CONSTRAINT"),
    ):
        if condition == candidate:
            return rule_id

    return None


__all__ = [
    "RiskClassifier",
]
