"""Deterministic catalog of Security Impact correlation rules.

Stable ``SECIMPACT-<FAMILY>-NNN`` identifiers. Numbers ``001``-``099`` are
diagnostic *comparison* categories; numbers from ``101`` up are *correlation*
rules for a specific declared change. Every rule names the Motor 03 rule
family it relates to and never restates a Motor 03 rule under a new name.
Rules carry no consolidated severity; Motor 03 severity stays metadata.
"""

from dataclasses import dataclass
from types import MappingProxyType

#: Shared limitations recorded by every correlated finding.
LIMITATIONS = (
    "declared_text_only",
    "statement_execution_not_verified",
    "effective_permissions_not_verified",
    "tenant_isolation_not_verified",
    "policy_effectiveness_not_verified",
    "live_database_not_verified",
)


@dataclass(frozen=True, slots=True)
class SecurityImpactRule:
    rule_id: str
    family: str
    description: str
    condition: str
    dimension: str
    limitations: tuple[str, ...] = LIMITATIONS
    reference: str | None = None
    motor03_source: str | None = None

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise ValueError("Rule id required")

        if not self.rule_id.startswith("SECIMPACT-"):
            raise ValueError("Rule id must be namespaced")

        if not isinstance(self.limitations, tuple):
            raise ValueError("Limitations must be immutable")


#: Diagnostic comparison categories, in stable order.
COMPARISON_CATEGORIES = (
    (
        "NEW_POTENTIAL_RISK",
        "A Motor 03 symptom appears only in the proposed snapshot.",
        "historical diagnostic absent, proposed diagnostic present",
    ),
    (
        "EXISTING_POTENTIAL_RISK",
        "A Motor 03 symptom is present in both snapshots.",
        "same diagnostic in historical and proposed snapshots",
    ),
    (
        "CHANGED_FINDING",
        "A Motor 03 symptom changed between both snapshots.",
        "same Motor 03 rule and object, different declaration",
    ),
    (
        "NO_LONGER_OBSERVED",
        (
            "A Motor 03 symptom is no longer observed in the proposed "
            "snapshot."
        ),
        "historical diagnostic absent from a complete proposed snapshot",
    ),
    (
        "INCONCLUSIVE_COMPARISON",
        "The diagnostic comparison cannot be concluded.",
        "a snapshot is incomplete for the compared source",
    ),
)

#: Comparison families and the Motor 03 rules they relate to.
COMPARISON_FAMILIES = {
    "RLS": ("SEC-RLS-*",),
    "POLICY": ("SEC-CHANGE-004..009",),
    "AUTH": ("SEC-CHANGE-010..016",),
    "FUNCTION": ("SEC-FUNC-*, SEC-CHANGE-017/018/021",),
    "VIEW": ("SEC-VIEW-*, SEC-CHANGE-019/020",),
    "SUPABASE": ("SEC-API/ROLE/STORAGE/RT/MANAGED/TENANT-*",),
}

_COMPARISON_DIMENSIONS = {
    "RLS": "rls",
    "POLICY": "policy",
    "AUTH": "authorization",
    "FUNCTION": "function_security",
    "VIEW": "view_security",
    "SUPABASE": "supabase",
}


def _comparison_rules():
    rules = []

    for family, sources in COMPARISON_FAMILIES.items():
        for number, (_, description, condition) in enumerate(
            COMPARISON_CATEGORIES, 1
        ):
            rules.append(
                SecurityImpactRule(
                    rule_id=f"SECIMPACT-{family}-{number:03d}",
                    family=family,
                    description=description,
                    condition=condition,
                    dimension=_COMPARISON_DIMENSIONS[family],
                    reference=", ".join(sources),
                    motor03_source=", ".join(sources),
                )
            )

    return tuple(rules)


def _rule(rule_id, family, description, condition, dimension, **kwargs):
    return SecurityImpactRule(
        rule_id=rule_id,
        family=family,
        description=description,
        condition=condition,
        dimension=dimension,
        **kwargs,
    )


