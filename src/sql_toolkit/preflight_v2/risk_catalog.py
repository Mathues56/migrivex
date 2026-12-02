"""Deterministic catalog of consolidated preflight diagnostic rules.

Identifiers are stable ``PREFLIGHT-<FAMILY>-NNN`` strings. Each rule names
the upstream rules it consolidates; it never restates an upstream rule
under a new name. Upstream identifiers are preserved verbatim in
:attr:`RiskRule.origin_rules` so a reader can always trace a consolidated
finding back to the core that established it.

Rules are not created to inflate a count. Every entry here is reachable by
the classifier, and the classifier only emits a rule when its declared
conditions hold for the supplied reports.

Severity here is a *ceiling*, not an assertion: the classifier may select a
lower severity when the consequence is not established, and may only reach
``CRITICAL`` when a rule that models a data-destroying consequence carries
direct evidence. Confidence is chosen independently of severity.
"""

from dataclasses import dataclass
from types import MappingProxyType

from .risk_model import RiskConfidence, RiskDimension, RiskSeverity

D_ = RiskDimension
S_ = RiskSeverity
C_ = RiskConfidence


@dataclass(frozen=True, slots=True)
class RiskRule:
    """One consolidated diagnostic rule.

    ``origin_rules`` lists the upstream rule identifiers this rule
    correlates. A value ending in ``*`` is a prefix family; it is still a
    verbatim upstream identifier prefix, never a new name.
    """

    rule_id: str
    family: str
    dimension: RiskDimension
    description: str
    condition: str
    severity: RiskSeverity
    confidence: RiskConfidence
    origin_rules: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    reference: str | None = None

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise ValueError("Rule id required")

        if not self.rule_id.startswith("PREFLIGHT-"):
            raise ValueError("Rule id must be namespaced")

        if not isinstance(self.dimension, RiskDimension):
            raise ValueError("Invalid risk dimension")

        if not isinstance(self.severity, RiskSeverity):
            raise ValueError("Invalid risk severity")

        if not isinstance(self.confidence, RiskConfidence):
            raise ValueError("Invalid risk confidence")

        if not isinstance(self.family, str) or not self.family:
            raise ValueError("Family required")

        if not self.rule_id.startswith(f"PREFLIGHT-{self.family}-"):
            raise ValueError("Rule id must match its family")

        for name in ("origin_rules", "limitations"):
            value = getattr(self, name)

            if not isinstance(value, tuple):
                raise ValueError(f"{name} must be immutable")

            if not all(isinstance(item, str) and item for item in value):
                raise ValueError(f"Invalid {name}")


