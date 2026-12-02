"""Table rewrite and scan intelligence.

Both statuses are deliberately conservative. A rewrite is reported as
required only for cases the model can name; an unknown default's volatility
or an unresolvable type leaves the answer UNKNOWN. No duration is estimated.
"""

from .lock_model import (
    LockKnowledge,
    RewriteRequirement,
    RewriteStatus,
    ScanRequirement,
    ScanStatus,
)
from .operation_model import OperationKind

_LIMIT = (
    ("Row counts, table sizes and storage are unknown; no duration is "
    "estimated."),
)


def rewrite_for(operation, *, postgres_version=None):
    """Return a :class:`RewriteRequirement` for one operation, or ``None``."""

    kind = operation.kind

    if kind == OperationKind.VACUUM:
        if "full" in operation.flags:
            return RewriteRequirement(
                status=RewriteStatus.REWRITE_REQUIRED_WITHIN_MODEL,
                reason="VACUUM FULL rewrites the table",
                conditions=("vacuum_full",),
                knowledge=LockKnowledge.DOCUMENTED,
                limitations=_LIMIT,
            )
        return None

    if kind == OperationKind.ALTER_COLUMN_TYPE:
        return RewriteRequirement(
            status=RewriteStatus.REWRITE_POSSIBLE,
            reason="ALTER COLUMN TYPE may rewrite the table",
            conditions=(
                "type_change",
                "some_conversions_metadata_only",
                "conversion_not_verified",
            ),
            knowledge=LockKnowledge.INCONCLUSIVE,
            limitations=(
                ("Whether this specific conversion rewrites depends on the "
                "type pair and version; it is not verified here."),
                _LIMIT,
            ),
        )

    if kind == OperationKind.ADD_COLUMN:
        return _add_column_rewrite(operation, postgres_version)

    if kind == OperationKind.DROP_COLUMN:
        # Dropping a column never rewrites the table in PostgreSQL.
        return RewriteRequirement(
            status=RewriteStatus.REWRITE_NOT_REQUIRED_WITHIN_MODEL,
            reason="DROP COLUMN does not rewrite the table",
            conditions=("metadata_only",),
            knowledge=LockKnowledge.DOCUMENTED,
            limitations=_LIMIT,
        )

    return None


def _add_column_rewrite(operation, postgres_version):
    # A default is recorded as a flag only when the classifier saw one.
    has_default = "has_default" in operation.flags
    expression_default = "default_expression" in operation.flags

    if not has_default:
        return RewriteRequirement(
            status=RewriteStatus.REWRITE_NOT_REQUIRED_WITHIN_MODEL,
            reason="ADD COLUMN without default does not rewrite",
            conditions=("no_default",),
            knowledge=LockKnowledge.DOCUMENTED,
            limitations=_LIMIT,
        )

    if postgres_version is None:
        return RewriteRequirement(
            status=RewriteStatus.UNKNOWN,
            reason="ADD COLUMN with default: rewrite depends on version",
            conditions=("default_present", "server_version_unknown"),
            knowledge=LockKnowledge.UNKNOWN,
            limitations=(
                ("From PostgreSQL 11 a constant default no longer rewrites; "
                "the server version is unknown."),
                _LIMIT,
            ),
        )

    if postgres_version < 110000:
        # Before PostgreSQL 11 *any* default rewrites the table.
        return RewriteRequirement(
            status=RewriteStatus.REWRITE_REQUIRED_WITHIN_MODEL,
            reason="ADD COLUMN with default rewrites before PostgreSQL 11",
            conditions=("default_present", "pre_pg11"),
            knowledge=LockKnowledge.DOCUMENTED,
            limitations=_LIMIT,
        )

    # From PostgreSQL 11 a *constant* default is stored in the catalog and
    # does not rewrite. A non-constant expression may still; the model only
    # knows it is non-constant, not whether it is volatile.
    if not expression_default:
        return RewriteRequirement(
            status=RewriteStatus.REWRITE_NOT_REQUIRED_WITHIN_MODEL,
            reason=(
                "ADD COLUMN with a constant default is metadata-only on "
                "PostgreSQL 11+"
            ),
            conditions=(
                "default_present", "pg11_or_later", "constant_default",
            ),
            knowledge=LockKnowledge.DOCUMENTED,
            limitations=_LIMIT,
        )

    return RewriteRequirement(
        status=RewriteStatus.REWRITE_POSSIBLE,
        reason=(
            "ADD COLUMN with a non-constant default may rewrite on "
            "PostgreSQL 11+"
        ),
        conditions=(
            "default_present",
            "pg11_or_later",
            "non_constant_default",
            "default_volatility_not_evaluated",
        ),
        knowledge=LockKnowledge.INCONCLUSIVE,
        limitations=(
            "Default expression volatility is not evaluated.",
            _LIMIT,
        ),
    )