_CORRELATION_RULES = (
    # -- RLS ------------------------------------------------------------
    _rule(
        "SECIMPACT-RLS-101", "RLS",
        "The candidate declares row level security enabled.",
        "ENABLE ROW LEVEL SECURITY on a declared relation",
        "rls",
        reference="PostgreSQL: ALTER TABLE ... ENABLE ROW LEVEL SECURITY",
        motor03_source="SEC-RLS-*",
    ),
    _rule(
        "SECIMPACT-RLS-102", "RLS",
        "The candidate declares row level security disabled.",
        "DISABLE ROW LEVEL SECURITY on a declared relation",
        "rls",
        reference="PostgreSQL: ALTER TABLE ... DISABLE ROW LEVEL SECURITY",
        motor03_source="SEC-CHANGE-001",
    ),
    _rule(
        "SECIMPACT-RLS-103", "RLS",
        "The candidate declares forced row level security.",
        "FORCE ROW LEVEL SECURITY on a declared relation",
        "rls",
        reference="PostgreSQL: ALTER TABLE ... FORCE ROW LEVEL SECURITY",
        motor03_source="SEC-RLS-*",
    ),
    _rule(
        "SECIMPACT-RLS-104", "RLS",
        "The candidate removes forced row level security.",
        "NO FORCE ROW LEVEL SECURITY on a declared relation",
        "rls",
        reference="PostgreSQL: ALTER TABLE ... NO FORCE ROW LEVEL SECURITY",
        motor03_source="SEC-CHANGE-003",
    ),
    # -- Policy ---------------------------------------------------------
    _rule(
        "SECIMPACT-POLICY-101", "POLICY",
        "The candidate declares a new policy.",
        "CREATE POLICY on a declared relation",
        "policy",
        reference="PostgreSQL: CREATE POLICY",
        motor03_source="SEC-CHANGE-004..009",
    ),
    _rule(
        "SECIMPACT-POLICY-102", "POLICY",
        "The candidate alters an existing policy.",
        "ALTER POLICY on a declared policy",
        "policy",
        reference="PostgreSQL: ALTER POLICY",
        motor03_source="SEC-CHANGE-008",
    ),
    _rule(
        "SECIMPACT-POLICY-103", "POLICY",
        "The candidate drops a restrictive policy.",
        "DROP POLICY where the policy mode is restrictive",
        "policy",
        reference="PostgreSQL: DROP POLICY",
        motor03_source="SEC-CHANGE-004",
    ),
    _rule(
        "SECIMPACT-POLICY-104", "POLICY",
        "The candidate drops a permissive policy.",
        "DROP POLICY where the policy mode is permissive",
        "policy",
        reference="PostgreSQL: DROP POLICY",
        motor03_source="SEC-CHANGE-005",
    ),
    # -- Authorization ---------------------------------------------------
    _rule(
        "SECIMPACT-AUTH-101", "AUTH",
        "The candidate grants a privilege to PUBLIC.",
        "GRANT ... TO PUBLIC",
        "authorization",
        reference="PostgreSQL: GRANT",
        motor03_source="SEC-CHANGE-015",
    ),
    _rule(
        "SECIMPACT-AUTH-102", "AUTH",
        "The candidate grants a privilege to a named role.",
        "GRANT ... TO <role>",
        "authorization",
        reference="PostgreSQL: GRANT",
        motor03_source="SEC-CHANGE-016",
    ),
    _rule(
        "SECIMPACT-AUTH-103", "AUTH",
        "The candidate revokes a privilege.",
        "REVOKE ... FROM <principal>",
        "authorization",
        reference="PostgreSQL: REVOKE",
        motor03_source="SEC-CHANGE-014",
    ),
    _rule(
        "SECIMPACT-AUTH-104", "AUTH",
        "The candidate declares a role membership change.",
        "GRANT/REVOKE role membership",
        "authorization",
        reference="PostgreSQL: GRANT role membership",
        motor03_source="SEC-CHANGE-013",
    ),
    _rule(
        "SECIMPACT-AUTH-105", "AUTH",
        "The candidate elevates a declared role attribute.",
        "ALTER ROLE enabling BYPASSRLS, SUPERUSER or LOGIN",
        "authorization",
        reference="PostgreSQL: CREATE/ALTER ROLE",
        motor03_source="SEC-CHANGE-010..012",
    ),
    # -- Function ---------------------------------------------------------
    _rule(
        "SECIMPACT-FUNCTION-101", "FUNCTION",
        "The candidate declares a SECURITY DEFINER function.",
        "CREATE FUNCTION ... SECURITY DEFINER",
        "function_security",
        reference="PostgreSQL: CREATE FUNCTION (SECURITY DEFINER)",
        motor03_source="SEC-FUNC-001, SEC-CHANGE-017",
    ),
    _rule(
        "SECIMPACT-FUNCTION-102", "FUNCTION",
        "The candidate declares a SECURITY DEFINER function without an "
        "explicit search_path.",
        "SECURITY DEFINER with search_path mode absent or unknown",
        "function_security",
        reference="PostgreSQL: CREATE FUNCTION (search_path)",
        motor03_source="SEC-FUNC-002",
    ),
    _rule(
        "SECIMPACT-FUNCTION-103", "FUNCTION",
        "The candidate removes a function that declared security options.",
        "DROP FUNCTION on a declared SECURITY DEFINER function",
        "function_security",
        reference="PostgreSQL: DROP FUNCTION",
        motor03_source="SEC-FUNC-*",
    ),
    _rule(
        "SECIMPACT-FUNCTION-104", "FUNCTION",
        "A SECURITY DEFINER function declares an explicit search_path that "
        "still requires a trust review.",
        "SECURITY DEFINER with an explicit search_path declaration",
        "function_security",
        reference="PostgreSQL: CREATE FUNCTION (search_path)",
        motor03_source="SEC-FUNC-003, SEC-CHANGE-021",
    ),
    # -- View -------------------------------------------------------------
    _rule(
        "SECIMPACT-VIEW-101", "VIEW",
        "The candidate declares a view security option change.",
        "CREATE/ALTER VIEW with security_invoker or security_barrier",
        "view_security",
        reference="PostgreSQL: CREATE VIEW (security_invoker)",
        motor03_source="SEC-VIEW-001",
    ),
    _rule(
        "SECIMPACT-VIEW-102", "VIEW",
        "The candidate removes a view or materialized view that carried "
        "security options.",
        "DROP VIEW / DROP MATERIALIZED VIEW",
        "view_security",
        reference="PostgreSQL: DROP VIEW",
        motor03_source="SEC-VIEW-*",
    ),
    # -- Supabase ----------------------------------------------------------
    _rule(
        "SECIMPACT-SUPABASE-101", "SUPABASE",
        "A security-relevant change touches a schema that the supplied "
        "Supabase context exposes.",
        "explicit Supabase context and a managed/exposed schema",
        "supabase",
        reference="Supabase: API exposure and row level security",
        motor03_source="SEC-API-*, SEC-MANAGED-*",
    ),
    _rule(
        "SECIMPACT-SUPABASE-102", "SUPABASE",
        "A security-relevant change touches a schema whose Supabase "
        "exposure cannot be determined.",
        "no Supabase context supplied",
        "supabase",
        reference="Supabase: API exposure and row level security",
        motor03_source="SEC-API-*, SEC-MANAGED-*",
    ),
    # -- Structural --------------------------------------------------------
    _rule(
        "SECIMPACT-STRUCTURAL-001", "STRUCTURAL",
        "The candidate drops a relation that carried declared security "
        "declarations.",
        "DROP TABLE on a relation with declared RLS or policies",
        "structural",
        reference="PostgreSQL: DROP TABLE",
    ),
    _rule(
        "SECIMPACT-STRUCTURAL-002", "STRUCTURAL",
        "The candidate removes a column from a relation that carried "
        "declared policies.",
        "DROP COLUMN on a relation with declared policies",
        "structural",
        limitations=(
            *LIMITATIONS,
            "policy_column_references_unresolved",
        ),
        reference="PostgreSQL: Row Security Policies",
    ),
    _rule(
        "SECIMPACT-STRUCTURAL-003", "STRUCTURAL",
        "The candidate changes a column type on a relation that carried "
        "declared policies.",
        "ALTER COLUMN TYPE on a relation with declared policies",
        "structural",
        limitations=(
            *LIMITATIONS,
            "policy_expression_validity_not_verified",
        ),
        reference="PostgreSQL: Row Security Policies",
    ),
    _rule(
        "SECIMPACT-STRUCTURAL-004", "STRUCTURAL",
        "The candidate renames a relation that carried declared security "
        "state.",
        "RENAME on a relation with declared security state",
        "structural",
        reference="PostgreSQL: ALTER TABLE",
    ),
    _rule(
        "SECIMPACT-STRUCTURAL-005", "STRUCTURAL",
        "The candidate removes a function or view that carried declared "
        "security options.",
        "DROP on a declared security function or view",
        "structural",
        reference="PostgreSQL: DROP FUNCTION / DROP VIEW",
    ),
    _rule(
        "SECIMPACT-STRUCTURAL-006", "STRUCTURAL",
        "Core 03 reported a declared dependency on the candidate target.",
        "impact analysis reported dependents of the target",
        "structural",
        limitations=(
            *LIMITATIONS,
            "declared_dependency_not_proven_breakage",
        ),
    ),
    # -- Integrity ---------------------------------------------------------
    _rule(
        "SECIMPACT-INTEGRITY-001", "INTEGRITY",
        "The candidate removes a foreign-key constraint.",
        "DROP CONSTRAINT of a declared foreign key",
        "integrity",
        limitations=(
            *LIMITATIONS,
            "foreign_key_not_an_authorization_boundary",
        ),
        reference="PostgreSQL: Constraints (Foreign Keys)",
    ),
    _rule(
        "SECIMPACT-INTEGRITY-002", "INTEGRITY",
        "The candidate removes a unique or primary-key constraint.",
        "DROP CONSTRAINT of a declared UNIQUE or PRIMARY KEY",
        "integrity",
        limitations=(
            *LIMITATIONS,
            "uniqueness_not_tenant_isolation",
        ),
        reference="PostgreSQL: Constraints (Unique)",
    ),
    _rule(
        "SECIMPACT-INTEGRITY-003", "INTEGRITY",
        "The candidate removes a NOT NULL restriction.",
        "DROP NOT NULL on a declared column",
        "integrity",
        reference="PostgreSQL: Constraints (Not-Null)",
    ),
    _rule(
        "SECIMPACT-INTEGRITY-004", "INTEGRITY",
        "Core 05 reported declared constraint facts for the candidate "
        "target.",
        "integrity analysis reported constraints",
        "integrity",
        limitations=(
            *LIMITATIONS,
            "declared_constraint_state_only",
        ),
    ),
    # -- Transaction / operational ----------------------------------------
    _rule(
        "SECIMPACT-TRANSACTION-001", "TRANSACTION",
        "A security-related change is declared inside a transaction block.",
        "security operation with inside-declared-block context",
        "transaction",
        limitations=(
            *LIMITATIONS,
            "intermediate_state_not_observed",
            "exposure_window_not_asserted",
        ),
        reference="PostgreSQL: Transactions",
    ),
    _rule(
        "SECIMPACT-TRANSACTION-002", "TRANSACTION",
        "Core 06 reported lock requirements for a security-related change.",
        "lock analysis reported requirements for the same statement",
        "transaction",
        limitations=(
            *LIMITATIONS,
            "lock_not_observed",
            "duration_not_estimated",
        ),
        reference="PostgreSQL: Explicit Locking",
    ),
    _rule(
        "SECIMPACT-TRANSACTION-003", "TRANSACTION",
        "The execution context of a security-related change is unknown.",
        "security operation with unknown transaction context",
        "transaction",
        limitations=(
            *LIMITATIONS,
            "transaction_context_unknown",
        ),
        reference="PostgreSQL: Transactions",
    ),
    # -- Coverage ----------------------------------------------------------
    _rule(
        "SECIMPACT-COVERAGE-001", "COVERAGE",
        "A Motor 03 snapshot is incomplete, so security impact cannot be "
        "fully determined.",
        "snapshot status partial or snapshot reasons present",
        "coverage",
        motor03_source="SEC-*",
    ),
    _rule(
        "SECIMPACT-COVERAGE-003", "COVERAGE",
        "The candidate text could not be fully ingested by Motor 03.",
        "proposed snapshot ingestion incomplete",
        "coverage",
        motor03_source="SEC-*",
    ),
)

