"""Deterministic catalog of lock and execution-risk rules.

Every rule records its condition, the PostgreSQL versions it applies to, the
evidence it needs, its known limitation and an official reference. Rules
carry no severity (Core 08 consolidates severity).
"""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class LockRule:
    rule_id: str
    description: str
    condition: str
    dimensions: tuple[str, ...]
    limitations: tuple[str, ...]
    min_version: int | None = None
    reference: str | None = None

    def __post_init__(self):
        if not isinstance(self.rule_id, str) or not self.rule_id:
            raise ValueError("Rule id required")

        if not isinstance(self.dimensions, tuple) or not self.dimensions:
            raise ValueError("Dimensions required")


_RULES = (
    LockRule(
        "LOCK-TABLE-ACCESS-EXCLUSIVE",
        "Operation takes ACCESS EXCLUSIVE on the target table.",
        "DROP TABLE, TRUNCATE, ALTER TABLE, VACUUM FULL",
        ("lock", "blocking"),
        (
            ("A requirement, not an observed lock; duration and contention "
            "are unknown."),
        ),
        reference="PostgreSQL: Explicit Locking",
    ),
    LockRule(
        "LOCK-TABLE-SHARE-UPDATE-EXCLUSIVE",
        "Operation takes SHARE UPDATE EXCLUSIVE on the target table.",
        "CREATE INDEX CONCURRENTLY, VACUUM (non-FULL), ANALYZE",
        ("lock", "blocking"),
        (
            "CONCURRENTLY cannot run inside a transaction block.",
        ),
        reference="PostgreSQL: CREATE INDEX",
    ),
    LockRule(
        "LOCK-TABLE-SHARE",
        "Operation takes SHARE on the target table.",
        "CREATE INDEX (non-CONCURRENTLY)",
        ("lock", "blocking"),
        (
            "Blocks writes but allows reads.",
        ),
        reference="PostgreSQL: CREATE INDEX",
    ),
    LockRule(
        "LOCK-TABLE-ROW-EXCLUSIVE",
        "Operation takes ROW EXCLUSIVE on the target table.",
        "INSERT, UPDATE, DELETE",
        ("lock",),
        (
            "Row locks themselves are not table modes.",
        ),
        reference="PostgreSQL: Explicit Locking",
    ),
    LockRule(
        "LOCK-COLUMN-ACCESS-EXCLUSIVE",
        "Column alter takes ACCESS EXCLUSIVE on the target table.",
        "ADD/DROP/RENAME/TYPE/NOT NULL/DEFAULT column changes",
        ("lock", "rewrite"),
        (
            ("Whether the table is physically rewritten depends on the "
            "specific change and version."),
        ),
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "LOCK-CONSTRAINT-ACCESS-EXCLUSIVE",
        "Adding a constraint takes ACCESS EXCLUSIVE on the table.",
        "ADD CONSTRAINT (PRIMARY KEY, UNIQUE, CHECK, FOREIGN KEY)",
        ("lock", "scan"),
        (
            ("The existing-row validation is not verified; NOT VALID defers "
            "it."),
        ),
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "LOCK-CONSTRAINT-FK-REFERENCED",
        "A foreign key also takes SHARE ROW EXCLUSIVE on the referenced "
        "table.",
        "ADD CONSTRAINT ... REFERENCES (and inline CREATE TABLE foreign key)",
        ("lock", "multi_object"),
        (
            ("The referenced table is taken from the parser or Core 05 "
            "declared state; other objects are not invented."),
        ),
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "LOCK-CONSTRAINT-VALIDATE-SHARE-UPDATE-EXCLUSIVE",
        "VALIDATE CONSTRAINT takes SHARE UPDATE EXCLUSIVE.",
        "VALIDATE CONSTRAINT",
        ("lock", "scan"),
        (
            "Does not block reads or writes that use row-level locks.",
        ),
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "LOCK-INDEX-CONCURRENTLY-NO-BLOCK",
        "CREATE INDEX CONCURRENTLY avoids blocking writes.",
        "CREATE INDEX CONCURRENTLY",
        ("lock", "concurrency"),
        (
            ("Takes SHARE UPDATE EXCLUSIVE, may fail, and cannot run in a "
            "transaction block."),
        ),
        reference="PostgreSQL: CREATE INDEX",
    ),
    LockRule(
        "LOCK-INDEX-DROP-ACCESS-EXCLUSIVE",
        "DROP INDEX (non-CONCURRENTLY) takes ACCESS EXCLUSIVE on the index.",
        "DROP INDEX",
        ("lock", "blocking"),
        (
            "Blocks concurrent queries that use the index.",
        ),
        reference="PostgreSQL: DROP INDEX",
    ),
    LockRule(
        "LOCK-INDEX-REINDEX",
        "REINDEX blocks writes; CONCURRENTLY does not block basic reads.",
        "REINDEX / REINDEX CONCURRENTLY",
        ("lock", "concurrency"),
        (
            ("REINDEX CONCURRENTLY requires PostgreSQL 12+ and cannot run in "
            "a transaction block."),
        ),
        min_version=120000,
        reference="PostgreSQL: REINDEX",
    ),
    LockRule(
        "LOCK-MAINTENANCE-VACUUM-FULL",
        "VACUUM FULL rewrites the table under ACCESS EXCLUSIVE.",
        "VACUUM FULL",
        ("lock", "rewrite", "blocking"),
        (
            "Holds ACCESS EXCLUSIVE for the duration; duration is unknown.",
        ),
        reference="PostgreSQL: VACUUM",
    ),
    LockRule(
        "LOCK-MAINTENANCE-REFRESH-MATVIEW",
        "REFRESH MATERIALIZED VIEW blocks reads; CONCURRENTLY does not.",
        "REFRESH MATERIALIZED VIEW [CONCURRENTLY]",
        ("lock", "concurrency"),
        (
            ("CONCURRENTLY needs a unique index and cannot run in a "
            "transaction block."),
        ),
        reference="PostgreSQL: REFRESH MATERIALIZED VIEW",
    ),
    LockRule(
        "LOCK-TRANSACTION-CONCURRENT",
        "CONCURRENTLY operations cannot run inside a transaction block.",
        "CONCURRENTLY inside a declared BEGIN block",
        ("transaction",),
        (
            ("The statement may still be wrapped by an external runner; the "
            "file's absence of BEGIN proves nothing."),
        ),
        reference="PostgreSQL: CREATE INDEX",
    ),
    LockRule(
        "LOCK-TRANSACTION-RETENTION",
        "Locks are held until the enclosing transaction ends.",
        "operation inside a declared transaction block",
        ("transaction",),
        (
            "Transaction end is not observed; hold duration is unknown.",
        ),
        reference="PostgreSQL: Explicit Locking",
    ),
    LockRule(
        "LOCK-CONFLICT-READS",
        "Required mode can block concurrent reads (ACCESS SHARE).",
        "required mode conflicts with ACCESS SHARE",
        ("conflict",),
        (
            ("Conflict is with other transactions only; the holding "
            "transaction does not block itself."),
        ),
        reference="PostgreSQL: Explicit Locking",
    ),
    LockRule(
        "LOCK-CONFLICT-WRITES",
        "Required mode can block concurrent writes (ROW EXCLUSIVE).",
        "required mode conflicts with ROW EXCLUSIVE",
        ("conflict",),
        (
            "No statement about how long or how often this happens.",
        ),
        reference="PostgreSQL: Explicit Locking",
    ),
    LockRule(
        "REWRITE-TYPE-CHANGE",
        "ALTER COLUMN TYPE may rewrite the table.",
        "ALTER COLUMN TYPE",
        ("rewrite",),
        (
            ("Some conversions are metadata-only; conversion-specific "
            "rewrite is not verified per type here."),
        ),
        min_version=110000,
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "REWRITE-ADD-COLUMN",
        "ADD COLUMN with a non-null constant default may rewrite the table.",
        "ADD COLUMN ... DEFAULT",
        ("rewrite",),
        (
            ("From PostgreSQL 11 a constant default no longer rewrites; a "
            "volatile default still may. Volatility is not evaluated."),
        ),
        min_version=110000,
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "REWRITE-NOT-CHECKED",
        "Rewrite cannot be determined from the available information.",
        "insufficient type/version information",
        ("rewrite",),
        (
            "Rewritten state is never claimed when unknown.",
        ),
    ),
    LockRule(
        "SCAN-SET-NOT-NULL",
        "SET NOT NULL may scan the table for NULLs.",
        "SET NOT NULL",
        ("scan",),
        (
            ("PG12+ may use a valid CHECK constraint instead of a full scan; "
            "the constraint is not verified."),
        ),
        min_version=120000,
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "SCAN-ADD-CHECK",
        "ADD CHECK may scan existing rows unless NOT VALID.",
        "ADD CONSTRAINT CHECK",
        ("scan",),
        (
            ("NOT VALID defers the scan; the actual expression is not "
            "evaluated."),
        ),
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "SCAN-ADD-FK",
        "ADD FOREIGN KEY may scan both tables unless NOT VALID.",
        "ADD CONSTRAINT ... FOREIGN KEY",
        ("scan", "multi_object"),
        (
            ("NOT VALID skips the initial scan; referential state is not "
            "verified."),
        ),
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "SCAN-ADD-PRIMARY-UNIQUE",
        "ADD PRIMARY KEY / UNIQUE builds an index over the table.",
        "ADD CONSTRAINT PRIMARY KEY / UNIQUE",
        ("scan", "index_build"),
        (
            "Existing duplicate values would fail; data is not verified.",
        ),
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "SCAN-VALIDATE-CONSTRAINT",
        "VALIDATE CONSTRAINT scans existing rows.",
        "VALIDATE CONSTRAINT",
        ("scan",),
        (
            "Holds a weaker lock but still reads the whole table.",
        ),
        reference="PostgreSQL: ALTER TABLE",
    ),
    LockRule(
        "SCAN-CREATE-INDEX",
        "CREATE INDEX scans the table to build the index.",
        "CREATE INDEX [CONCURRENTLY]",
        ("scan", "index_build"),
        (
            "CONCURRENTLY still performs two scans; duration is unknown.",
        ),
        reference="PostgreSQL: CREATE INDEX",
    ),
    LockRule(
        "TIMEOUT-DECLARED",
        "A lock/statement/idle timeout is declared in the migration.",
        "SET [LOCAL] lock_timeout / statement_timeout / "
        "idle_in_transaction_session_timeout",
        ("timeout",),
        (
            ("The declared value does not guarantee avoidance of downtime, "
            "and the effective server value is unknown."),
        ),
        reference="PostgreSQL: Client Connection Defaults",
    ),
    LockRule(
        "EXECUTION-UNKNOWN-ENVIRONMENT",
        "Duration, contention and downtime cannot be estimated statically.",
        "always",
        ("environment",),
        (
            ("Row counts, table sizes, concurrent transactions, active locks "
            "and infrastructure are unavailable."),
        ),
    ),
)

CATALOG = MappingProxyType({rule.rule_id: rule for rule in _RULES})


def get_rule(rule_id):
    return CATALOG.get(rule_id)


def registered_rules():
    return tuple(sorted(CATALOG.values(), key=lambda item: item.rule_id))


__all__ = [
    "CATALOG",
    "LockRule",
    "get_rule",
    "registered_rules",
]
