"""Resolution rule catalog (Engine 06, Core 05).

Every rule is conditional data for review. No rule produces executable SQL,
recommends a destructive change as a default, or bypasses authorization. Each
rule lists evidence, prerequisites, risks and needed information.
"""

from dataclasses import dataclass

from .resolution_model import (
    ResolutionPrerequisite,
    ResolutionRisk,
    ResolutionStatus,
)


@dataclass(frozen=True, slots=True)
class ResolutionRule:
    """One condition -> conditional recommendation mapping."""

    rule_id: str
    sqlstate: str
    category: str
    status: ResolutionStatus
    statement: str
    evidence: tuple[str, ...]
    prerequisites: tuple[ResolutionPrerequisite, ...]
    risks: tuple[ResolutionRisk, ...]
    limitations: tuple[str, ...]
    needs: tuple[str, ...]
    destructive: bool = False
    priority: int = 100


RULES = (
    # -- structural ------------------------------------------------------
    ResolutionRule(
        rule_id="RES-STRUCTURAL-VERIFY-IDENTITY",
        sqlstate="42P01",
        category="structural",
        status=ResolutionStatus.VERIFY_DECLARATION,
        statement=(
            "Verify the relation's exact identity: schema, spelling and "
            "quoting. An unqualified name depends on search_path."
        ),
        evidence=("sqlstate", "object_identity"),
        prerequisites=(
            ResolutionPrerequisite("effective_search_path", "unqualified names resolve here"),
        ),
        risks=(
            ResolutionRisk(
                "wrong_schema",
                "Creating in the wrong schema hides the real problem.",
            ),
        ),
        limitations=("does_not_create_objects",),
        needs=("the_set_of_applied_migrations", "search_path"),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-STRUCTURAL-VERIFY-ORDER",
        sqlstate="42P01",
        category="structural",
        status=ResolutionStatus.VERIFY_RUNTIME_STATE,
        statement=(
            "Verify whether the declaration exists and was applied before "
            "the failing statement; a later migration cannot fix an earlier "
            "statement."
        ),
        evidence=("sqlstate", "historical_order"),
        prerequisites=(
            ResolutionPrerequisite("applied_migrations", "to establish what ran when"),
        ),
        risks=(),
        limitations=("does_not_assert_migration_was_applied",),
        needs=("migration_application_history",),
        priority=20,
    ),
    ResolutionRule(
        rule_id="RES-STRUCTURAL-COLUMN-VERIFY",
        sqlstate="42703",
        category="structural",
        status=ResolutionStatus.VERIFY_DECLARATION,
        statement=(
            "Verify the column exists on the referenced table, with its "
            "exact name and case, and that no alias shadow is involved."
        ),
        evidence=("sqlstate", "table_identity", "column_declaration"),
        prerequisites=(ResolutionPrerequisite("resolved_table", "columns belong to a table"),),
        risks=(),
        limitations=("aliases_and_query_scope_not_evaluated",),
        needs=("column_declarations",),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-DEPENDENCY-FUNCTION-VERIFY",
        sqlstate="42883",
        category="dependency",
        status=ResolutionStatus.VERIFY_DEPENDENCY,
        statement=(
            "Verify the function name, schema and argument types against a "
            "declared overload; do not assume the call is coercible."
        ),
        evidence=("sqlstate", "call_signature"),
        prerequisites=(
            ResolutionPrerequisite("call_argument_types", "overloads differ by argument types"),
        ),
        risks=(
            ResolutionRisk(
                "implicit_cast",
                "Silently adding a cast may change behavior.",
            ),
        ),
        limitations=("overload_resolution_not_performed",),
        needs=("declared_function_signatures",),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-DEPENDENCY-SCHEMA-VERIFY",
        sqlstate="3F000",
        category="dependency",
        status=ResolutionStatus.VERIFY_CONFIGURATION,
        statement=(
            "Verify the schema exists and that search_path does not point at "
            "a different schema."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("effective_search_path", "schema resolution"),),
        risks=(),
        limitations=("search_path_may_be_set_at_runtime",),
        needs=("declared_schemas",),
        priority=10,
    ),
    # -- integrity -------------------------------------------------------
    ResolutionRule(
        rule_id="RES-INTEGRITY-NOT-NULL-VERIFY",
        sqlstate="23502",
        category="integrity",
        status=ResolutionStatus.VERIFY_INPUT,
        statement=(
            "Review the constraint's required columns against the shape of "
            "the submitted row; do not drop the constraint."
        ),
        evidence=("sqlstate", "constraint_identity"),
        prerequisites=(ResolutionPrerequisite("constraint_columns", "which columns are required"),),
        risks=(
            ResolutionRisk(
                "dropping_constraint",
                "Removing the constraint hides the data problem and weakens "
                "integrity.",
            ),
        ),
        limitations=("row_content_not_available",),
        needs=("constraint_column_set",),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-INTEGRITY-FOREIGN-KEY-VERIFY",
        sqlstate="23503",
        category="integrity",
        status=ResolutionStatus.VERIFY_INPUT,
        statement=(
            "Review the foreign key's direction and the referencing/refe"
            "renced rows; the violation may be an insert of a missing parent "
            "or a delete blocked by children."
        ),
        evidence=("sqlstate", "foreign_key_constraint"),
        prerequisites=(ResolutionPrerequisite("constraint_target", "parent table identity"),),
        risks=(
            ResolutionRisk(
                "cascade_side_effects",
                "Cascade actions may remove more than intended.",
            ),
        ),
        limitations=("orphan_rows_not_observed",),
        needs=("constraint_target", "operation_direction"),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-INTEGRITY-UNIQUE-VERIFY",
        sqlstate="23505",
        category="integrity",
        status=ResolutionStatus.VERIFY_INPUT,
        statement=(
            "Review the unique constraint's columns and the duplicate value; "
            "prefer an upsert or conflict handling over dropping the index."
        ),
        evidence=("sqlstate", "unique_constraint"),
        prerequisites=(ResolutionPrerequisite("constraint_columns", "which columns are unique"),),
        risks=(
            ResolutionRisk(
                "dropping_index",
                "Removing a unique index permits duplicate data.",
            ),
        ),
        limitations=("duplicate_values_not_observed",),
        needs=("constraint_columns",),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-INTEGRITY-CHECK-VERIFY",
        sqlstate="23514",
        category="integrity",
        status=ResolutionStatus.VERIFY_INPUT,
        statement=(
            "Review the check expression against the submitted values; do "
            "not weaken the constraint to accept invalid data."
        ),
        evidence=("sqlstate", "check_constraint"),
        prerequisites=(ResolutionPrerequisite("check_expression", "what the constraint asserts"),),
        risks=(),
        limitations=("check_expression_not_evaluated",),
        needs=("check_expression",),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-INTEGRITY-EXCLUSION-VERIFY",
        sqlstate="23P01",
        category="integrity",
        status=ResolutionStatus.VERIFY_INPUT,
        statement=(
            "Review the exclusion constraint and the overlapping range; do "
            "not remove the exclusion to accept conflicting rows."
        ),
        evidence=("sqlstate", "exclusion_constraint"),
        prerequisites=(ResolutionPrerequisite("exclusion_expression", "what it excludes"),),
        risks=(),
        limitations=("overlap_not_observed",),
        needs=("exclusion_constraint_expression",),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-DEPENDENCY-OBJECTS-VERIFY",
        sqlstate="2BP01",
        category="dependency",
        status=ResolutionStatus.VERIFY_DEPENDENCY,
        statement=(
            "Enumerate the dependent objects before any drop; do not force "
            "the drop without reviewing dependents."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("dependent_objects", "what still references it"),),
        risks=(
            ResolutionRisk(
                "forced_drop",
                "CASCADE can remove objects you did not intend to drop.",
            ),
        ),
        limitations=("dependent_objects_not_enumerated",),
        needs=("dependent_object_set",),
        destructive=True,
        priority=20,
    ),
    # -- authorization ---------------------------------------------------
    ResolutionRule(
        rule_id="RES-AUTHORIZATION-VERIFY-ROLE",
        sqlstate="42501",
        category="authorization",
        status=ResolutionStatus.VERIFY_RUNTIME_STATE,
        statement=(
            "Verify which role is executing the statement and which "
            "privilege the operation requires. The denial mechanism (missing "
            "grant vs RLS) is not determined statically."
        ),
        evidence=("sqlstate",),
        prerequisites=(
            ResolutionPrerequisite("executing_role", "privileges are per role"),
        ),
        risks=(
            ResolutionRisk(
                "over_grant",
                "Granting broad privileges to silence the error violates "
                "least privilege.",
            ),
        ),
        limitations=(
            "denial_mechanism_not_determined",
            "rls_presence_does_not_prove_rls_caused_denial",
        ),
        needs=(
            "executing_role",
            "declared_grants",
            "rls_policies_on_object",
        ),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-AUTHORIZATION-LEAST-PRIVILEGE",
        sqlstate="42501",
        category="authorization",
        status=ResolutionStatus.CONDITIONAL_RECOMMENDATION,
        statement=(
            "If RLS is enabled and a policy restricts the row, review the "
            "policy's predicate and the caller's identity. Do not disable "
            "RLS, grant ALL, set BYPASSRLS or use SUPERUSER to work around "
            "the error."
        ),
        evidence=("sqlstate", "rls_declaration"),
        prerequisites=(
            ResolutionPrerequisite("rls_policy", "to review the predicate"),
            ResolutionPrerequisite("caller_identity", "to evaluate the policy logically"),
        ),
        risks=(
            ResolutionRisk(
                "disable_rls",
                "Disabling RLS removes a security boundary. Never a fix.",
            ),
            ResolutionRisk(
                "superuser_bypass",
                "Using a superuser role hides the authorization defect.",
            ),
        ),
        limitations=("least_privilege_preserved",),
        needs=("rls_policies_on_object", "caller_identity"),
        priority=20,
    ),
    # -- type ------------------------------------------------------------
    ResolutionRule(
        rule_id="RES-TYPE-VERIFY-DECLARED",
        sqlstate="42804",
        category="type",
        status=ResolutionStatus.VERIFY_DECLARATION,
        statement=(
            "Verify the declared column type against the expression type; do "
            "not add a lossy cast to force it through."
        ),
        evidence=("sqlstate", "declared_type"),
        prerequisites=(ResolutionPrerequisite("declared_column_type", "the target type"),),
        risks=(),
        limitations=("declared_type_may_be_unavailable",),
        needs=("declared_column_types", "expression_types"),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-TYPE-CANNOT-COERCE",
        sqlstate="42846",
        category="type",
        status=ResolutionStatus.VERIFY_DECLARATION,
        statement=(
            "Verify whether a cast exists between the two types; an explicit "
            "cast may still change data, so review before adding it."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("cast_catalog", "which casts exist"),),
        risks=(),
        limitations=("cast_catalog_not_evaluated",),
        needs=("source_and_target_types",),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-TYPE-VERIFY-INPUT",
        sqlstate="22P02",
        category="type",
        status=ResolutionStatus.VERIFY_INPUT,
        statement=(
            "Verify the literal is a valid representation of the target type; "
            "for example a non-numeric string for a numeric column."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("input_literal_shape", "what was submitted"),),
        risks=(),
        limitations=("value_shape_not_available",),
        needs=("input_literal_shape", "target_type"),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-TYPE-TRUNCATION",
        sqlstate="22001",
        category="type",
        status=ResolutionStatus.VERIFY_DECLARATION,
        statement=(
            "Verify the declared length against the value length; widening "
            "the column is a schema change that needs review."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("column_length", "the declared limit"),),
        risks=(),
        limitations=("declared_length_not_verified",),
        needs=("column_length", "value_length"),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-TYPE-NUMERIC-RANGE",
        sqlstate="22003",
        category="type",
        status=ResolutionStatus.VERIFY_DECLARATION,
        statement=(
            "Verify the numeric type's range against the value; widening may "
            "be required and is a schema change."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("numeric_type", "the declared range"),),
        risks=(),
        limitations=("value_not_observed",),
        needs=("numeric_type",),
        priority=10,
    ),
    # -- structural syntax ----------------------------------------------
    ResolutionRule(
        rule_id="RES-STRUCTURAL-SYNTAX-VERIFY",
        sqlstate="42601",
        category="structural",
        status=ResolutionStatus.VERIFY_DECLARATION,
        statement=(
            "Review the statement against the target server version; a "
            "locally valid parse is not a guarantee the server accepts it."
        ),
        evidence=("sqlstate", "statement_text"),
        prerequisites=(ResolutionPrerequisite("server_version", "syntax differs by version"),),
        risks=(),
        limitations=("local_parse_not_board_guarantee",),
        needs=("statement_text", "server_version"),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-STRUCTURAL-DUPLICATE-VERIFY",
        sqlstate="42P07",
        category="structural",
        status=ResolutionStatus.VERIFY_DECLARATION,
        statement=(
            "Review prior declarations and use IF NOT EXISTS only after "
            "confirming the existing object is the intended one."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("prior_declarations", "what already exists"),),
        risks=(
            ResolutionRisk(
                "hidden_conflict",
                "IF NOT EXISTS can mask a genuine schema conflict.",
            ),
        ),
        limitations=("prior_declaration_not_verified",),
        needs=("prior_declarations",),
        priority=10,
    ),
    # -- transaction and lock -------------------------------------------
    ResolutionRule(
        rule_id="RES-TRANSACTION-SERIALIZATION",
        sqlstate="40001",
        category="transaction",
        status=ResolutionStatus.VERIFY_CONFIGURATION,
        statement=(
            "Review the isolation level and retry policy; a retry may "
            "succeed, but success is not guaranteed by the code alone."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("isolation_level", "affects conflict rate"),),
        risks=(),
        limitations=(
            "retry_will_succeed_not_asserted",
            "concurrent_transactions_not_observed",
        ),
        needs=("isolation_level", "concurrency_profile"),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-TRANSACTION-DEADLOCK",
        sqlstate="40P01",
        category="transaction",
        status=ResolutionStatus.VERIFY_RUNTIME_STATE,
        statement=(
            "Review the lock acquisition order; serializing the order of "
            "conflicting transactions reduces deadlocks. Do not terminate "
            "sessions indiscriminately."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("lock_order", "which locks are taken first"),),
        risks=(
            ResolutionRisk(
                "kill_sessions",
                "Terminating sessions can lose work and is not a fix.",
            ),
        ),
        limitations=("participating_sessions_not_observed",),
        needs=("lock_acquisition_order",),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-TRANSACTION-FAILED-VERIFY",
        sqlstate="25P02",
        category="transaction",
        status=ResolutionStatus.VERIFY_RUNTIME_STATE,
        statement=(
            "A failed transaction only accepts ROLLBACK; find the earlier "
            "statement that failed rather than retrying in place."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("prior_error", "the first failure in the block"),),
        risks=(),
        limitations=("prior_error_not_observed",),
        needs=("earlier_error_in_transaction",),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-LOCK-VERIFY",
        sqlstate="55P03",
        category="lock",
        status=ResolutionStatus.VERIFY_RUNTIME_STATE,
        statement=(
            "Identify the session holding the conflicting lock; removing "
            "NOWAIT may be appropriate for a retryable path."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("lock_holders", "who holds the lock"),),
        risks=(),
        limitations=("holding_sessions_not_observed",),
        needs=("lock_holders",),
        priority=10,
    ),
    ResolutionRule(
        rule_id="RES-RESOURCE-CANCEL-VERIFY",
        sqlstate="57014",
        category="resource",
        status=ResolutionStatus.VERIFY_CONFIGURATION,
        statement=(
            "Determine the cancellation source (statement_timeout, user "
            "cancel or admin); the SQLSTATE alone does not establish a "
            "timeout."
        ),
        evidence=("sqlstate",),
        prerequisites=(ResolutionPrerequisite("cancellation_source", "who canceled the query"),),
        risks=(),
        limitations=("timeout_not_established_from_code",),
        needs=("cancellation_source",),
        priority=10,
    ),
)


def rules_for(sqlstate):
    return tuple(rule for rule in RULES if rule.sqlstate == sqlstate)


__all__ = [
    "RULES",
    "ResolutionRule",
    "rules_for",
]
