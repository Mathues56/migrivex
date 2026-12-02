"""Conservative PostgreSQL AST adapter for structural state.

This adapter interprets a deliberately small, verifiable subset of DDL and
turns it into registry operations. It never guesses: an unqualified
identifier, an unstated schema, ``IF EXISTS``/``CASCADE``, multi-action
``ALTER``, transactions and any statement outside the supported set are
reported and, where they could change structural state, the affected
domain is marked unknown so the reconstruction is never reported whole.
"""

from dataclasses import dataclass

from pglast import ast, parse_sql
from pglast.parser import ParseError

from ..source_location import SourceLocator
from .model import (
    ColumnState,
    MigrationV2Error,
    ObjectIdentity,
    StructuralEvidence,
    SupportState,
    TypeReference,
)
from .transitions import StateLimitReached, _Registry

MAX_PARSER_INPUT_BYTES = 2 * 1024 * 1024

#: AlterTableCmd subtypes we interpret.
_ADD_COLUMN = "AT_AddColumn"
_DROP_COLUMN = "AT_DropColumn"
_ALTER_TYPE = "AT_AlterColumnType"
_SET_NOT_NULL = "AT_SetNotNull"
_DROP_NOT_NULL = "AT_DropNotNull"
_COLUMN_DEFAULT = "AT_ColumnDefault"

_SUPPORTED_SUBTYPES = frozenset({
    _ADD_COLUMN,
    _DROP_COLUMN,
    _ALTER_TYPE,
    _SET_NOT_NULL,
    _DROP_NOT_NULL,
    _COLUMN_DEFAULT,
})

#: Statement types that touch structural state but are not modelled yet.
#: Seeing one marks the ``constraints``/``indexes`` domains unknown.
_STRUCTURAL_CONSTRAINT_STMTS = (
    "AlterTableStmt",  # only ADD/DROP CONSTRAINT; handled per-command
    "IndexStmt",
    "CreateTrigStmt",
    "AlterEnumStmt",
    "CreateEnumStmt",
    "CreateDomainStmt",
    "CreateForeignTableStmt",
)


@dataclass(frozen=True, slots=True)
class AdapterReport:
    statements_seen: int
    statements_applied: int
    statements_unsupported: int
    statements_conflicting: int
    parse_failed: bool
    coverage_complete: bool
    reasons: tuple[str, ...]
    unknown_domains: tuple[str, ...]


def _enum_name(value):
    return getattr(value, "name", None)


def _is_quoted(identifier):
    """Sound approximation of a quoted identifier.

    PostgreSQL folds unquoted identifiers to lower case. Any upper-case
    character therefore could only survive because the identifier was
    quoted, so it is safe to treat such a name as case-sensitive.
    """

    return isinstance(identifier, str) and any(
        character.isupper() for character in identifier
    )


def _string_parts(nodes):
    return [
        node.sval
        for node in (nodes or ())
        if isinstance(node, ast.String)
    ]


def _type_reference(type_name):
    if not isinstance(type_name, ast.TypeName):
        return None

    names = tuple(_string_parts(type_name.names))

    if not names:
        return None

    modifiers = []

    for modifier in type_name.typmods or ():
        value = getattr(
            getattr(modifier, "val", None),
            "ival",
            None,
        )

        if value is None:
            # A non-literal type modifier cannot be represented exactly;
            # keep the type but stop claiming modifier-level completeness.
            modifiers.append("?")
        else:
            modifiers.append(str(value))

    bounds = []

    for bound in type_name.arrayBounds or ():
        ivalue = getattr(bound, "ival", None)
        bounds.append(-1 if ivalue is None else ivalue)

    return TypeReference(
        names=names,
        modifiers=tuple(modifiers),
        array_bounds=tuple(bounds),
    )


def _render_default(node):
    """Render a default expression as a compact, stable text form.

    This is a representation, not an evaluation: it is compared only to
    detect that the declared default changed.
    """

    if node is None:
        return None

    if isinstance(node, ast.A_Const):
        if getattr(node, "isnull", False):
            return "NULL"

        value = getattr(node, "val", None)

        if value is None:
            return "NULL"

        for attribute in ("sval", "ival", "fval", "boolval"):
            inner = getattr(value, attribute, None)

            if inner is not None:
                return str(inner)

        return str(value)

    if isinstance(node, ast.FuncCall):
        return "function_call"

    if isinstance(node, ast.TypeCast):
        return "type_cast"

    return type(node).__name__


