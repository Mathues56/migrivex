"""Central, immutable catalog of operation definitions.

Each entry states the non-exclusive categories of an operation and the
fixed descriptive text the classifier attaches to it. Recognizing an AST
shape only makes the operation *classifiable*; it never implies the
statement would succeed, nor its effect on a live database.

Version-dependent notes cite the PostgreSQL documentation section that
authorizes them; the engine applies a version note only when the caller
supplies a known server version.
"""

from dataclasses import dataclass
from types import MappingProxyType

from .model import MigrationV2Error
from .operation_model import (
    OperationCategory,
    OperationKind,
)


@dataclass(frozen=True, slots=True)
class OperationDefinition:
    kind: OperationKind
    categories: tuple[OperationCategory, ...]
    declared_changes: tuple[str, ...] = ()
    potential_effects: tuple[str, ...] = ()
    #: Version notes as ``(minimum_server_version, note)``. The note applies
    #: when ``postgres_version >= minimum_server_version``. ``None`` means
    #: the note always applies.
    version_notes: tuple[tuple[int | None, str], ...] = ()

    def __post_init__(self):
        if not isinstance(self.kind, OperationKind):
            raise MigrationV2Error("OperationKind required")

        if not isinstance(self.categories, tuple) or not self.categories:
            raise MigrationV2Error("Categories required")


S_ = OperationCategory.STRUCTURAL
D_ = OperationCategory.DESTRUCTIVE
DM = OperationCategory.DATA_MANIPULATION
C_ = OperationCategory.CONSTRAINT
I_ = OperationCategory.INDEX
T_ = OperationCategory.TRANSACTION
SEC = OperationCategory.SECURITY
M_ = OperationCategory.MAINTENANCE
U_ = OperationCategory.UNKNOWN


def _definition(kind, categories, declared=(), effects=(), notes=()):
    return OperationDefinition(
        kind=kind,
        categories=categories,
        declared_changes=tuple(declared),
        potential_effects=tuple(effects),
        version_notes=tuple(notes),
    )