def scan_for(operation, *, postgres_version=None):
    """Return a :class:`ScanRequirement` for one operation, or ``None``."""

    kind = operation.kind

    if kind == OperationKind.SET_NOT_NULL:
        if postgres_version is not None and postgres_version >= 120000:
            return ScanRequirement(
                status=ScanStatus.SCAN_POSSIBLE,
                reason=(
                    "SET NOT NULL may scan unless a valid CHECK constraint "
                    "satisfies it (PostgreSQL 12+)"
                ),
                conditions=("set_not_null", "constraint_not_verified"),
                knowledge=LockKnowledge.INCONCLUSIVE,
                limitations=(
                    ("Presence of a suitable valid CHECK constraint is not "
                    "verified."),
                    _LIMIT,
                ),
            )

        return ScanRequirement(
            status=ScanStatus.SCAN_REQUIRED_WITHIN_MODEL,
            reason="SET NOT NULL scans for NULLs",
            conditions=("set_not_null",),
            knowledge=LockKnowledge.INFERRED,
            limitations=(
                "Null presence is not verified; the scan may fail.",
                _LIMIT,
            ),
        )

    if kind == OperationKind.ADD_CONSTRAINT:
        return _add_constraint_scan(operation)

    if kind == OperationKind.VALIDATE_CONSTRAINT:
        return ScanRequirement(
            status=ScanStatus.SCAN_REQUIRED_WITHIN_MODEL,
            reason="VALIDATE CONSTRAINT scans existing rows",
            conditions=("validate_constraint", "table_scan"),
            knowledge=LockKnowledge.DOCUMENTED,
            limitations=_LIMIT,
        )

    if kind == OperationKind.CREATE_INDEX:
        if "concurrent" in operation.flags:
            return ScanRequirement(
                status=ScanStatus.SCAN_REQUIRED_WITHIN_MODEL,
                reason=(
                    "CREATE INDEX CONCURRENTLY scans the table more than once "
                    "to build without blocking writes"
                ),
                conditions=("index_build", "concurrently", "multiple_scans"),
                knowledge=LockKnowledge.DOCUMENTED,
                limitations=_LIMIT,
            )

        return ScanRequirement(
            status=ScanStatus.SCAN_REQUIRED_WITHIN_MODEL,
            reason="CREATE INDEX scans the table to build the index",
            conditions=("index_build", "table_scan"),
            knowledge=LockKnowledge.DOCUMENTED,
            limitations=_LIMIT,
        )

    return None


def _add_constraint_scan(operation):
    if "not_valid" in operation.flags:
        return ScanRequirement(
            status=ScanStatus.SCAN_NOT_REQUIRED_WITHIN_MODEL,
            reason="NOT VALID defers existing-row checks",
            conditions=("not_valid", *_constraint_conditions(operation)),
            knowledge=LockKnowledge.DOCUMENTED,
            limitations=(
                "The later VALIDATE still scans.",
                _LIMIT,
            ),
        )

    constraint_kind = _constraint_kind(operation)

    if constraint_kind == "foreign_key":
        return ScanRequirement(
            status=ScanStatus.SCAN_REQUIRED_WITHIN_MODEL,
            reason=(
                "ADD FOREIGN KEY validates rows in both the referencing and "
                "referenced tables"
            ),
            conditions=("constraint:foreign_key", "multi_table_scan"),
            knowledge=LockKnowledge.INFERRED,
            limitations=(
                ("Referential state of existing rows is not verified."),
                _LIMIT,
            ),
        )

    if constraint_kind in ("primary_key", "unique"):
        return ScanRequirement(
            status=ScanStatus.SCAN_REQUIRED_WITHIN_MODEL,
            reason=(
                "ADD PRIMARY KEY / UNIQUE builds an index and scans the table "
                "for duplicate values"
            ),
            conditions=(
                f"constraint:{constraint_kind}", "index_build", "table_scan",
            ),
            knowledge=LockKnowledge.INFERRED,
            limitations=(
                ("Existing duplicate values would fail; data is not "
                 "verified."),
                _LIMIT,
            ),
        )

    if constraint_kind == "check":
        return ScanRequirement(
            status=ScanStatus.SCAN_REQUIRED_WITHIN_MODEL,
            reason="ADD CHECK scans existing rows to verify the predicate",
            conditions=("constraint:check", "table_scan"),
            knowledge=LockKnowledge.INFERRED,
            limitations=(
                ("Constraint expression is not evaluated; data is not "
                 "verified."),
                _LIMIT,
            ),
        )

    return ScanRequirement(
        status=ScanStatus.SCAN_REQUIRED_WITHIN_MODEL,
        reason="ADD CONSTRAINT validates existing rows",
        conditions=("constraint_added", "existing_rows_checked"),
        knowledge=LockKnowledge.INFERRED,
        limitations=(
            ("Constraint expression is not evaluated; data is not "
             "verified."),
            _LIMIT,
        ),
    )


def _constraint_kind(operation):
    for flag in operation.flags:
        if flag.startswith("constraint:"):
            return flag.partition(":")[2]

    return None


def _constraint_conditions(operation):
    kind = _constraint_kind(operation)

    return () if kind is None else (f"constraint:{kind}",)


__all__ = [
    "rewrite_for",
    "scan_for",
]
