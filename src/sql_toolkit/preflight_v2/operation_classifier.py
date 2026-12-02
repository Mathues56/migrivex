"""Conservative AST classifier for SQL operations.

The classifier recognizes an operation from its AST shape and records what
the statement declares, what may follow, and what remains unknown. It never
proves the statement would execute, never counts rows, and never evaluates
expressions. Unqualified or unstated targets are preserved as given, with an
explicit unknown; nothing is resolved against a schema it was not told.
"""

from pglast import ast

from .operation_catalog import definition_for, version_notes_for
from .operation_model import (
    KnowledgeLevel,
    OperationCategory,
    OperationKind,
    OperationRecord,
    TransactionContext,
)

#: Statements that are DDL but have no more specific kind in this core yet.
_OTHER_DDL_TYPES = frozenset({
    "ViewStmt",
    "CreateTableAsStmt",
    "CreateSeqStmt",
    "CreateEnumStmt",
    "AlterEnumStmt",
    "CreateDomainStmt",
    "CreateFunctionStmt",
    "CreateTrigStmt",
    "CreateExtensionStmt",
    "CreateForeignTableStmt",
    "CreatePublicationStmt",
    "AlterOwnerStmt",
    "AlterObjectSchemaStmt",
    "CommentStmt",
    "DoStmt",
    "CreateRoleStmt",
    "AlterRoleStmt",
    "DropRoleStmt",
})

_ALTER_TABLE_SUBTYPES = {
    "AT_AddColumn": OperationKind.ADD_COLUMN,
    "AT_DropColumn": OperationKind.DROP_COLUMN,
    "AT_AlterColumnType": OperationKind.ALTER_COLUMN_TYPE,
    "AT_ColumnDefault": OperationKind.SET_DEFAULT,
    "AT_SetNotNull": OperationKind.SET_NOT_NULL,
    "AT_DropNotNull": OperationKind.DROP_NOT_NULL,
    "AT_AddConstraint": OperationKind.ADD_CONSTRAINT,
    "AT_DropConstraint": OperationKind.DROP_CONSTRAINT,
    "AT_ValidateConstraint": OperationKind.VALIDATE_CONSTRAINT,
    "AT_EnableRowSecurity": OperationKind.ENABLE_RLS,
    "AT_DisableRowSecurity": OperationKind.DISABLE_RLS,
    "AT_ForceRowSecurity": OperationKind.FORCE_RLS,
    "AT_NoForceRowSecurity": OperationKind.NO_FORCE_RLS,
}

_TRANSACTION_KINDS = frozenset({
    "TRANS_STMT_BEGIN",
    "TRANS_STMT_START",
    "TRANS_STMT_COMMIT",
    "TRANS_STMT_ROLLBACK",
    "TRANS_STMT_SAVEPOINT",
    "TRANS_STMT_RELEASE",
    "TRANS_STMT_ROLLBACK_TO",
    "TRANS_STMT_PREPARE",
    "TRANS_STMT_COMMIT_PREPARED",
    "TRANS_STMT_ROLLBACK_PREPARED",
})

#: Subtypes that open or close a declared block.
_BLOCK_OPEN = frozenset({"TRANS_STMT_BEGIN", "TRANS_STMT_START"})
_BLOCK_CLOSE = frozenset({"TRANS_STMT_COMMIT", "TRANS_STMT_ROLLBACK"})

#: Operations that PostgreSQL will refuse inside a transaction block. This
#: is a *declared* incompatibility, independent of any runner behavior.
_TRANSACTION_INCOMPATIBLE = frozenset({
    OperationKind.CREATE_INDEX,   # only when CONCURRENTLY
    OperationKind.DROP_INDEX,     # only when CONCURRENTLY
    OperationKind.REINDEX,        # only when CONCURRENTLY
    OperationKind.VACUUM,
    OperationKind.REFRESH_MATERIALIZED_VIEW,  # only when CONCURRENTLY
})


def _enum_name(value):
    return getattr(value, "name", None)


def _qualified(rangename):
    """Return ``schema.name`` as written, or the bare name.

    No schema is invented: an unqualified name stays unqualified.
    """

    if rangename is None:
        return None

    name = getattr(rangename, "relname", None)

    if not name:
        return None

    schema = getattr(rangename, "schemaname", None)

    return f"{schema}.{name}" if schema else name