CATALOG = MappingProxyType(
    {
        rule.rule_id: rule
        for rule in (*_comparison_rules(), *_CORRELATION_RULES)
    }
)

#: Comparison category -> catalogue suffix.
COMPARISON_RULE_SUFFIX = {
    category: f"{number:03d}"
    for number, (category, _, _) in enumerate(
        COMPARISON_CATEGORIES, 1
    )
}

#: Motor 03 rule id -> Core 07 comparison family.
FAMILY_BY_MOTOR03_RULE = MappingProxyType({
    "SEC-CHANGE-001": "RLS",
    "SEC-CHANGE-002": "RLS",
    "SEC-CHANGE-003": "RLS",
    "SEC-CHANGE-004": "POLICY",
    "SEC-CHANGE-005": "POLICY",
    "SEC-CHANGE-006": "POLICY",
    "SEC-CHANGE-007": "POLICY",
    "SEC-CHANGE-008": "POLICY",
    "SEC-CHANGE-009": "POLICY",
    "SEC-CHANGE-010": "AUTH",
    "SEC-CHANGE-011": "AUTH",
    "SEC-CHANGE-012": "AUTH",
    "SEC-CHANGE-013": "AUTH",
    "SEC-CHANGE-014": "AUTH",
    "SEC-CHANGE-015": "AUTH",
    "SEC-CHANGE-016": "AUTH",
    "SEC-CHANGE-017": "FUNCTION",
    "SEC-CHANGE-018": "FUNCTION",
    "SEC-CHANGE-019": "VIEW",
    "SEC-CHANGE-020": "VIEW",
    "SEC-CHANGE-021": "FUNCTION",
})