def _column_state(coldef):
    not_null = None
    default = None
    constraint_coverage = SupportState.SUPPORTED
    named_constraints = False

    for constraint in coldef.constraints or ():

        contype = _enum_name(constraint.contype)

        if contype == "CONSTR_NOTNULL":
            not_null = True

        elif contype == "CONSTR_DEFAULT":
            default = _render_default(
                getattr(constraint, "raw_expr", None)
            )

        elif contype in (
            "CONSTR_PRIMARY",
            "CONSTR_UNIQUE",
            "CONSTR_FOREIGN",
            "CONSTR_CHECK",
            "CONSTR_EXCLUSION",
        ):
            # Column constraints are recorded as a coverage limitation;
            # their semantics belong to the future integrity core.
            constraint_coverage = SupportState.PARTIAL
            named_constraints = True

        elif contype is None:
            constraint_coverage = SupportState.PARTIAL

    return ColumnState(
        name=coldef.colname,
        type=_type_reference(coldef.typeName),
        not_null=not_null,
        default=default,
        constraint_coverage=(
            SupportState.PARTIAL
            if named_constraints else constraint_coverage
        ),
    ), named_constraints


class MigrationAstAdapter:
    """Interpret supported declarations from one SQL source at a time."""

    def __init__(self, registry=None):
        self.registry = _Registry() if registry is None else registry

        if not isinstance(self.registry, _Registry):
            raise TypeError("_Registry required")

        self.budget = self.registry.budget
        self._stream_blocked = False
        self._reasons = set()
        self._unknown_domains = set()

    # -- entry point ----------------------------------------------------

    def ingest(self, source, filename):
        if not isinstance(source, str):
            raise TypeError("SQL source must be text")

        if not isinstance(filename, str) or not filename:
            raise ValueError("Source filename required")

        # pglast rejects a leading U+FEFF as a syntax error. Decoding with
        # ``utf-8-sig`` upstream strips it; strip it defensively here too
        # so a caller that already holds a decoded string is handled the
        # same way.
        if source.startswith("﻿"):
            source = source[1:]

        reasons = set()

        if self._stream_blocked:
            reasons.add("previous_stream_incomplete")
            return self._report(0, 0, 0, 0, False, reasons)

        if not self.budget.reserve("files"):
            self._stream_blocked = True
            reasons.add("file_limit")
            return self._report(0, 0, 0, 0, False, reasons)

        if len(source) > MAX_PARSER_INPUT_BYTES:
            self._stream_blocked = True
            reasons.add("parser_input_limit")
            return self._report(0, 0, 0, 0, False, reasons)

        remaining = self.budget.remaining("bytes")

        if len(source) > remaining:
            self.budget.reserve("bytes", remaining + 1)
            self._stream_blocked = True
            reasons.add("byte_limit")
            return self._report(0, 0, 0, 0, False, reasons)

        try:
            size = len(source.encode("utf-8"))
        except UnicodeError:
            self._stream_blocked = True
            reasons.add("invalid_encoding")
            return self._report(0, 0, 0, 0, False, reasons)

        if size > MAX_PARSER_INPUT_BYTES:
            self._stream_blocked = True
            reasons.add("parser_input_limit")
            return self._report(0, 0, 0, 0, False, reasons)

        if not self.budget.reserve("bytes", size):
            self._stream_blocked = True
            reasons.add("byte_limit")
            return self._report(0, 0, 0, 0, False, reasons)

        try:
            statements = parse_sql(source)
            locator = SourceLocator(source)
        except ParseError:
            self._stream_blocked = True
            reasons.add("parse_error")
            return self._report(0, 0, 0, 0, True, reasons)

        seen = 0
        applied = 0
        unsupported = 0
        conflicting = 0

        for raw in statements:
            seen += 1

            # One declaration of structural work per statement. Reserved
            # atomically alongside evidence; a failure applies nothing.
            # Report the reason for whichever resource actually ran out, so
            # ``declaration_limit`` is never used as a stand-in for the work
            # budget (and vice versa).
            if not self.budget.reserve_many(declarations=1, work=1):
                self._stream_blocked = True

                if self.budget.remaining("declarations") < 1:
                    reasons.add("declaration_limit")
                else:
                    reasons.add("work_limit")

                break

            location = locator.for_statement(raw)

            evidence = StructuralEvidence(
                file=filename,
                line=location["line"],
                column=location["column"],
                offset=location["offset"],
                statement_type=type(raw.stmt).__name__,
            )

            outcome = self._dispatch(raw.stmt, evidence)

            if outcome == "applied":
                applied += 1
            elif outcome == "conflict":
                conflicting += 1
            else:
                unsupported += 1

        reasons.update(self._reasons)

        complete = not reasons and not self._unknown_domains

        if self._stream_blocked:
            complete = False

        return self._report(
            seen, applied, unsupported, conflicting, False,
            reasons, complete=complete,
        )

    # -- dispatch -------------------------------------------------------

    def _dispatch(self, stmt, evidence):
        if isinstance(stmt, ast.CreateSchemaStmt):
            return self._create_schema(stmt, evidence)

        if isinstance(stmt, ast.CreateStmt):
            return self._create_table(stmt, evidence)

        if isinstance(stmt, ast.AlterTableStmt):
            return self._alter_table(stmt, evidence)

        if isinstance(stmt, ast.RenameStmt):
            return self._rename(stmt, evidence)

        if isinstance(stmt, ast.DropStmt):
            return self._drop(stmt, evidence)

        # Anything else is outside this core. If it can plausibly change
        # structural state, the relevant domains become unknown.
        self._mark_unmodelled(stmt)

        return "unsupported"

    def _mark_unmodelled(self, stmt):
        name = type(stmt).__name__

        if name in _STRUCTURAL_CONSTRAINT_STMTS:
            self._unknown_domains.add("constraints")
            self._unknown_domains.add("indexes")

        elif name in ("TransactionStmt",):
            self._unknown_domains.add("transactions")
            self._reasons.add("transaction_unsupported")

    # -- statements -----------------------------------------------------

    def _create_schema(self, stmt, evidence):
        if not stmt.schemaname:
            self._unknown_domains.add("schemas")
            return "unsupported"

        try:
            self.registry.create_schema(stmt.schemaname, evidence)
        except StateLimitReached as limit:
            self._reasons.update(limit.reasons)
            self._stream_blocked = True
            return "unsupported"
        except MigrationV2Error:
            return "conflict"

        return "applied"

    def _create_table(self, stmt, evidence):
        relation = stmt.relation

        if getattr(relation, "catalogname", None):
            self._unknown_domains.add("tables")
            return "unsupported"

        if stmt.if_not_exists:
            # Presence is unknown; a later CREATE cannot be folded safely.
            self._unknown_domains.add("tables")
            return "unsupported"

        if (
            getattr(relation, "relpersistence", "p") != "p"
            or getattr(stmt, "inhRelations", None)
            or getattr(stmt, "partbound", None)
            or getattr(stmt, "partspec", None)
            or getattr(stmt, "ofTypename", None)
        ):
            self._unknown_domains.add("tables")
            return "unsupported"

        if not relation.relname:
            self._unknown_domains.add("tables")
            return "unsupported"

        if relation.schemaname is None:
            # The schema is not stated here. Adopting ``public`` would
            # invent state, so the table domain is no longer reliable.
            self._unknown_domains.add("tables")
            return "unsupported"

        columns = []
        constraint_partial = False

        for element in stmt.tableElts or ():

            if isinstance(element, ast.ColumnDef):
                column, partial = _column_state(element)
                columns.append(column)

                if partial:
                    constraint_partial = True

            elif isinstance(element, ast.Constraint):
                constraint_partial = True

        identity = ObjectIdentity(
            kind="table",
            schema=relation.schemaname,
            name=relation.relname,
            quoted=_is_quoted(relation.schemaname)
            or _is_quoted(relation.relname),
        )

        try:
            self.registry.create_table(identity, columns, evidence)
        except StateLimitReached as limit:
            self._reasons.update(limit.reasons)
            self._stream_blocked = True
            return "unsupported"
        except MigrationV2Error:
            return "conflict"

        if constraint_partial:
            self._unknown_domains.add("constraints")

        return "applied"

    def _alter_table(self, stmt, evidence):
        relation = stmt.relation

        if (
            getattr(relation, "catalogname", None)
            or relation.schemaname is None
            or not relation.relname
        ):
            self._unknown_domains.add("tables")
            return "unsupported"

        if getattr(stmt, "objtype", None) is not None and (
            _enum_name(stmt.objtype) != "OBJECT_TABLE"
        ):
            self._unknown_domains.add("tables")
            return "unsupported"

        commands = stmt.cmds or ()

        if len(commands) != 1:
            # Multi-action ALTER is applied atomically or not at all; do not
            # guess a partial order.
            self._unknown_domains.add("tables")
            return "unsupported"

        command = commands[0]
        subtype = _enum_name(command.subtype)

        if subtype not in _SUPPORTED_SUBTYPES:
            if subtype in ("AT_AddConstraint", "AT_DropConstraint"):
                self._unknown_domains.add("constraints")
            else:
                self._unknown_domains.add("tables")
            return "unsupported"

        identity = ObjectIdentity(
            kind="table",
            schema=relation.schemaname,
            name=relation.relname,
        )

        try:
            return self._apply_alter(command, subtype, identity, evidence)
        except StateLimitReached as limit:
            self._reasons.update(limit.reasons)
            self._stream_blocked = True
            return "unsupported"
        except MigrationV2Error:
            return "conflict"

    def _apply_alter(self, command, subtype, identity, evidence):
        if subtype == _ADD_COLUMN:
            coldef = getattr(command, "def_", None)

            if not isinstance(coldef, ast.ColumnDef):
                self._unknown_domains.add("tables")
                return "unsupported"

            column, partial = _column_state(coldef)
            self.registry.add_column(identity, column, evidence)

            if partial:
                self._unknown_domains.add("constraints")

            return "applied"

        name = command.name

        if not name:
            self._unknown_domains.add("tables")
            return "unsupported"

        if subtype == _DROP_COLUMN:
            self.registry.drop_column(identity, name, evidence)
            return "applied"

        if subtype == _ALTER_TYPE:
            coldef = getattr(command, "def_", None)
            type_ref = _type_reference(
                getattr(coldef, "typeName", None)
            )

            if type_ref is None:
                self._unknown_domains.add("tables")
                return "unsupported"

            self.registry.alter_column_type(
                identity, name, type_ref, evidence
            )
            return "applied"

        if subtype == _SET_NOT_NULL:
            self.registry.set_not_null(identity, name, evidence)
            return "applied"

        if subtype == _DROP_NOT_NULL:
            self.registry.drop_not_null(identity, name, evidence)
            return "applied"

        if subtype == _COLUMN_DEFAULT:
            expression = _render_default(
                getattr(command, "def_", None)
            )

            if expression is None:
                self.registry.drop_default(identity, name, evidence)
            else:
                self.registry.set_default(
                    identity, name, expression, evidence
                )

            return "applied"

        self._unknown_domains.add("tables")
        return "unsupported"

    def _rename(self, stmt, evidence):
        if _enum_name(stmt.renameType) != "OBJECT_COLUMN":
            self._unknown_domains.add("tables")
            return "unsupported"

        relation = stmt.relation

        if (
            relation is None
            or getattr(relation, "catalogname", None)
            or relation.schemaname is None
            or not relation.relname
            or not stmt.subname
            or not stmt.newname
        ):
            self._unknown_domains.add("tables")
            return "unsupported"

        identity = ObjectIdentity(
            kind="table",
            schema=relation.schemaname,
            name=relation.relname,
        )

        try:
            self.registry.rename_column(
                identity, stmt.subname, stmt.newname, evidence
            )
        except StateLimitReached as limit:
            self._reasons.update(limit.reasons)
            self._stream_blocked = True
            return "unsupported"
        except MigrationV2Error:
            return "conflict"

        return "applied"

    def _drop(self, stmt, evidence):
        if _enum_name(stmt.removeType) != "OBJECT_TABLE":
            self._unknown_domains.add("tables")
            return "unsupported"

        if stmt.missing_ok:
            self._unknown_domains.add("tables")
            return "unsupported"

        if _enum_name(stmt.behavior) != "DROP_RESTRICT":
            self._unknown_domains.add("tables")
            return "unsupported"

        objects = stmt.objects or ()

        if len(objects) != 1:
            self._unknown_domains.add("tables")
            return "unsupported"

        parts = objects[0]

        if not isinstance(parts, tuple) or len(parts) != 2:
            self._unknown_domains.add("tables")
            return "unsupported"

        schema, name = [
            part.sval if isinstance(part, ast.String) else None
            for part in parts
        ]

        if not schema or not name:
            self._unknown_domains.add("tables")
            return "unsupported"

        identity = ObjectIdentity(kind="table", schema=schema, name=name)

        try:
            self.registry.drop_table(identity, evidence)
        except StateLimitReached as limit:
            self._reasons.update(limit.reasons)
            self._stream_blocked = True
            return "unsupported"
        except MigrationV2Error:
            return "conflict"

        return "applied"

    # -- reporting ------------------------------------------------------

    def _report(self, seen, applied, unsupported, conflicting, parse_failed,
                reasons, complete=False):
        merged = set(reasons)
        merged.update(self.budget.truncation_reasons)

        return AdapterReport(
            statements_seen=seen,
            statements_applied=applied,
            statements_unsupported=unsupported,
            statements_conflicting=conflicting,
            parse_failed=parse_failed,
            coverage_complete=complete and not merged,
            reasons=tuple(sorted(merged)),
            unknown_domains=tuple(sorted(self._unknown_domains)),
        )


__all__ = [
    "MAX_PARSER_INPUT_BYTES",
    "AdapterReport",
    "MigrationAstAdapter",
]