#: Every consolidated rule, in stable declaration order.
_RULES = (
    # -- STRUCTURAL ------------------------------------------------------
    RiskRule(
        "PREFLIGHT-STRUCTURAL-001", "STRUCTURAL", D_.STRUCTURAL,
        "The candidate removes a declared object.",
        "DROP TABLE / DROP COLUMN / DROP CONSTRAINT / DROP INDEX / "
        "DROP VIEW / DROP FUNCTION",
        S_.HIGH, C_.STATIC_EVIDENCE,
        origin_rules=(
            "COMP-OBJECT-DROP-TABLE",
            "COMP-COLUMN-DROP",
            "INT-INDEX-DROPPED",
            "SECIMPACT-STRUCTURAL-001",
            "SECIMPACT-STRUCTURAL-005",
            "SECIMPACT-VIEW-102",
        ),
        limitations=(
            "declared_objects_only",
            "referencing_objects_not_exhaustively_known",
        ),
        reference="PostgreSQL: DROP",
    ),
    RiskRule(
        "PREFLIGHT-STRUCTURAL-002", "STRUCTURAL", D_.STRUCTURAL,
        "The candidate renames a declared object.",
        "RENAME on a table, column or other declared object",
        S_.MEDIUM, C_.STATIC_EVIDENCE,
        origin_rules=(
            "COMP-OBJECT-RENAME",
            "COMP-COLUMN-RENAME",
            "SECIMPACT-STRUCTURAL-004",
        ),
        limitations=(
            "declared_dependents_only",
            "external_references_not_known",
        ),
        reference="PostgreSQL: ALTER TABLE ... RENAME",
    ),
    RiskRule(
        "PREFLIGHT-STRUCTURAL-003", "STRUCTURAL", D_.STRUCTURAL,
        "The declared structural state could not be established.",
        "unknown or incomplete structural state reported by Core 01/05",
        S_.MEDIUM, C_.UNKNOWN,
        origin_rules=(
            "COMP-STATE-UNKNOWN",
            "INT-STATE-INCOMPLETE",
            "INT-STATE-RECREATED",
        ),
        limitations=(
            "state_not_observed",
            "absence_of_findings_is_not_evidence_of_safety",
        ),
    ),
    RiskRule(
        "PREFLIGHT-STRUCTURAL-004", "STRUCTURAL", D_.STRUCTURAL,
        "An operation could not be semantically recognized.",
        "Core 02 reported an UNRECOGNIZED or PARTIAL operation",
        S_.MEDIUM, C_.UNKNOWN,
        origin_rules=("partial", "unrecognized"),
        limitations=(
            "declared_text_not_interpreted",
            "effect_of_unrecognized_statement_not_modelled",
        ),
    ),
    # -- DATA ------------------------------------------------------------
    RiskRule(
        "PREFLIGHT-DATA-001", "DATA", D_.DATA_LOSS,
        "The candidate removes a relation that the historical state "
        "declares.",
        "DROP TABLE, DROP SCHEMA or TRUNCATE on an object present in the "
        "reconstructed historical state",
        S_.CRITICAL, C_.STATIC_EVIDENCE,
        origin_rules=(
            "COMP-OBJECT-DROP-TABLE",
            "declared_removal",
            "truncate_table",
        ),
        limitations=(
            "row_presence_not_verified",
            "recoverability_not_verified",
            "backup_state_unknown",
        ),
        reference="PostgreSQL: DROP TABLE; TRUNCATE",
    ),
    RiskRule(
        "PREFLIGHT-DATA-002", "DATA", D_.DATA_LOSS,
        "The candidate removes a column declared in the historical state.",
        "DROP COLUMN on a column present in the reconstructed historical "
        "state",
        S_.HIGH, C_.STATIC_EVIDENCE,
        origin_rules=("COMP-COLUMN-DROP", "declared_removal"),
        limitations=(
            "column_values_not_verified",
            "recoverability_not_verified",
        ),
        reference="PostgreSQL: ALTER TABLE ... DROP COLUMN",
    ),
    RiskRule(
        "PREFLIGHT-DATA-003", "DATA", D_.DATA_LOSS,
        "A declared type change may not accommodate existing values.",
        "COMP-TYPE-NARROW, COMP-TYPE-CROSS or COMP-TYPE-MODIFIER",
        S_.HIGH, C_.INFERRED,
        origin_rules=(
            "COMP-TYPE-NARROW",
            "COMP-TYPE-CROSS",
            "COMP-TYPE-MODIFIER",
        ),
        limitations=(
            "existing_values_not_verified",
            "failure_is_explicit_not_silent_for_most_types",
        ),
        reference="PostgreSQL: ALTER TABLE ... TYPE",
    ),
    RiskRule(
        "PREFLIGHT-DATA-004", "DATA", D_.DATA_LOSS,
        "The candidate deletes rows through a DML statement.",
        "DELETE declared in the candidate",
        S_.HIGH, C_.STATIC_EVIDENCE,
        origin_rules=("delete_without_where",),
        limitations=(
            "affected_rows_unknown",
            "predicate_selectivity_unknown",
        ),
        reference="PostgreSQL: DELETE",
    ),
    RiskRule(
        "PREFLIGHT-DATA-005", "DATA", D_.DATA_LOSS,
        "The candidate requires existing rows to satisfy a new "
        "restriction.",
        "SET NOT NULL / ADD CHECK / ADD FOREIGN KEY without NOT VALID",
        S_.HIGH, C_.INFERRED,
        origin_rules=(
            "COMP-NULL-SET",
            "SCAN-SET-NOT-NULL",
            "SCAN-ADD-CHECK",
            "SCAN-ADD-FK",
        ),
        limitations=(
            "existing_rows_not_verified",
            "validation_may_fail_at_execution",
        ),
        reference="PostgreSQL: ALTER TABLE ... SET NOT NULL",
    ),
    # -- COMPATIBILITY ---------------------------------------------------
    RiskRule(
        "PREFLIGHT-COMPATIBILITY-001", "COMPATIBILITY", D_.COMPATIBILITY,
        "A declared change has no documented safe conversion path.",
        "COMP-TYPE-CROSS or COMP-TYPE-UNRESOLVED",
        S_.HIGH, C_.INFERRED,
        origin_rules=("COMP-TYPE-CROSS", "COMP-TYPE-UNRESOLVED"),
        limitations=(
            "conversion_outcome_not_modelled",
            "manual_review_required",
        ),
        reference="PostgreSQL: CREATE CAST",
    ),
    RiskRule(
        "PREFLIGHT-COMPATIBILITY-002", "COMPATIBILITY", D_.COMPATIBILITY,
        "A declared external contract changed.",
        "COMP-EXTERNAL-CONTRACT",
        S_.HIGH, C_.INFERRED,
        origin_rules=("COMP-EXTERNAL-CONTRACT",),
        limitations=(
            "external_consumers_not_enumerated",
            "client_behaviour_not_verified",
        ),
    ),
    RiskRule(
        "PREFLIGHT-COMPATIBILITY-003", "COMPATIBILITY", D_.COMPATIBILITY,
        "Declared dependent objects reference the candidate target.",
        "COMP-DEPENDENCY-DIRECT or COMP-DEPENDENCY-TABLE-LEVEL",
        S_.MEDIUM, C_.STATIC_EVIDENCE,
        origin_rules=(
            "COMP-DEPENDENCY-DIRECT",
            "COMP-DEPENDENCY-TABLE-LEVEL",
            "INT-DEPENDENCY-DECLARED",
        ),
        limitations=(
            "declared_dependency_not_proven_breakage",
            "column_level_precision_not_always_available",
        ),
    ),
    RiskRule(
        "PREFLIGHT-COMPATIBILITY-004", "COMPATIBILITY", D_.COMPATIBILITY,
        "A version-dependent change was evaluated without a declared "
        "PostgreSQL version.",
        "COMP-VERSION-UNKNOWN",
        S_.LOW, C_.UNKNOWN,
        origin_rules=("COMP-VERSION-UNKNOWN",),
        limitations=("postgres_version_not_supplied",),
        reference="PostgreSQL: Release Notes",
    ),
    # -- DEPENDENCY ------------------------------------------------------
    RiskRule(
        "PREFLIGHT-DEPENDENCY-001", "DEPENDENCY", D_.DEPENDENCY,
        "The candidate target has declared dependents.",
        "Core 03 reported direct or transitive dependents",
        S_.MEDIUM, C_.STATIC_EVIDENCE,
        origin_rules=(
            "COMP-DEPENDENCY-DIRECT",
            "COMP-DEPENDENCY-TABLE-LEVEL",
            "SECIMPACT-STRUCTURAL-006",
        ),
        limitations=(
            "dependency_declared_not_verified",
            "runtime_consumers_not_enumerated",
        ),
    ),
    RiskRule(
        "PREFLIGHT-DEPENDENCY-002", "DEPENDENCY", D_.DEPENDENCY,
        "The impact of the candidate on other objects is unknown.",
        "Core 03 reported UNKNOWN_IMPACT or an unresolved target",
        S_.MEDIUM, C_.UNKNOWN,
        origin_rules=(),
        limitations=(
            "graph_completeness_not_established",
            "unknown_is_not_a_lower_bound",
        ),
    ),
    RiskRule(
        "PREFLIGHT-DEPENDENCY-003", "DEPENDENCY", D_.DEPENDENCY,
        "A transitive dependency chain reaches the candidate target.",
        "Core 03 reported a transitive path longer than one hop",
        S_.LOW, C_.INFERRED,
        origin_rules=("COMP-DEPENDENCY-DIRECT",),
        limitations=(
            "path_depth_is_declared_only",
            "each_hop_not_individually_verified",
        ),
    ),
    # -- INTEGRITY -------------------------------------------------------
    RiskRule(
        "PREFLIGHT-INTEGRITY-001", "INTEGRITY", D_.INTEGRITY,
        "A declared foreign-key target could not be resolved.",
        "INT-FK-TARGET-UNKNOWN or INT-FK-TARGET-AMBIGUOUS",
        S_.MEDIUM, C_.UNKNOWN,
        origin_rules=(
            "INT-FK-TARGET-UNKNOWN",
            "INT-FK-TARGET-AMBIGUOUS",
        ),
        limitations=(
            "referenced_relation_not_in_declared_scope",
            "resolution_is_declared_text_only",
        ),
        reference="PostgreSQL: Constraints (Foreign Keys)",
    ),
    RiskRule(
        "PREFLIGHT-INTEGRITY-002", "INTEGRITY", D_.INTEGRITY,
        "A declared foreign key is structurally inconsistent.",
        "INT-FK-COLUMN-COUNT-MISMATCH or INT-FK-TYPE-UNKNOWN",
        S_.HIGH, C_.STATIC_EVIDENCE,
        origin_rules=(
            "INT-FK-COLUMN-COUNT-MISMATCH",
            "INT-FK-TYPE-UNKNOWN",
        ),
        limitations=("type_resolution_not_complete",),
        reference="PostgreSQL: Constraints (Foreign Keys)",
    ),
    RiskRule(
        "PREFLIGHT-INTEGRITY-003", "INTEGRITY", D_.INTEGRITY,
        "A declared constraint is not validated against existing rows.",
        "INT-FK-NOT-VALID, INT-CHECK-NOT-VALID or VALIDATE deferred",
        S_.MEDIUM, C_.STATIC_EVIDENCE,
        origin_rules=(
            "INT-FK-NOT-VALID",
            "INT-CHECK-NOT-VALID",
            "INT-VALIDATION-DECLARED",
        ),
        limitations=(
            "existing_rows_not_verified",
            "constraint_may_be_violated_at_runtime",
        ),
        reference="PostgreSQL: ALTER TABLE ... NOT VALID",
    ),
    RiskRule(
        "PREFLIGHT-INTEGRITY-004", "INTEGRITY", D_.INTEGRITY,
        "The candidate removes a declared uniqueness constraint.",
        "DROP CONSTRAINT of a declared PRIMARY KEY or UNIQUE",
        S_.MEDIUM, C_.STATIC_EVIDENCE,
        origin_rules=(
            "INT-PK-MISSING",
            "SECIMPACT-INTEGRITY-002",
        ),
        limitations=(
            "uniqueness_enforcement_not_observed",
            "duplicate_rows_may_exist_after_execution",
        ),
        reference="PostgreSQL: Constraints (Unique)",
    ),
    # -- SECURITY --------------------------------------------------------
    RiskRule(
        "PREFLIGHT-SECURITY-001", "SECURITY", D_.SECURITY,
        "The candidate declares a change that may weaken the security "
        "posture.",
        "Core 07 direction POTENTIAL_WEAKENING",
        S_.HIGH, C_.INFERRED,
        origin_rules=(
            "SECIMPACT-RLS-102",
            "SECIMPACT-RLS-104",
            "SECIMPACT-POLICY-103",
            "SECIMPACT-POLICY-104",
            "SECIMPACT-AUTH-101",
            "SECIMPACT-FUNCTION-102",
        ),
        limitations=(
            "declared_text_only",
            "effective_permissions_not_verified",
            "tenant_isolation_not_verified",
        ),
    ),
    RiskRule(
        "PREFLIGHT-SECURITY-002", "SECURITY", D_.SECURITY,
        "The candidate changes a declared security contract.",
        "Core 07 direction SECURITY_CONTRACT_CHANGED",
        S_.MEDIUM, C_.STATIC_EVIDENCE,
        origin_rules=(
            "SECIMPACT-AUTH-102",
            "SECIMPACT-POLICY-101",
            "SECIMPACT-POLICY-102",
            "SECIMPACT-FUNCTION-101",
            "SECIMPACT-VIEW-101",
        ),
        limitations=(
            "declared_text_only",
            "effective_permissions_not_verified",
        ),
    ),
    RiskRule(
        "PREFLIGHT-SECURITY-003", "SECURITY", D_.SECURITY,
        "A declared security change requires human review.",
        "Core 07 direction REVIEW_REQUIRED",
        S_.MEDIUM, C_.INFERRED,
        origin_rules=(
            "SECIMPACT-AUTH-104",
            "SECIMPACT-AUTH-105",
            "SECIMPACT-FUNCTION-104",
            "SECIMPACT-SUPABASE-101",
            "SECIMPACT-SUPABASE-102",
        ),
        limitations=(
            "declared_text_only",
            "supabase_enforcement_not_verified",
        ),
    ),
    RiskRule(
        "PREFLIGHT-SECURITY-004", "SECURITY", D_.SECURITY,
        "The security posture could not be compared between snapshots.",
        "Core 07 INCONCLUSIVE_COMPARISON or an incomplete Motor 03 "
        "snapshot",
        S_.MEDIUM, C_.UNKNOWN,
        origin_rules=(
            "SECIMPACT-COVERAGE-001",
            "SECIMPACT-COVERAGE-003",
        ),
        limitations=(
            "snapshot_incomplete",
            "absence_of_findings_is_not_evidence_of_security",
        ),
    ),
    # -- LOCK ------------------------------------------------------------
    RiskRule(
        "PREFLIGHT-LOCK-001", "LOCK", D_.AVAILABILITY,
        "The operation requires a lock that blocks concurrent access.",
        "Core 06 reported a blocking table or column lock requirement",
        S_.HIGH, C_.INFERRED,
        origin_rules=(
            "LOCK-TABLE-ACCESS-EXCLUSIVE",
            "LOCK-TABLE-SHARE-UPDATE-EXCLUSIVE",
            "LOCK-TABLE-SHARE",
            "LOCK-TABLE-ROW-EXCLUSIVE",
            "LOCK-COLUMN-ACCESS-EXCLUSIVE",
            "LOCK-CONSTRAINT-ACCESS-EXCLUSIVE",
            "LOCK-CONSTRAINT-FK-REFERENCED",
            "LOCK-CONSTRAINT-VALIDATE-SHARE-UPDATE-EXCLUSIVE",
            "LOCK-INDEX-CONCURRENTLY-NO-BLOCK",
            "LOCK-INDEX-DROP-ACCESS-EXCLUSIVE",
            "LOCK-INDEX-REINDEX",
            "LOCK-MAINTENANCE-VACUUM-FULL",
            "LOCK-MAINTENANCE-REFRESH-MATVIEW",
        ),
        limitations=(
            "lock_not_observed",
            "hold_duration_unknown",
            "concurrent_sessions_unknown",
        ),
        reference="PostgreSQL: Explicit Locking",
    ),
    RiskRule(
        "PREFLIGHT-LOCK-002", "LOCK", D_.AVAILABILITY,
        "The required mode conflicts with concurrent reads or writes.",
        "LOCK-CONFLICT-READS or LOCK-CONFLICT-WRITES",
        S_.MEDIUM, C_.INFERRED,
        origin_rules=(
            "LOCK-CONFLICT-READS",
            "LOCK-CONFLICT-WRITES",
        ),
        limitations=(
            "no_statement_about_frequency_or_duration",
            "lock_waits_not_observed",
        ),
        reference="PostgreSQL: Explicit Locking",
    ),
    RiskRule(
        "PREFLIGHT-LOCK-003", "LOCK", D_.AVAILABILITY,
        "The operation may rewrite the target table.",
        "Core 06 rewrite status REQUIRED_WITHIN_MODEL, POSSIBLE or UNKNOWN",
        S_.HIGH, C_.INFERRED,
        origin_rules=(
            "REWRITE-TYPE-CHANGE",
            "REWRITE-ADD-COLUMN",
            "REWRITE-NOT-CHECKED",
            "LOCK-MAINTENANCE-VACUUM-FULL",
        ),
        limitations=(
            "rewrite_depends_on_conversion_and_version",
            "table_size_unknown",
        ),
        reference="PostgreSQL: ALTER TABLE",
    ),
    RiskRule(
        "PREFLIGHT-LOCK-004", "LOCK", D_.AVAILABILITY,
        "The operation scans the target table.",
        "Core 06 scan status REQUIRED_WITHIN_MODEL or POSSIBLE",
        S_.MEDIUM, C_.INFERRED,
        origin_rules=(
            "SCAN-SET-NOT-NULL",
            "SCAN-ADD-CHECK",
            "SCAN-ADD-FK",
            "SCAN-ADD-PRIMARY-UNIQUE",
            "SCAN-VALIDATE-CONSTRAINT",
            "SCAN-CREATE-INDEX",
        ),
        limitations=(
            "scan_cost_unknown",
            "row_counts_unknown",
        ),
        reference="PostgreSQL: ALTER TABLE",
    ),
    # -- TRANSACTION -----------------------------------------------------
    RiskRule(
        "PREFLIGHT-TRANSACTION-001", "TRANSACTION", D_.TRANSACTION,
        "A CONCURRENTLY operation is declared inside a transaction block.",
        "LOCK-TRANSACTION-CONCURRENT",
        S_.HIGH, C_.STATIC_EVIDENCE,
        origin_rules=(
            "LOCK-TRANSACTION-CONCURRENT",
            "SECIMPACT-TRANSACTION-001",
        ),
        limitations=(
            "external_runner_not_modelled",
            "statement_will_fail_if_the_block_is_real",
        ),
        reference="PostgreSQL: CREATE INDEX CONCURRENTLY",
    ),
    RiskRule(
        "PREFLIGHT-TRANSACTION-002", "TRANSACTION", D_.TRANSACTION,
        "Locks are held until the enclosing transaction ends.",
        "Core 06 LOCK-TRANSACTION-RETENTION",
        S_.MEDIUM, C_.INFERRED,
        origin_rules=(
            "LOCK-TRANSACTION-RETENTION",
            "SECIMPACT-TRANSACTION-002",
        ),
        limitations=(
            "transaction_end_not_observed",
            "hold_duration_unknown",
        ),
        reference="PostgreSQL: Explicit Locking",
    ),
    RiskRule(
        "PREFLIGHT-TRANSACTION-003", "TRANSACTION", D_.TRANSACTION,
        "The execution context of a security-related change is unknown.",
        "SECIMPACT-TRANSACTION-003",
        S_.LOW, C_.UNKNOWN,
        origin_rules=("SECIMPACT-TRANSACTION-003",),
        limitations=("transaction_context_unknown",),
    ),
    # -- OPERATIONAL -----------------------------------------------------
    RiskRule(
        "PREFLIGHT-OPERATIONAL-001", "OPERATIONAL", D_.OPERATIONAL,
        "The migration declares a timeout for its own operations.",
        "TIMEOUT-DECLARED",
        S_.INFO, C_.STATIC_EVIDENCE,
        origin_rules=("TIMEOUT-DECLARED",),
        limitations=(
            "declared_value_does_not_guarantee_avoidance_of_downtime",
            "effective_server_value_unknown",
        ),
        reference="PostgreSQL: Client Connection Defaults",
    ),
    RiskRule(
        "PREFLIGHT-OPERATIONAL-002", "OPERATIONAL", D_.OPERATIONAL,
        "Duration, contention and downtime cannot be estimated statically.",
        "EXECUTION-UNKNOWN-ENVIRONMENT",
        S_.INFO, C_.UNKNOWN,
        origin_rules=("EXECUTION-UNKNOWN-ENVIRONMENT",),
        limitations=(
            "row_counts_unknown",
            "infrastructure_unknown",
            "concurrent_transactions_unknown",
        ),
    ),
    RiskRule(
        "PREFLIGHT-OPERATIONAL-003", "OPERATIONAL", D_.OPERATIONAL,
        "The candidate could not be parsed completely.",
        "Core 02 reported a parse failure",
        S_.HIGH, C_.STATIC_EVIDENCE,
        origin_rules=("parse_error",),
        limitations=(
            "unparsed_text_not_analyzed",
            "coverage_is_not_an_upper_bound",
        ),
    ),
    # -- COVERAGE --------------------------------------------------------
    RiskRule(
        "PREFLIGHT-COVERAGE-001", "COVERAGE", D_.COVERAGE,
        "A component did not run for this analysis.",
        "a core report was not produced",
        S_.INFO, C_.UNKNOWN,
        origin_rules=("SECIMPACT-COVERAGE-001",),
        limitations=(
            "not_run_is_not_clean",
            "absence_of_findings_is_not_evidence_of_safety",
        ),
    ),
    RiskRule(
        "PREFLIGHT-COVERAGE-002", "COVERAGE", D_.COVERAGE,
        "A component ran only partially.",
        "a core report declared incomplete coverage or truncation",
        S_.LOW, C_.UNKNOWN,
        origin_rules=(
            "INT-STATE-INCOMPLETE",
            "SECIMPACT-COVERAGE-001",
            "SECIMPACT-COVERAGE-003",
        ),
        limitations=(
            "partial_coverage_limits_conclusions",
            "observed_classification_is_not_an_upper_bound",
        ),
    ),
    RiskRule(
        "PREFLIGHT-COVERAGE-003", "COVERAGE", D_.COVERAGE,
        "The shared analysis budget was exhausted.",
        "the global admission ledger refused work",
        S_.LOW, C_.UNKNOWN,
        origin_rules=("SECIMPACT-COVERAGE-003",),
        limitations=(
            "truncated_analysis_is_not_complete_analysis",
            "results_are_preserved_but_bounded",
        ),
    ),
)

CATALOG = MappingProxyType({rule.rule_id: rule for rule in _RULES})


def get_rule(rule_id):
    return CATALOG.get(rule_id)


def registered_rules():
    return tuple(sorted(CATALOG.values(), key=lambda item: item.rule_id))


def rules_for_family(family):
    return tuple(
        item for item in registered_rules() if item.family == family
    )


__all__ = [
    "CATALOG",
    "RiskRule",
    "get_rule",
    "registered_rules",
    "rules_for_family",
]
