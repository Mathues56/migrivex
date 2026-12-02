"""Root-cause rule catalog (Engine 06, Core 03).

Each rule is conservative data: it activates only for its SQLSTATE, states a
hypothesis as a *possibility*, lists what evidence would support or contradict
it, and records what additional information would be needed. No rule claims a
confirmed cause, and no rule recommends disabling a security control.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RootCauseRule:
    """One condition -> bounded hypothesis mapping."""

    rule_id: str
    sqlstate: str
    signal: str
    hypothesis: str
    category: str
    limitations: tuple[str, ...]
    needs: tuple[str, ...]
    #: Latitude (languages) that do not matter: activation is by code, not by
    #: message words, so localization never disables a rule.
    keyword_hints: tuple[str, ...] = ()


#: Rules keyed by SQLSTATE. Several hypotheses per code are allowed when the
#: code alone cannot distinguish them.
RULES = (
    RootCauseRule(
        rule_id="ERR-STRUCTURAL-TABLE-NOT-DECLARED",
        sqlstate="42P01",
        signal="undefined_table",
        hypothesis=(
            "The relation may not be declared in the admitted migration "
            "history, or it is declared under a different schema."
        ),
        category="structural",
        limitations=(
            "absence_from_history_not_proof_of_absence_in_database",
            "does_not_verify_migrations_were_applied",
        ),
        needs=(
            "the_set_of_applied_migrations",
            "the_search_path_of_the_session",
        ),
    ),
    RootCauseRule(
        rule_id="ERR-STRUCTURAL-TABLE-ORDER",
        sqlstate="42P01",
        signal="undefined_table",
        hypothesis=(
            "The relation may be declared later in the history than the "
            "statement that references it, i.e. a historical-order "
            "incompatibility."
        ),
        category="structural",
        limitations=(
            "requires_declaration_order_evidence",
        ),
        needs=(
            "the_statement_position_in_the_history",
            "declaration_offsets",
        ),
    ),
    RootCauseRule(
        rule_id="ERR-STRUCTURAL-TABLE-DROPPED",
        sqlstate="42P01",
        signal="undefined_table",
        hypothesis=(
            "The relation may have been declared and later dropped, so it no "
            "longer exists at the point of failure."
        ),
        category="structural",
        limitations=(
            "drop_must_be_present_in_admitted_history",
        ),
        needs=("drop_declarations",),
    ),
    RootCauseRule(
        rule_id="ERR-STRUCTURAL-COLUMN-NOT-DECLARED",
        sqlstate="42703",
        signal="undefined_column",
        hypothesis=(
            "The column may not be declared on the referenced table in the "
            "admitted history, or it may have been renamed or removed."
        ),
        category="structural",
        limitations=(
            "absence_from_history_not_proof_of_absence_in_database",
            "aliases_and_query_scope_not_evaluated",
        ),
        needs=(
            "the_resolved_table_identity",
            "column_declarations_for_that_table",
        ),
    ),
    RootCauseRule(
        rule_id="ERR-STRUCTURAL-COLUMN-GENERATION",
        sqlstate="42703",
        signal="undefined_column",
        hypothesis=(
            "The column may exist in a different generation of the table "
            "(the table was rebuilt and the column moved)."
        ),
        category="structural",
        limitations=(
            "requires_generation_evidence",
        ),
        needs=("table_generations", "column_declaration_generations"),
    ),
    RootCauseRule(
        rule_id="ERR-DEPENDENCY-FUNCTION-NOT-DECLARED",
        sqlstate="42883",
        signal="undefined_function",
        hypothesis=(
            "The function may not be declared in the admitted history, or its "
            "argument types may not match any declared overload."
        ),
        category="dependency",
        limitations=(
            "overload_resolution_not_performed",
            "absence_from_history_not_proof_of_absence_in_database",
        ),
        needs=(
            "the_call_argument_types",
            "declared_function_signatures",
        ),
    ),
    RootCauseRule(
        rule_id="ERR-DEPENDENCY-SCHEMA-MISMATCH",
        sqlstate="3F000",
        signal="invalid_schema_name",
        hypothesis=(
            "The schema may not be declared in the admitted history, or the "
            "unqualified reference resolves against a different search_path."
        ),
        category="dependency",
        limitations=(
            "search_path_may_be_set_at_runtime",
        ),
        needs=("the_effective_search_path", "declared_schemas"),
    ),
    RootCauseRule(
        rule_id="ERR-INTEGRITY-NOT-NULL",
        sqlstate="23502",
        signal="not_null_violation",
        hypothesis=(
            "A required column may be receiving a NULL value from the "
            "inserted or updated row."
        ),
        category="integrity",
        limitations=(
            "row_content_not_available",
            "constraint_definition_not_validated",
        ),
        needs=("the_constraint_column_set", "the_submitted_values_shape"),
    ),
    RootCauseRule(
        rule_id="ERR-INTEGRITY-FOREIGN-KEY",
        sqlstate="23503",
        signal="foreign_key_violation",
        hypothesis=(
            "A foreign key may be violated: either the referencing row lacks "
            "a matching parent, or a delete/update is blocked by referencing "
            "rows."
        ),
        category="integrity",
        limitations=(
            "orphan_rows_not_observed",
            "direction_of_violation_not_determined",
        ),
        needs=("the_constraint_target", "referencing_row_shape"),
    ),
    RootCauseRule(
        rule_id="ERR-INTEGRITY-UNIQUE",
        sqlstate="23505",
        signal="unique_violation",
        hypothesis=(
            "A unique constraint or index may be violated by a duplicate "
            "value."
        ),
        category="integrity",
        limitations=(
            "duplicate_values_not_observed",
        ),
        needs=("the_unique_constraint_columns",),
    ),
    RootCauseRule(
        rule_id="ERR-INTEGRITY-CHECK",
        sqlstate="23514",
        signal="check_violation",
        hypothesis=(
            "A check constraint may be violated by a submitted value."
        ),
        category="integrity",
        limitations=(
            "check_expression_not_evaluated",
        ),
        needs=("the_check_constraint_expression",),
    ),
    RootCauseRule(
        rule_id="ERR-INTEGRITY-EXCLUSION",
        sqlstate="23P01",
        signal="exclusion_violation",
        hypothesis=(
            "An exclusion constraint may be violated by an overlapping range "
            "or conflicting value."
        ),
        category="integrity",
        limitations=(
            "overlap_not_observed",
        ),
        needs=("the_exclusion_constraint_expression",),
    ),
    RootCauseRule(
        rule_id="ERR-DEPENDENCY-OBJECTS-EXIST",
        sqlstate="2BP01",
        signal="dependent_objects_still_exist",
        hypothesis=(
            "The object may not be droppable because dependent objects still "
            "reference it."
        ),
        category="dependency",
        limitations=(
            "dependent_objects_not_enumerated",
        ),
        needs=("the_dependent_object_set",),
    ),
    RootCauseRule(
        rule_id="ERR-AUTHORIZATION-DENIED",
        sqlstate="42501",
        signal="insufficient_privilege",
        hypothesis=(
            "The role may lack a required privilege, or a row-level security "
            "policy may be denying the operation. The exact mechanism is not "
            "determined by this static analysis."
        ),
        category="authorization",
        limitations=(
            "denial_mechanism_not_determined",
            "rls_presence_does_not_prove_rls_caused_denial",
            "live_grants_not_verified",
        ),
        needs=(
            "the_executing_role",
            "declared_grants_for_that_role",
            "rls_policies_on_the_object",
        ),
    ),
    RootCauseRule(
        rule_id="ERR-AUTHORIZATION-RLS",
        sqlstate="42501",
        signal="insufficient_privilege",
        hypothesis=(
            "If row-level security is enabled on the object, a policy may be "
            "the restricting factor rather than a table-level grant."
        ),
        category="authorization",
        limitations=(
            "requires_rls_declaration_evidence",
        ),
        needs=("rls_enabled_declaration", "policies_on_the_object"),
    ),
    RootCauseRule(
        rule_id="ERR-TYPE-DATATYPE-MISMATCH",
        sqlstate="42804",
        signal="datatype_mismatch",
        hypothesis=(
            "The statement may use a value whose type does not match the "
            "declared column type."
        ),
        category="type",
        limitations=(
            "declared_type_may_be_unavailable_without_preflight_state",
        ),
        needs=("the_declared_column_types", "the_expression_types"),
    ),
    RootCauseRule(
        rule_id="ERR-TYPE-CANNOT-COERCE",
        sqlstate="42846",
        signal="cannot_coerce",
        hypothesis=(
            "A cast between the two types may not exist, so the value cannot "
            "be coerced implicitly or explicitly."
        ),
        category="type",
        limitations=("cast_catalog_not_evaluated",),
        needs=("source_and_target_types",),
    ),
    RootCauseRule(
        rule_id="ERR-TYPE-INVALID-INPUT",
        sqlstate="22P02",
        signal="invalid_text_representation",
        hypothesis=(
            "A literal may not be a valid textual representation of the "
            "target type (for example a non-numeric string for numeric)."
        ),
        category="type",
        limitations=("value_shape_not_available",),
        needs=("the_input_literal_shape", "the_target_type"),
    ),
    RootCauseRule(
        rule_id="ERR-TYPE-VALUE-TRUNCATION",
        sqlstate="22001",
        signal="string_data_right_truncation",
        hypothesis=(
            "A string value may exceed the declared column length and would "
            "be truncated."
        ),
        category="type",
        limitations=("declared_length_not_verified",),
        needs=("the_column_length", "the_value_length"),
    ),
    RootCauseRule(
        rule_id="ERR-TYPE-NUMERIC-RANGE",
        sqlstate="22003",
        signal="numeric_value_out_of_range",
        hypothesis=(
            "A numeric value may be outside the range the target type can "
            "represent."
        ),
        category="type",
        limitations=("value_not_observed",),
        needs=("the_numeric_type",),
    ),
    RootCauseRule(
        rule_id="ERR-STRUCTURAL-SYNTAX",
        sqlstate="42601",
        signal="syntax_error",
        hypothesis=(
            "The statement may not be valid PostgreSQL syntax, or it may use "
            "a feature unavailable in the target server version."
        ),
        category="structural",
        limitations=(
            "local_syntax_analysis_not_guarantee_of_server_acceptance",
        ),
        needs=("the_statement_text", "the_server_version"),
    ),
    RootCauseRule(
        rule_id="ERR-STRUCTURAL-DUPLICATE-TABLE",
        sqlstate="42P07",
        signal="duplicate_table",
        hypothesis=(
            "A table of this name may already be declared, so the CREATE "
            "would collide."
        ),
        category="structural",
        limitations=("prior_declaration_not_verified",),
        needs=("prior_declarations_of_the_name",),
    ),
    RootCauseRule(
        rule_id="ERR-STRUCTURAL-DUPLICATE-COLUMN",
        sqlstate="42701",
        signal="duplicate_column",
        hypothesis=(
            "A column of this name may already be declared on the table."
        ),
        category="structural",
        limitations=("prior_column_declaration_not_verified",),
        needs=("column_declarations_for_the_table",),
    ),
    RootCauseRule(
        rule_id="ERR-STRUCTURAL-DUPLICATE-OBJECT",
        sqlstate="42710",
        signal="duplicate_object",
        hypothesis=(
            "An object of this identity may already exist."
        ),
        category="structural",
        limitations=("prior_declaration_not_verified",),
        needs=("prior_declarations_of_the_identity",),
    ),
    RootCauseRule(
        rule_id="ERR-TRANSACTION-SERIALIZATION",
        sqlstate="40001",
        signal="serialization_failure",
        hypothesis=(
            "A concurrent transaction may have caused a serialization "
            "conflict under the current isolation level."
        ),
        category="transaction",
        limitations=(
            "concurrent_transactions_not_observed",
            "retry_will_succeed_not_asserted",
        ),
        needs=("the_isolation_level", "concurrent_activity"),
    ),
    RootCauseRule(
        rule_id="ERR-TRANSACTION-DEADLOCK",
        sqlstate="40P01",
        signal="deadlock_detected",
        hypothesis=(
            "Two or more transactions may have acquired locks in an order "
            "that forms a cycle."
        ),
        category="transaction",
        limitations=(
            "participating_sessions_not_observed",
            "lock_duration_not_observed",
        ),
        needs=("lock_acquisition_order", "participating_sessions"),
    ),
    RootCauseRule(
        rule_id="ERR-TRANSACTION-FAILED",
        sqlstate="25P02",
        signal="in_failed_sql_transaction",
        hypothesis=(
            "The transaction may be in a failed state because an earlier "
            "statement in it errored; only ROLLBACK is permitted."
        ),
        category="transaction",
        limitations=("prior_error_not_observed",),
        needs=("the_earlier_error_in_the_transaction",),
    ),
    RootCauseRule(
        rule_id="ERR-LOCK-NOT-AVAILABLE",
        sqlstate="55P03",
        signal="lock_not_available",
        hypothesis=(
            "A required lock may be held by another session, or NOWAIT was "
            "specified."
        ),
        category="lock",
        limitations=(
            "holding_sessions_not_observed",
            "lock_waiter_identity_unknown",
        ),
        needs=("lock_holders",),
    ),
    RootCauseRule(
        rule_id="ERR-RESOURCE-QUERY-CANCELED",
        sqlstate="57014",
        signal="query_canceled",
        hypothesis=(
            "The statement may have been canceled, but the cause "
            "(statement_timeout, user cancel or admin) is not determined by "
            "the code alone."
        ),
        category="resource",
        limitations=(
            "timeout_not_established_from_code",
        ),
        needs=("the_cancellation_source",),
    ),
    RootCauseRule(
        rule_id="ERR-TRANSACTION-ACTIVE",
        sqlstate="25001",
        signal="active_sql_transaction",
        hypothesis=(
            "The object may not be alterable because a transaction is "
            "currently active on this session."
        ),
        category="transaction",
        limitations=("transaction_state_not_observed",),
        needs=("the_session_transaction_state",),
    ),
)


def rules_for(sqlstate):
    """Return the rules whose activation code is ``sqlstate``, in order."""

    return tuple(rule for rule in RULES if rule.sqlstate == sqlstate)


__all__ = [
    "RULES",
    "RootCauseRule",
    "rules_for",
]