def _is_qualified(rangename):
    return bool(getattr(rangename, "schemaname", None))


def _target_for(stmt):
    for attribute in ("relation", "table", "rel"):
        node = getattr(stmt, attribute, None)

        if node is not None:
            return _qualified(node)

    return None


def _record(kind, ast_type, target, evidence, *, categories=None,
            unknowns=(), knowledge=KnowledgeLevel.RECOGNIZED,
            transaction=TransactionContext.UNKNOWN,
            postgres_version=None, declared_changes=(),
            potential_effects=(), related=(), flags=()):
    definition = definition_for(kind)

    resolved_categories = (
        definition.categories if categories is None else categories
    )

    merged_changes = (
        definition.declared_changes
        if declared_changes == ()
        else tuple(declared_changes)
    )

    merged_effects = (
        definition.potential_effects
        if potential_effects == ()
        else tuple(potential_effects)
    )

    notes = version_notes_for(kind, postgres_version)

    merged_unknowns = list(unknowns)
    merged_effects = list(merged_effects)

    for note in notes:
        if note not in merged_effects:
            merged_effects.append(note)

    identity = target

    return OperationRecord(
        kind=kind,
        categories=resolved_categories,
        ast_type=ast_type,
        target=target,
        target_identity=identity,
        declared_changes=merged_changes,
        potential_effects=tuple(merged_effects),
        unknowns=tuple(merged_unknowns),
        evidence=evidence,
        knowledge=knowledge,
        transaction=transaction,
        postgres_version=postgres_version,
        version_dependent=notes,
        related_targets=tuple(related),
        flags=tuple(sorted(set(flags))),
    )