#: Motor 03 rule prefix -> comparison family.
_FAMILY_PREFIXES = (
    ("SEC-RLS-", "RLS"),
    ("SEC-CHANGE-", "POLICY"),
    ("SEC-FUNC-", "FUNCTION"),
    ("SEC-VIEW-", "VIEW"),
    ("SEC-API-", "SUPABASE"),
    ("SEC-ROLE-", "SUPABASE"),
    ("SEC-STORAGE-", "SUPABASE"),
    ("SEC-RT-", "SUPABASE"),
    ("SEC-MANAGED-", "SUPABASE"),
    ("SEC-TENANT-", "SUPABASE"),
)


def family_for_motor03_rule(rule_id):
    """Return the Core 07 comparison family for a Motor 03 rule id."""

    exact = FAMILY_BY_MOTOR03_RULE.get(rule_id)

    if exact is not None:
        return exact

    for prefix, family in _FAMILY_PREFIXES:
        if rule_id.startswith(prefix):
            return family

    return None


def comparison_rule_id(family, category):
    """Return the ``SECIMPACT-*`` comparison rule for a category."""

    suffix = COMPARISON_RULE_SUFFIX.get(category)

    if suffix is None or family not in COMPARISON_FAMILIES:
        return None

    return f"SECIMPACT-{family}-{suffix}"


def get_rule(rule_id):
    return CATALOG.get(rule_id)


def registered_rules():
    return tuple(
        sorted(CATALOG.values(), key=lambda item: item.rule_id)
    )


__all__ = [
    "CATALOG",
    "COMPARISON_CATEGORIES",
    "COMPARISON_FAMILIES",
    "COMPARISON_RULE_SUFFIX",
    "FAMILY_BY_MOTOR03_RULE",
    "LIMITATIONS",
    "SecurityImpactRule",
    "comparison_rule_id",
    "family_for_motor03_rule",
    "get_rule",
    "registered_rules",
]