_DEFINITIONS = (
    _definition(
        OperationKind.CREATE_SCHEMA, (S_,),
        declared=("schema_created",),
        effects=("namespace_available",),
    ),
    _definition(
        OperationKind.CREATE_TABLE, (S_,),
        declared=("table_created",),
        effects=("object_added", "columns_declared"),
    ),
    _definition(
        OperationKind.ALTER_TABLE, (S_,),
        declared=("table_altered",),
        effects=("structure_may_change",),
    ),
    _definition(
        OperationKind.DROP_TABLE, (S_, D_),
        declared=("table_removed",),
        effects=("declared_object_removal", "potential_data_loss",
                 "dependent_objects_may_fail"),
    ),
    _definition(
        OperationKind.ADD_COLUMN, (S_,),
        declared=("column_added",),
        effects=("table_rewrite_possible",),
        notes=(
            (110000, "constant default no longer rewrites table (PG11+)"),
        ),
    ),
    _definition(
        OperationKind.DROP_COLUMN, (S_, D_),
        declared=("column_removed",),
        effects=("potential_data_loss", "dependent_objects_may_fail"),
    ),
    _definition(
        OperationKind.RENAME_COLUMN, (S_,),
        declared=("column_renamed",),
        effects=("dependent_objects_may_break",),
    ),
    _definition(
        OperationKind.RENAME_OBJECT, (S_,),
        declared=("object_renamed",),
        effects=("dependent_objects_may_break",),
    ),
    _definition(
        OperationKind.ALTER_COLUMN_TYPE, (S_,),
        declared=("column_type_changed",),
        effects=("table_rewrite_possible", "conversion_may_fail",
                 "dependent_objects_may_break"),
        notes=(
            (110000, "some type changes become metadata-only (PG11+)"),
        ),
    ),
    _definition(
        OperationKind.SET_DEFAULT, (S_,),
        declared=("column_default_changed",),
        effects=("future_rows_affected",),
    ),
    _definition(
        OperationKind.DROP_DEFAULT, (S_,),
        declared=("column_default_removed",),
        effects=("future_inserts_may_fail",),
    ),
    _definition(
        OperationKind.SET_NOT_NULL, (S_,),
        declared=("column_not_null_set",),
        effects=("existing_rows_must_conform", "may_fail_on_existing_data"),
        notes=(
            (120000,
             "SET NOT NULL may use a new index instead of full scan (PG12+)"),
        ),
    ),
    _definition(
        OperationKind.DROP_NOT_NULL, (S_,),
        declared=("column_not_null_removed",),
        effects=("constraint_relaxed",),
    ),
    _definition(
        OperationKind.INSERT, (DM,),
        declared=("rows_inserted",),
        effects=("data_changed",),
    ),
    _definition(
        OperationKind.UPDATE, (DM,),
        declared=("rows_updated",),
        effects=("data_changed",),
    ),
    _definition(
        OperationKind.DELETE, (DM,),
        declared=("rows_deleted",),
        effects=("data_changed",),
    ),
    _definition(
        OperationKind.TRUNCATE, (DM, D_),
        declared=("table_emptied",),
        effects=("potential_data_loss", "locks_table"),
    ),
    _definition(
        OperationKind.ADD_CONSTRAINT, (S_, C_),
        declared=("constraint_added",),
        effects=("existing_rows_must_conform", "may_fail_on_existing_data"),
        notes=(
            (120000,
             "NOT VALID defers existing-row check until VALIDATE (PG12+)"),
        ),
    ),
    _definition(
        OperationKind.DROP_CONSTRAINT, (S_, C_),
        declared=("constraint_removed",),
        effects=("integrity_relaxed",),
    ),
    _definition(
        OperationKind.VALIDATE_CONSTRAINT, (C_,),
        declared=("constraint_validated",),
        effects=("existing_rows_checked", "locks_table",
                 "may_fail_on_existing_data"),
    ),
    _definition(
        OperationKind.CREATE_INDEX, (S_, I_),
        declared=("index_created",),
        effects=("write_cost_increased",),
        notes=(
            (0, (
                "CONCURRENTLY avoids blocking writes but cannot run in a "
                "transaction block"
            )),
        ),
    ),
    _definition(
        OperationKind.DROP_INDEX, (S_, I_, D_),
        declared=("index_removed",),
        effects=("query_plan_may_change",),
        notes=(
            (0, "CONCURRENTLY cannot run in a transaction block"),
        ),
    ),
    _definition(
        OperationKind.REINDEX, (I_, M_),
        declared=("index_rebuilt",),
        effects=("locks_or_blocks_writes",),
        notes=(
            (120000, "REINDEX CONCURRENTLY is available from PG12"),
        ),
    ),
    _definition(
        OperationKind.GRANT, (SEC,),
        declared=("privilege_granted",),
        effects=("access_broadened",),
    ),
    _definition(
        OperationKind.REVOKE, (SEC,),
        declared=("privilege_revoked",),
        effects=("access_narrowed",),
    ),
    _definition(
        OperationKind.CREATE_POLICY, (SEC,),
        declared=("policy_created",),
        effects=("row_visibility_may_change",),
    ),
    _definition(
        OperationKind.ALTER_POLICY, (SEC,),
        declared=("policy_altered",),
        effects=("row_visibility_may_change",),
    ),
    _definition(
        OperationKind.DROP_POLICY, (SEC,),
        declared=("policy_removed",),
        effects=("row_visibility_may_change",),
    ),
    _definition(
        OperationKind.ENABLE_RLS, (SEC,),
        declared=("rls_enabled",),
        effects=("row_visibility_restricted",),
    ),
    _definition(
        OperationKind.DISABLE_RLS, (SEC,),
        declared=("rls_disabled",),
        effects=("row_visibility_may_broaden",),
    ),
    _definition(
        OperationKind.FORCE_RLS, (SEC,),
        declared=("rls_forced",),
        effects=("row_visibility_applies_to_owner",),
    ),
    _definition(
        OperationKind.NO_FORCE_RLS, (SEC,),
        declared=("rls_force_removed",),
        effects=("owner_may_bypass_rls",),
    ),
    _definition(
        OperationKind.TRANSACTION_CONTROL, (T_,),
        declared=("transaction_boundary",),
        effects=("execution_context_changed",),
    ),
    _definition(
        OperationKind.LOCK_TABLE, (S_,),
        declared=("table_lock_requested",),
        effects=("concurrent_access_may_block",),
    ),
    _definition(
        OperationKind.SET_CONFIG, (T_,),
        declared=("session_configuration_set",),
        effects=("session_behaviour_may_change",),
    ),
    _definition(
        OperationKind.VACUUM, (M_,),
        declared=("vacuum_requested",),
        effects=("physical_cleanup",),
        notes=(
            (0, "VACUUM cannot run inside a transaction block"),
        ),
    ),
    _definition(
        OperationKind.ANALYZE, (M_,),
        declared=("statistics_refreshed",),
        effects=("planner_statistics_updated",),
    ),
    _definition(
        OperationKind.REFRESH_MATERIALIZED_VIEW, (M_,),
        declared=("materialized_view_refreshed",),
        effects=("contents_recomputed", "locks_view"),
        notes=(
            (0, (
                "CONCURRENTLY requires a unique index and cannot run in a "
                "transaction block"
            )),
        ),
    ),
    _definition(
        OperationKind.OTHER_DDL, (S_, U_),
        declared=("ddl_present",),
        effects=("structure_may_change",),
    ),
    _definition(
        OperationKind.UNRECOGNIZED, (U_,),
        declared=(),
        effects=(),
    ),
)

CATALOG = MappingProxyType({
    definition.kind: definition for definition in _DEFINITIONS
})


def definition_for(kind):
    return CATALOG[kind]


def registered_kinds():
    return tuple(sorted(CATALOG, key=lambda item: item.value))


def version_notes_for(kind, postgres_version):
    """Return notes applicable to ``kind`` at ``postgres_version``.

    With an unknown version, only notes that apply unconditionally
    (``None`` minimum) are returned; version-gated notes are withheld rather
    than guessed.
    """

    definition = CATALOG[kind]
    notes = []

    for minimum, note in definition.version_notes:

        # ``None`` and ``0`` both mean "applies regardless of version".
        if minimum is None or minimum == 0:
            notes.append(note)
            continue

        if postgres_version is None:
            continue

        if postgres_version >= minimum:
            notes.append(note)

    return tuple(notes)


__all__ = [
    "CATALOG",
    "OperationDefinition",
    "definition_for",
    "registered_kinds",
    "version_notes_for",
]