def classify_statement(stmt, evidence, *, postgres_version=None,
                       transaction=TransactionContext.UNKNOWN):
    """Return the list of operation records for one statement.

    A statement with several actions (for example a multi-action
    ``ALTER TABLE``) yields one record per recognized action. Nothing is
    guessed for actions that are not recognized.
    """

    ast_type = type(stmt).__name__
    version = postgres_version

    if isinstance(stmt, ast.CreateSchemaStmt):
        return [_record(
            OperationKind.CREATE_SCHEMA, ast_type,
            stmt.schemaname, evidence,
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.CreateStmt):
        unknowns = []

        if not _is_qualified(stmt.relation):
            unknowns.append("target_schema_not_stated")

        table_flags, table_related = _create_table_details(stmt)

        return [_record(
            OperationKind.CREATE_TABLE, ast_type,
            _target_for(stmt), evidence,
            unknowns=tuple(unknowns),
            knowledge=(
                KnowledgeLevel.PARTIAL if unknowns
                else KnowledgeLevel.RECOGNIZED
            ),
            transaction=transaction, postgres_version=version,
            related=table_related, flags=table_flags,
        )]

    if isinstance(stmt, ast.AlterTableStmt):
        return _classify_alter_table(
            stmt, ast_type, evidence, version, transaction
        )

    if isinstance(stmt, ast.RenameStmt):
        rename = _enum_name(stmt.renameType)
        kind = (
            OperationKind.RENAME_COLUMN
            if rename == "OBJECT_COLUMN"
            else OperationKind.RENAME_OBJECT
        )
        return [_record(
            kind, ast_type, _target_for(stmt), evidence,
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.DropStmt):
        return _classify_drop(stmt, ast_type, evidence, version, transaction)

    if isinstance(stmt, ast.TruncateStmt):
        relations = getattr(stmt, "relations", None) or ()
        targets = [
            _qualified(node) for node in relations
            if getattr(node, "relname", None)
        ]
        records = []

        for target in targets or [None]:
            unknowns = ()
            if len(targets) > 1:
                unknowns = ("multiple_targets",)

            records.append(_record(
                OperationKind.TRUNCATE, ast_type, target, evidence,
                unknowns=unknowns,
                transaction=transaction, postgres_version=version,
            ))

        return records

    if isinstance(stmt, ast.InsertStmt):
        relation = getattr(stmt, "relation", None)
        unknowns = ()

        if relation is not None and not _is_qualified(relation):
            unknowns = ("target_schema_not_stated",)

        return [_record(
            OperationKind.INSERT, ast_type, _target_for(stmt), evidence,
            unknowns=unknowns,
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.UpdateStmt):
        return [_record(
            OperationKind.UPDATE, ast_type, _target_for(stmt), evidence,
            potential_effects=_data_effects(stmt.whereClause),
            unknowns=_data_unknowns(stmt.whereClause),
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.DeleteStmt):
        return [_record(
            OperationKind.DELETE, ast_type, _target_for(stmt), evidence,
            potential_effects=_data_effects(stmt.whereClause),
            unknowns=_data_unknowns(stmt.whereClause),
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.IndexStmt):
        return [_classify_create_index(
            stmt, ast_type, evidence, version, transaction
        )]

    if isinstance(stmt, ast.ReindexStmt):
        concurrent = _has_param(stmt.params, "concurrently")
        unknowns = (
            ("concurrent_requires_outside_transaction",)
            if concurrent else ()
        )
        return [_record(
            OperationKind.REINDEX, ast_type,
            _reindex_target(stmt), evidence,
            unknowns=unknowns,
            flags=((
                "concurrent",) if _has_param(stmt.params, "concurrently")
                else ()),
            knowledge=(
                KnowledgeLevel.PARTIAL if unknowns
                else KnowledgeLevel.RECOGNIZED
            ),
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.GrantStmt):
        kind = (
            OperationKind.GRANT if stmt.is_grant
            else OperationKind.REVOKE
        )
        return [_record(
            kind, ast_type, _grant_target(stmt), evidence,
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.CreatePolicyStmt):
        return [_record(
            OperationKind.CREATE_POLICY, ast_type,
            _qualified(stmt.table), evidence,
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.AlterPolicyStmt):
        return [_record(
            OperationKind.ALTER_POLICY, ast_type,
            _qualified(stmt.table), evidence,
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.TransactionStmt):
        return [_record(
            OperationKind.TRANSACTION_CONTROL, ast_type,
            _enum_name(stmt.kind), evidence,
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.VacuumStmt):
        vacuum = bool(getattr(stmt, "is_vacuumcmd", False))
        kind = OperationKind.VACUUM if vacuum else OperationKind.ANALYZE
        flags = tuple(sorted(
            option.defname for option in (stmt.options or ())
            if getattr(option, "defname", None)
        ))
        return [_record(
            kind, ast_type, _vacuum_target(stmt), evidence,
            flags=flags,
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.LockStmt):
        records = []
        mode = _lock_mode_name(getattr(stmt, "mode", None))
        relations = [
            _qualified(node) for node in (stmt.relations or ())
            if getattr(node, "relname", None)
        ]

        flags = ("nowait",) if getattr(stmt, "nowait", False) else ()

        for index, target in enumerate(relations or [None]):
            extra = tuple(relations[:index] + relations[index + 1:])
            records.append(_record(
                OperationKind.LOCK_TABLE, ast_type, target, evidence,
                flags=tuple(sorted(flags + (
                    (mode,) if mode else ()
                ))),
                unknowns=(
                    ("lock_mode_unrecognized",) if mode is None else ()
                ),
                knowledge=(
                    KnowledgeLevel.PARTIAL if mode is None
                    else KnowledgeLevel.RECOGNIZED
                ),
                transaction=transaction, postgres_version=version,
                related=extra,
            ))

        return records

    if isinstance(stmt, ast.VariableSetStmt):
        return [_record(
            OperationKind.SET_CONFIG, ast_type,
            getattr(stmt, "name", None), evidence,
            flags=_variable_flags(stmt),
            transaction=transaction, postgres_version=version,
        )]

    if isinstance(stmt, ast.RefreshMatViewStmt):
        return [_record(
            OperationKind.REFRESH_MATERIALIZED_VIEW, ast_type,
            _qualified(stmt.relation), evidence,
            flags=("concurrent",) if getattr(stmt, "concurrent", False)
            else (),
            transaction=transaction, postgres_version=version,
        )]

    # Any other AST node: recognized as DDL if it is a known DDL type,
    # otherwise explicitly unrecognized. Neither claims an effect.
    if ast_type in _OTHER_DDL_TYPES:
        return [_record(
            OperationKind.OTHER_DDL, ast_type, _target_for(stmt), evidence,
            categories=(OperationCategory.UNKNOWN,),
            unknowns=("operation_not_modelled",),
            knowledge=KnowledgeLevel.PARTIAL,
            transaction=transaction, postgres_version=version,
        )]

    return [OperationRecord(
        kind=OperationKind.UNRECOGNIZED,
        categories=(OperationCategory.UNKNOWN,),
        ast_type=ast_type,
        target=_target_for(stmt),
        target_identity=_target_for(stmt),
        unknowns=("statement_type_not_recognized",),
        evidence=evidence,
        knowledge=KnowledgeLevel.UNRECOGNIZED,
        transaction=transaction,
        postgres_version=version,
    )]


def _classify_alter_table(stmt, ast_type, evidence, version, transaction):
    target = _target_for(stmt)
    unknowns = []

    if not _is_qualified(stmt.relation):
        unknowns.append("target_schema_not_stated")

    commands = stmt.cmds or ()

    if len(commands) > 1:
        unknowns.append("multi_action_alter")

    records = []

    for command in commands:
        subtype = _enum_name(command.subtype)

        if (
            subtype == "AT_ColumnDefault"
            and getattr(command, "def_", None) is None
        ):
            kind = OperationKind.DROP_DEFAULT
        else:
            kind = _ALTER_TABLE_SUBTYPES.get(subtype)

        if kind is None:
            records.append(OperationRecord(
                kind=OperationKind.OTHER_DDL,
                categories=(OperationCategory.STRUCTURAL,
                            OperationCategory.UNKNOWN),
                ast_type=ast_type,
                target=target,
                target_identity=target,
                unknowns=(*unknowns, "alter_action_not_modelled"),
                evidence=evidence,
                knowledge=KnowledgeLevel.PARTIAL,
                transaction=transaction,
                postgres_version=version,
            ))
            continue

        runtime_unknowns = list(unknowns)

        if kind == OperationKind.ALTER_COLUMN_TYPE:
            runtime_unknowns.append("conversion_not_verified")
            runtime_unknowns.append("table_rewrite_not_verified")

        if kind == OperationKind.SET_NOT_NULL:
            runtime_unknowns.append("existing_data_not_verified")

        if (
            kind == OperationKind.ADD_CONSTRAINT
            and _constraint_skips_validation(command)
        ):
            runtime_unknowns.append("not_valid_deferred_validation")

        if kind in (
            OperationKind.SET_DEFAULT,
            OperationKind.DROP_DEFAULT,
            OperationKind.ADD_COLUMN,
            OperationKind.DROP_COLUMN,
            OperationKind.ALTER_COLUMN_TYPE,
            OperationKind.SET_NOT_NULL,
            OperationKind.DROP_NOT_NULL,
        ) and getattr(command, "name", None):
            column = command.name
            target_label = f"{target}.{column}" if target else column
        else:
            target_label = target

        alter_flags, alter_related = _alter_constraint_details(
            command, kind
        )

        if kind == OperationKind.ADD_COLUMN:
            default_form = _add_column_default_form(command)

            if default_form is not None:
                alter_flags = (*alter_flags, "has_default")

                if default_form == "expression":
                    alter_flags = (*alter_flags, "default_expression")

        record = _record(
            kind, ast_type, target_label, evidence,
            unknowns=tuple(runtime_unknowns),
            knowledge=(
                KnowledgeLevel.PARTIAL
                if (runtime_unknowns or unknowns)
                else KnowledgeLevel.RECOGNIZED
            ),
            transaction=transaction, postgres_version=version,
            related=alter_related, flags=alter_flags,
        )

        if kind == OperationKind.ALTER_COLUMN_TYPE:
            record = _with_type_change(record, command)

        records.append(record)

    if not records:
        records.append(OperationRecord(
            kind=OperationKind.ALTER_TABLE,
            categories=(OperationCategory.STRUCTURAL,),
            ast_type=ast_type,
            target=target,
            target_identity=target,
            unknowns=("no_actions",),
            evidence=evidence,
            knowledge=KnowledgeLevel.PARTIAL,
            transaction=transaction,
            postgres_version=version,
        ))

    return records


def _classify_drop(stmt, ast_type, evidence, version, transaction):
    remove_type = _enum_name(stmt.removeType)
    concurrent = bool(getattr(stmt, "concurrent", False))
    targets = [
        _drop_target(parts) for parts in (stmt.objects or ())
    ]

    if remove_type == "OBJECT_INDEX":
        kind = OperationKind.DROP_INDEX
    elif remove_type == "OBJECT_TABLE":
        kind = OperationKind.DROP_TABLE
    elif remove_type == "OBJECT_POLICY":
        kind = OperationKind.DROP_POLICY
    else:
        kind = OperationKind.OTHER_DDL

    records = []

    for target in targets or [None]:
        unknowns = []

        if stmt.missing_ok:
            unknowns.append("if_exists_presence_unknown")

        if _behavior_restrict_or_cascade(stmt) == "cascade":
            unknowns.append("cascade_targets_unknown")

        if len(targets) > 1:
            unknowns.append("multiple_targets")

        if concurrent and kind == OperationKind.DROP_INDEX:
            unknowns.append("concurrent_requires_outside_transaction")

        if kind == OperationKind.DROP_POLICY:
            # A policy target is schema.table.policy; report the table.
            reported = _policy_table(target)
            categories = (OperationCategory.SECURITY,)
        elif kind == OperationKind.DROP_INDEX:
            reported = target
            categories = (
                OperationCategory.INDEX, OperationCategory.STRUCTURAL,
                OperationCategory.DESTRUCTIVE,
            )
        else:
            reported = target
            categories = definition_for(kind).categories

        records.append(_record(
            kind, ast_type, reported, evidence,
            categories=categories,
            unknowns=tuple(unknowns),
            knowledge=(
                KnowledgeLevel.PARTIAL if unknowns
                else KnowledgeLevel.RECOGNIZED
            ),
            flags=(("concurrent",)
                   if concurrent and kind == OperationKind.DROP_INDEX
                   else ()),
            transaction=transaction, postgres_version=version,
        ))

    if not targets:
        return [_record(
            OperationKind.OTHER_DDL, ast_type, None, evidence,
            categories=(OperationCategory.UNKNOWN,),
            unknowns=("drop_target_unresolved",),
            knowledge=KnowledgeLevel.PARTIAL,
            transaction=transaction, postgres_version=version,
        )]

    return records


def _classify_create_index(stmt, ast_type, evidence, version, transaction):
    unknowns = []

    if not _is_qualified(stmt.relation):
        unknowns.append("target_schema_not_stated")

    if bool(getattr(stmt, "concurrent", False)):
        unknowns.append("concurrent_requires_outside_transaction")

    if bool(getattr(stmt, "if_not_exists", False)):
        unknowns.append("if_not_exists_presence_unknown")

    return _record(
        OperationKind.CREATE_INDEX, ast_type,
        _qualified(stmt.relation), evidence,
        unknowns=tuple(unknowns),
        knowledge=(
            KnowledgeLevel.PARTIAL if unknowns
            else KnowledgeLevel.RECOGNIZED
        ),
        flags=("concurrent",) if getattr(stmt, "concurrent", False) else (),
        transaction=transaction, postgres_version=version,
    )


def _create_table_details(stmt):
    """Return ``(flags, related_targets)`` for a CREATE TABLE.

    A new table takes no pre-existing lock on itself, but a foreign key it
    declares references another table, which the documented behaviour locks
    as well. Only tables the parser actually named are reported.
    """

    flags = []
    related = []

    def inspect(constraint):
        if _enum_name(getattr(constraint, "contype", None)) != "CONSTR_FOREIGN":
            return

        referenced = getattr(constraint, "pktable", None)

        if referenced is not None and getattr(referenced, "relname", None):
            name = _qualified(referenced)

            if name and name not in related:
                related.append(name)

    for element in stmt.tableElts or ():
        if isinstance(element, ast.Constraint):
            inspect(element)
        elif isinstance(element, ast.ColumnDef):
            for constraint in element.constraints or ():
                inspect(constraint)

    return tuple(flags), tuple(related)


def _alter_constraint_details(command, kind):
    """Return ``(flags, related_targets)`` for one ALTER TABLE command.

    ``flags`` records declared statement modifiers (``not_valid`` for a
    constraint skipped at creation, ``constraint:<kind>`` for the declared
    constraint kind). ``related_targets`` names additional objects the
    parser reported, such as the referenced table of a foreign key. Nothing
    is invented.
    """

    flags = []
    related = []

    if kind == OperationKind.ADD_CONSTRAINT:
        constraint = getattr(command, "def_", None)

        if getattr(constraint, "skip_validation", False):
            flags.append("not_valid")

        contype = _enum_name(getattr(constraint, "contype", None))
        name = _CONSTRAINT_KIND_FLAGS.get(contype)

        if name is not None:
            flags.append(f"constraint:{name}")

        referenced = getattr(constraint, "pktable", None)

        if referenced is not None and getattr(referenced, "relname", None):
            name = _qualified(referenced)

            if name:
                related.append(name)

    return tuple(flags), tuple(related)


def _add_column_has_default(command):
    """True when an ADD COLUMN column definition declares a DEFAULT."""

    return _add_column_default_form(command) is not None


def _add_column_default_form(command):
    """Classify an ADD COLUMN DEFAULT as ``"literal"`` or ``"expression"``.

    Only a literal constant is provably immutable; a non-constant default
    can be volatile and is reported as ``"expression"``. ``None`` means the
    column definition declares no default at all.
    """

    coldef = getattr(command, "def_", None)

    if coldef is None:
        return None

    for constraint in (getattr(coldef, "constraints", None) or ()):
        if _enum_name(getattr(constraint, "contype", None)) != "CONSTR_DEFAULT":
            continue

        expression = getattr(constraint, "raw_expr", None)

        if isinstance(expression, ast.A_Const):
            return "literal"

        return "expression"

    return None


def _lock_mode_name(mode):
    """Map a ``LockStmt.mode`` integer to its documented name."""

    return _LOCK_MODE_VALUE_TO_NAME.get(mode)


_LOCK_MODE_VALUE_TO_NAME = {
    1: "ACCESS SHARE",
    2: "ROW SHARE",
    3: "ROW EXCLUSIVE",
    4: "SHARE UPDATE EXCLUSIVE",
    5: "SHARE",
    6: "SHARE ROW EXCLUSIVE",
    7: "EXCLUSIVE",
    8: "ACCESS EXCLUSIVE",
}

#: AST constraint contype -> stable flag suffix on ``OperationRecord.flags``.
_CONSTRAINT_KIND_FLAGS = {
    "CONSTR_PRIMARY": "primary_key",
    "CONSTR_FOREIGN": "foreign_key",
    "CONSTR_UNIQUE": "unique",
    "CONSTR_CHECK": "check",
    "CONSTR_NOTNULL": "not_null",
    "CONSTR_EXCLUSION": "exclusion",
}


def _variable_flags(stmt):
    """Declared flags for a SET/RESET statement."""

    kind = _enum_name(getattr(stmt, "kind", None))
    flags = []

    if kind == "VAR_RESET":
        flags.append("reset")
    elif kind == "VAR_RESET_ALL":
        flags.append("reset_all")

    if getattr(stmt, "is_local", False):
        flags.append("local")

    # A declared literal value, rendered as text; the expression itself is
    # never evaluated. Non-literal values are simply not recorded.
    for argument in (getattr(stmt, "args", None) or ()):
        literal = _literal_text(argument)

        if literal is not None:
            flags.append(f"value:{literal}")
            break

    return tuple(flags)


def _literal_text(node):
    from pglast import ast

    if isinstance(node, ast.A_Const):
        value = getattr(node, "val", None)

        if value is None:
            return None

        for attribute in ("sval", "ival", "fval", "boolval"):
            inner = getattr(value, attribute, None)

            if inner is not None:
                return str(inner)

    return None


def _with_type_change(record, command):
    """Attach the declared target type and USING presence to a record.

    The type is rendered with the shared type reference helper so Core 04
    compares exactly the type the parser saw. The USING expression is only
    *recorded* (its presence), never evaluated.
    """

    from dataclasses import replace

    from .ast_adapter import _type_reference

    coldef = getattr(command, "def_", None)
    type_ref = _type_reference(getattr(coldef, "typeName", None)) \
        if coldef is not None else None

    declared_type = None if type_ref is None else type_ref.label()

    using = getattr(coldef, "raw_default", None) is not None

    return replace(
        record,
        declared_type=declared_type,
        explicit_conversion=using,
    )


def _data_effects(where):
    """Potential effects for UPDATE/DELETE based on the WHERE clause."""

    if where is None:
        return (
            "data_changed",
            "affects_all_rows_declared",
            "potential_data_loss",
        )

    return ("data_changed", "conditional_on_expression")


def _data_unknowns(where):
    if where is None:
        return ("row_count_unknown",)

    return ("row_count_unknown", "predicate_not_evaluated")


def _constraint_skips_validation(command):
    constraint = getattr(command, "def_", None)

    return bool(getattr(constraint, "skip_validation", False))


def _has_param(params, name):
    for param in params or ():
        if getattr(param, "defname", None) == name:
            return True

    return False


def _behavior_restrict_or_cascade(stmt):
    name = _enum_name(stmt.behavior) or ""

    if "CASCADE" in name:
        return "cascade"

    return "restrict"


def _drop_target(parts):
    if not isinstance(parts, tuple):
        return None

    values = [
        part.sval if isinstance(part, ast.String) else None
        for part in parts
    ]

    if not values or any(value is None for value in values):
        return None

    return ".".join(values)


def _policy_table(target):
    """Reduce ``schema.table.policy`` to ``schema.table`` when possible."""

    if not target:
        return target

    parts = target.split(".")

    if len(parts) == 3:
        return ".".join(parts[:2])

    if len(parts) == 2:
        return parts[0]

    return target


def _reindex_target(stmt):
    relation = getattr(stmt, "relation", None)

    if relation is not None:
        return _qualified(relation)

    name = getattr(stmt, "name", None)

    return name if name else None


def _grant_target(stmt):
    objects = getattr(stmt, "objects", None) or ()

    for item in objects:
        node = getattr(item, "objname", None) or getattr(item, "obj", None)

        if isinstance(node, ast.RangeVar):
            return _qualified(node)

        if isinstance(node, tuple):
            values = [
                part.sval if isinstance(part, ast.String) else None
                for part in node
            ]

            if values and all(value for value in values):
                return ".".join(values)

    return None


def _vacuum_target(stmt):
    relations = getattr(stmt, "rels", None) or ()
    values = [
        _qualified(getattr(node, "relation", None))
        for node in relations
        if getattr(getattr(node, "relation", None), "relname", None)
    ]

    return values[0] if values else None


def transaction_before(kind_name, inside):
    """Return the declared context in effect *before* a transaction stmt.

    A BEGIN stays outside any already-declared block; nothing here asserts
    how an external runner wraps the file.
    """

    if kind_name in _BLOCK_OPEN:
        return (
            inside if inside is not None
            else TransactionContext.OUTSIDE_BLOCK
        )

    return inside if inside is not None else TransactionContext.UNKNOWN


def is_block_open(kind_name):
    return kind_name in _BLOCK_OPEN


def is_block_close(kind_name):
    return kind_name in _BLOCK_CLOSE


def is_transaction_kind(kind_name):
    return kind_name in _TRANSACTION_KINDS


def transaction_incompatible(record):
    """True only when the statement's own flags make it incompatible.

    This is a *declared* PostgreSQL restriction (for example ``VACUUM`` or a
    ``CONCURRENTLY`` form inside a transaction block), not a claim about a
    specific migration runner.
    """

    if record.kind == OperationKind.VACUUM:
        return True

    return any(
        "concurrent_requires_outside_transaction" in item
        for item in record.unknowns
    )


__all__ = [
    "classify_statement",
    "is_block_close",
    "is_block_open",
    "is_transaction_kind",
    "transaction_before",
    "transaction_incompatible",
]
