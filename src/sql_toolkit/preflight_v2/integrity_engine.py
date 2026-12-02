"""Integrity Intelligence engine.

Reads the declared constraint and index history from the migration text (the
same Core 01 AST adapter and models), records it in the Core 05 registries,
and reports integrity findings for the candidate operations. It reuses the
Core 04 type comparison for foreign-key column counts/types and never reads
row data, physical index state or the live catalog.
"""

from pglast import ast, parse_sql
from pglast.parser import ParseError

from ..source_location import SourceLocator
from .ast_adapter import (
    MAX_PARSER_INPUT_BYTES,
    _enum_name,
)
from .constraint_registry import (
    ConstraintRegistry,
    IndexRegistry,
    IntegrityLimitReached,
)
from .integrity_catalog import get_rule
from .integrity_model import (
    ConstraintKind,
    ConstraintState,
    IndexState,
    IntegrityCoverage,
    IntegrityEvidence,
    IntegrityFinding,
    IntegrityKnowledge,
    IntegrityLimits,
    IntegrityReport,
    IntegrityV2Error,
    ValidationState,
)
from .limits import build_impact_budget
from .migration_state import MigrationStateOrchestrator
from .model import ObjectIdentity
from .operation_engine import _bomless
from .schema_state import column as schema_column
from .type_compatibility import parse_type

#: AST constraint contype -> our kind.
_CONSTRAINT_KINDS = {
    "CONSTR_PRIMARY": ConstraintKind.PRIMARY_KEY,
    "CONSTR_FOREIGN": ConstraintKind.FOREIGN_KEY,
    "CONSTR_UNIQUE": ConstraintKind.UNIQUE,
    "CONSTR_CHECK": ConstraintKind.CHECK,
    "CONSTR_NOTNULL": ConstraintKind.NOT_NULL,
    "CONSTR_EXCLUSION": ConstraintKind.EXCLUDE,
}


#: pglast foreign-key action codes -> documented SQL names.
_FK_ACTIONS = {
    "a": "NO ACTION",
    "r": "RESTRICT",
    "c": "CASCADE",
    "n": "SET NULL",
    "d": "SET DEFAULT",
}

#: pglast foreign-key match codes -> documented SQL names.
_FK_MATCH = {
    "s": "MATCH SIMPLE",
    "f": "MATCH FULL",
    "p": "MATCH PARTIAL",
}


def _fk_action(value):
    if value is None:
        return None

    return _FK_ACTIONS.get(str(value), str(value))


def _fk_match(value):
    if value is None:
        return None

    return _FK_MATCH.get(str(value), str(value))


def _candidate_evidence(operation):
    evidence = operation.evidence

    if evidence is None:
        return ()

    return (
        IntegrityEvidence(
            file=evidence.file,
            line=evidence.line,
            column=evidence.column,
            statement_kind=evidence.statement_type,
            origin="candidate",
        ),
    )


class IntegrityEngine:
    def __init__(self, limits=None):
        self.limits = IntegrityLimits() if limits is None else limits

        if not isinstance(self.limits, IntegrityLimits):
            raise TypeError("IntegrityLimits required")

    # -- public API -----------------------------------------------------

    def analyze(self, migrations, operations=None, *, impact=None):
        """Build declared integrity history, then analyze ``operations``.

        ``migrations`` is an ordered ``(filename, source)`` history (the
        state up to and including the candidate). ``operations`` is the Core
        02 report for that same text; findings are emitted per operation.
        """

        migrations = _normalize(migrations)
        budget = build_impact_budget(self.limits)

        constraints = ConstraintRegistry(budget)
        indexes = IndexRegistry(budget)

        reasons = set()

        # Map a statement's source location -> the constraints/indexes it
        # declared, so findings are scoped to the statement that actually
        # added them (Core 02 evidence carries the same file/line/column).
        by_statement = {}

        self._ingest(
            migrations, constraints, indexes, reasons, by_statement
        )

        # Core 01 declared structure (tables/columns/types) for foreign-key
        # target and type resolution. Read-only; the reconstruction is the
        # same one Core 01 exposes and never touches a database.
        try:
            state = MigrationStateOrchestrator().reconstruct(
                migrations
            ).historical_state
        except (ValueError, TypeError):
            # The structure could not be reconstructed; FK target and type
            # resolution degrade to unknown rather than being guessed.
            state = None
            reasons.add("structural_state_unknown")

        findings = []
        examined = 0

        # Several operations can share one statement (multi-action ALTER
        # TABLE). Assign each declared object to exactly one operation, by
        # matching the declared kind, so no finding is duplicated and none
        # is silently dropped.
        assigned = _assign_declarations(operations or (), by_statement)

        for operation in operations or ():

            if not budget.reserve("operations"):
                reasons.add("operations_limit")
                break

            examined += 1

            if not budget.reserve("work"):
                reasons.add("work_limit")
                break

            produced = _findings_for(
                operation, impact, budget, reasons, assigned,
                constraints, state,
            )

            findings.extend(produced)

        coverage = IntegrityCoverage(
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
            constraints_known=constraints.count,
            indexes_known=indexes.count,
        )

        return IntegrityReport(
            constraints=constraints.active_constraints,
            indexes=indexes.active_indexes,
            findings=tuple(findings),
            coverage=coverage,
            resources=budget.snapshot(),
            skipped_operations=max(0, len(operations or ()) - examined),
        )

    # -- ingestion ------------------------------------------------------

    def _ingest(self, migrations, constraints, indexes, reasons,
                by_statement=None):
        seen = set()

        for filename, source in migrations:

            if filename in seen:
                reasons.add("duplicate_migration_filename")
                return

            seen.add(filename)

            if not isinstance(source, str):
                reasons.add("invalid_source")
                return

            text = _bomless(source)

            if len(text) > MAX_PARSER_INPUT_BYTES:
                reasons.add("parser_input_limit")
                return

            try:
                statements = parse_sql(text)
            except ParseError:
                reasons.add("parse_error")
                return

            locator = SourceLocator(text)

            for raw in statements:
                if not self._ingest_statement(
                    raw, filename, locator, constraints, indexes, reasons,
                    by_statement,
                ):
                    return

    def _ingest_statement(self, raw, filename, locator, constraints,
                          indexes, reasons, by_statement=None):
        statement = raw.stmt

        if not isinstance(
            statement, (ast.CreateStmt, ast.AlterTableStmt, ast.IndexStmt,
                        ast.DropStmt, ast.RenameStmt)
        ):
            return True

        location = locator.for_statement(raw)
        evidence = IntegrityEvidence(
            file=filename,
            line=location["line"],
            column=location["column"],
            statement_kind=type(statement).__name__,
            origin="historical",
        )

        declared = []

        try:
            if isinstance(statement, ast.CreateStmt):
                self._create_table(statement, evidence, constraints,
                                   declared)

            elif isinstance(statement, ast.AlterTableStmt):
                self._alter_table(statement, evidence, constraints,
                                  declared)

            elif isinstance(statement, ast.IndexStmt):
                self._create_index(statement, evidence, indexes, declared)

            elif isinstance(statement, ast.DropStmt):
                self._drop(statement, evidence, constraints, indexes)

            elif isinstance(statement, ast.RenameStmt):
                # Table/constraint renames are not modelled; unchanged.
                pass

        except IntegrityLimitReached as limit:
            reasons.update(limit.reasons)
            return False
        except IntegrityV2Error:
            # A declaration we could not fold safely: mark coverage unknown.
            reasons.add("integrity_state_incomplete")
            return True

        if by_statement is not None and declared:
            by_statement.setdefault(_location_key(evidence), []).extend(
                declared
            )

        return True

    # -- statement handlers ---------------------------------------------

    def _create_table(self, statement, evidence, constraints, declared=None):
        relation = statement.relation

        if (
            not relation.schemaname
            or not relation.relname
            or getattr(relation, "catalogname", None)
        ):
            return

        schema, table = relation.schemaname, relation.relname

        for element in statement.tableElts or ():
            if isinstance(element, ast.ColumnDef):
                for column_constraint in element.constraints or ():
                    self._add_constraint(
                        column_constraint, schema, table,
                        (element.colname,), (), evidence, constraints,
                        declared,
                    )

            elif isinstance(element, ast.Constraint):
                columns = tuple(
                    key.sval for key in (element.keys or ())
                    if isinstance(key, ast.String)
                )
                self._add_constraint(
                    element, schema, table, columns, (), evidence,
                    constraints, declared,
                )

    def _alter_table(self, statement, evidence, constraints, declared=None):
        relation = statement.relation

        if not relation.schemaname or not relation.relname:
            return

        schema, table = relation.schemaname, relation.relname

        for command in statement.cmds or ():
            subtype = _enum_name(command.subtype)

            if subtype == "AT_AddConstraint":
                constraint = getattr(command, "def_", None)

                if constraint is not None:
                    self._add_constraint(
                        constraint, schema, table, (), (), evidence,
                        constraints, declared,
                    )

            elif subtype == "AT_DropConstraint" and command.name:
                constraints.drop(
                    schema, table, command.name, evidence
                )

            elif subtype == "AT_ValidateConstraint" and command.name:
                constraints.mark_validated(
                    schema, table, command.name, evidence
                )

    def _add_constraint(self, node, schema, table, columns, _unused,
                        evidence, constraints, declared=None):
        contype = _enum_name(getattr(node, "contype", None))
        kind = _CONSTRAINT_KINDS.get(contype)

        if kind is None:
            return

        if not columns:
            columns = tuple(
                key.sval for key in (getattr(node, "keys", None) or ())
                if isinstance(key, ast.String)
            )

        referenced_schema = None
        referenced_table = None
        referenced_columns = ()

        if kind == ConstraintKind.FOREIGN_KEY:
            fk = tuple(
                key.sval for key in (getattr(node, "fk_attrs", None) or ())
                if isinstance(key, ast.String)
            )
            columns = fk or columns

            referenced_columns = tuple(
                key.sval for key in (getattr(node, "pk_attrs", None) or ())
                if isinstance(key, ast.String)
            )

            pktable = getattr(node, "pktable", None)

            if pktable is not None and pktable.relname:
                referenced_schema = pktable.schemaname
                referenced_table = pktable.relname

        validation = (
            ValidationState.NOT_VALID
            if getattr(node, "skip_validation", False)
            else ValidationState.VALID
        )

        state = ConstraintState(
            kind=kind,
            schema=schema,
            table=table,
            name=getattr(node, "conname", None),
            columns=tuple(columns),
            referenced_schema=referenced_schema,
            referenced_table=referenced_table,
            referenced_columns=referenced_columns,
            validation=validation,
            deferrable=_bool_or_none(getattr(node, "deferrable", None)),
            initially_deferred=_bool_or_none(
                getattr(node, "initdeferred", None)
            ),
            match_type=_fk_match(getattr(node, "fk_matchtype", None)),
            on_delete=_fk_action(getattr(node, "fk_del_action", None)),
            on_update=_fk_action(getattr(node, "fk_upd_action", None)),
        )

        stored = constraints.add(state, evidence)

        if declared is not None:
            declared.append(stored)

        return stored

    def _create_index(self, statement, evidence, indexes, declared=None):
        relation = statement.relation

        if not relation.schemaname or not relation.relname:
            return

        if getattr(statement, "isconstraint", False):
            # A constraint-backed index is represented by the constraint;
            # do not duplicate it as a standalone index.
            return

        columns = []
        expression = False

        for element in statement.indexParams or ():
            name = getattr(element, "name", None)

            if name:
                columns.append(name)
            else:
                expression = True
                columns.append("<expression>")

        include = tuple(
            element.name for element in
            (statement.indexIncludingParams or ())
            if getattr(element, "name", None)
        )

        state = IndexState(
            schema=relation.schemaname,
            table=relation.relname,
            name=getattr(statement, "idxname", None),
            columns=tuple(columns),
            include_columns=include,
            method=getattr(statement, "accessMethod", None),
            unique=bool(getattr(statement, "unique", False)),
            partial=getattr(statement, "whereClause", None) is not None,
            expression=expression,
        )

        stored = indexes.add(state, evidence)

        if declared is not None:
            declared.append(stored)

        return stored

    def _drop(self, statement, evidence, constraints, indexes):
        remove_type = _enum_name(statement.removeType)

        if remove_type not in ("OBJECT_INDEX", "OBJECT_TABLE"):
            return

        missing_ok = getattr(statement, "missing_ok", False)

        for parts in statement.objects or ():
            values = [
                part.sval if isinstance(part, ast.String) else None
                for part in parts
            ]

            if any(value is None for value in values):
                continue

            if remove_type == "OBJECT_INDEX":
                schema, name = values[0], values[-1]

                try:
                    indexes.drop(schema, name, evidence)
                except IntegrityV2Error:
                    if not missing_ok:
                        raise

            else:
                # Dropping a table drops its constraints/indexes with it.
                schema, table = values[0], values[-1]
                self._drop_table_objects(
                    schema, table, constraints, indexes, evidence
                )

    def _drop_table_objects(self, schema, table, constraints, indexes,
                            evidence):
        for item in constraints.for_table(schema, table):
            constraints.drop_declared(item, evidence)

        for item in indexes.for_table(schema, table):
            indexes.drop_declared(item, evidence)


# ---------------------------------------------------------------------------
# findings
# ---------------------------------------------------------------------------

def _findings_for(operation, impact, budget, reasons, by_statement,
                  constraints=None, state=None):
    findings = []

    def add(rule_id, dimension, knowledge, message, conditions=(),
            limitations=()):
        if get_rule(rule_id) is None:
            raise IntegrityV2Error(f"Unknown rule: {rule_id}")

        if not budget.reserve_many(rules=1, findings=1):
            reasons.add("findings_limit")
            return

        findings.append(IntegrityFinding(
            rule_id=rule_id,
            dimension=dimension,
            knowledge=knowledge,
            operation_kind=str(operation.kind),
            target=operation.target,
            statement_index=_index_of(operation),
            message=message,
            conditions=tuple(conditions),
            limitations=tuple(limitations),
            evidence=_candidate_evidence(operation),
        ))

    kind = str(operation.kind)

    if kind == "ADD_CONSTRAINT":
        _add_constraint_findings(
            operation, by_statement, impact, add, constraints, state
        )

    elif kind == "CREATE_TABLE":
        # A table's inline constraints are declared by the same statement.
        declared = [
            item for item in _declared_for(operation, by_statement)
            if isinstance(item, ConstraintState)
        ]

        for item in declared:
            _constraint_findings(
                item, operation.flags, add, constraints, state
            )

        if not any(
            item.kind == ConstraintKind.PRIMARY_KEY for item in declared
        ):
            add(
                "INT-PK-MISSING", "constraint",
                IntegrityKnowledge.INCONCLUSIVE,
                "The created table declares no primary key.",
                ("no_primary_key_declared",),
                (
                    ("Absence in the analyzed history is not proof of "
                     "absence in a live database."),
                ),
            )

    elif kind == "VALIDATE_CONSTRAINT":
        add(
            "INT-VALIDATION-VALIDATED", "validation",
            IntegrityKnowledge.INFERRED,
            "Constraint validation is declared by VALIDATE CONSTRAINT.",
            ("validate_constraint",),
        )

    elif kind == "DROP_CONSTRAINT":
        add(
            "INT-STATE-INCOMPLETE", "state",
            IntegrityKnowledge.INCONCLUSIVE,
            "Constraint removal; prior integrity state is not re-verified.",
            ("drop_constraint",),
        )

    elif kind == "CREATE_INDEX":
        _index_findings(operation, by_statement, add)

    elif kind == "DROP_INDEX":
        add(
            "INT-INDEX-DROPPED", "index",
            IntegrityKnowledge.KNOWN,
            "Index removal changes the declared index set.",
            ("drop_index",),
        )

    return findings


def _assign_declarations(operations, by_statement):
    """Assign each declared object to exactly one operation.

    A single statement (e.g. a multi-action ``ALTER TABLE``) can yield
    several Core 02 operations. Matching declared constraints to operations
    by kind — and consuming each exactly once — keeps findings complete and
    duplicate-free without inventing an ordinal relationship.
    """

    if not by_statement:
        return {}

    groups = {}

    for operation in operations:
        evidence = operation.evidence

        if evidence is None:
            continue

        key = (evidence.file, evidence.line, evidence.column)
        groups.setdefault(key, []).append(operation)

    assigned = {}

    for key, ops in groups.items():
        remaining = list(by_statement.get(key, ()))

        if not remaining:
            continue

        for operation in ops:
            matched = [item for item in remaining
                       if _matches_operation(operation, item)]

            if operation.kind == "CREATE_TABLE":
                # One statement declares all inline constraints; they all
                # belong to this single operation.
                claimed = matched
            else:
                # One ADD/DROP/VALIDATE operation corresponds to one
                # declared object: claim exactly one, in declaration order.
                claimed = matched[:1]

            for item in claimed:
                remaining.remove(item)

            if claimed:
                assigned[id(operation)] = tuple(claimed)

        if remaining:
            # Anything the per-operation kind did not claim is attached to
            # the last operation of the statement rather than dropped.
            target = ops[-1]
            assigned[id(target)] = (
                assigned.get(id(target), ()) + tuple(remaining)
            )

    return assigned


def _operation_constraint_kind(operation):
    for flag in operation.flags:
        if flag.startswith("constraint:"):
            return flag.partition(":")[2]

    return None


def _matches_operation(operation, item):
    if isinstance(item, ConstraintState):
        wanted = _operation_constraint_kind(operation)

        if wanted is None:
            return True

        return str(item.kind.value).lower() == wanted

    if isinstance(item, IndexState):
        return operation.kind == "CREATE_INDEX"

    return False


def _declared_for(operation, assigned):
    """Objects declared by this operation's statement, already de-duplicated.

    ``assigned`` maps ``id(operation)`` to the declared objects consumed for
    that operation, so a multi-action statement never repeats a finding.
    """

    if not assigned:
        return ()

    return tuple(assigned.get(id(operation), ()))


def _add_constraint_findings(operation, by_statement, impact, add,
                             constraints=None, state=None):
    declared = [
        item for item in _declared_for(operation, by_statement)
        if isinstance(item, ConstraintState)
    ]

    if not declared:
        add(
            "INT-STATE-INCOMPLETE", "state",
            IntegrityKnowledge.UNKNOWN,
            "The added constraint could not be matched in declared history.",
            ("constraint_state_unknown",),
        )
    else:
        for item in declared:
            _constraint_findings(
                item, operation.flags, add, constraints, state
            )

    if impact is not None:
        _dependency_finding(operation, impact, add)


def _constraint_findings(item, flags, add, constraints=None, state=None):
    not_valid = "not_valid" in flags or (
        item.validation == ValidationState.NOT_VALID
    )

    if not_valid:
        if item.kind == ConstraintKind.FOREIGN_KEY:
            add(
                "INT-FK-NOT-VALID", "validation",
                IntegrityKnowledge.KNOWN,
                "Foreign key declared NOT VALID; existing rows remain "
                "unchecked until VALIDATE.",
                ("not_valid", "foreign_key"),
            )
        elif item.kind == ConstraintKind.CHECK:
            add(
                "INT-CHECK-NOT-VALID", "validation",
                IntegrityKnowledge.KNOWN,
                "Check constraint declared NOT VALID; existing rows remain "
                "unchecked until VALIDATE.",
                ("not_valid", "check"),
            )
        else:
            add(
                "INT-VALIDATION-DECLARED", "validation",
                IntegrityKnowledge.KNOWN,
                "Constraint is declared valid at creation.",
                ("declared_valid",),
            )
    else:
        add(
            "INT-VALIDATION-DECLARED", "validation",
            IntegrityKnowledge.KNOWN,
            "Constraint is declared valid at creation.",
            ("declared_valid",),
        )

    if item.name is None:
        add(
            "INT-STATE-UNNAMED", "state", IntegrityKnowledge.KNOWN,
            "Constraint has no declared name; PostgreSQL would generate one.",
            ("unnamed_constraint",),
            (
                ("The generated name is not invented here; the constraint "
                 "stays identified as unnamed for its table."),
            ),
        )

    if item.generation > 1:
        add(
            "INT-STATE-RECREATED", "state", IntegrityKnowledge.KNOWN,
            "Constraint was dropped and re-created (new generation).",
            ("recreated",),
        )

    if item.kind == ConstraintKind.PRIMARY_KEY:
        add(
            "INT-PK-DECLARED", "constraint", IntegrityKnowledge.KNOWN,
            "Primary key is declared.",
            ("primary_key",),
        )

    elif item.kind == ConstraintKind.UNIQUE:
        add(
            "INT-UNIQUE-DECLARED", "constraint", IntegrityKnowledge.KNOWN,
            "Unique constraint is declared.",
            ("unique",),
        )

    elif item.kind == ConstraintKind.CHECK:
        add(
            "INT-CHECK-DECLARED", "constraint", IntegrityKnowledge.KNOWN,
            "Check constraint is declared.",
            ("check",),
        )

    elif item.kind == ConstraintKind.NOT_NULL:
        add(
            "INT-NULL-DECLARED", "constraint", IntegrityKnowledge.KNOWN,
            "Not-null constraint is declared.",
            ("not_null",),
        )

    elif item.kind == ConstraintKind.FOREIGN_KEY:
        _foreign_key_findings(item, add, constraints, state)


def _foreign_key_findings(item, add, constraints=None, state=None):
    add(
        "INT-FK-DECLARED", "foreign_key", IntegrityKnowledge.KNOWN,
        "Foreign key is declared.",
        ("foreign_key",),
    )

    if item.referenced_table is None:
        add(
            "INT-FK-TARGET-UNKNOWN", "foreign_key",
            IntegrityKnowledge.UNKNOWN,
            "Referenced table is not stated in the declaration.",
            ("referenced_table_unknown",),
        )
        add(
            "INT-FK-TYPE-UNKNOWN", "foreign_key",
            IntegrityKnowledge.UNKNOWN,
            "Foreign-key column type compatibility is not verified.",
            ("types_not_compared",),
            (
                ("Equal column types are not by themselves sufficient; casts "
                 "are not modelled."),
            ),
        )
        return

    referenced_columns = item.referenced_columns

    # Whether the referenced table is present in the reconstructed history.
    target_table_known = _target_table_known(
        state, item.referenced_schema, item.referenced_table
    )

    if target_table_known is False:
        add(
            "INT-FK-TARGET-UNKNOWN", "foreign_key",
            IntegrityKnowledge.UNKNOWN,
            "The referenced table is not present in the analyzed history.",
            ("referenced_table_absent",),
            (
                ("The table may exist outside the analyzed migrations; "
                 "absence is not proof it does not exist."),
            ),
        )
    else:
        if not referenced_columns:
            resolved = _resolve_target_columns(
                constraints, item.referenced_schema, item.referenced_table
            )

            if resolved is None:
                add(
                    "INT-FK-TARGET-AMBIGUOUS", "foreign_key",
                    IntegrityKnowledge.INCONCLUSIVE,
                    "Referenced columns were omitted; no unambiguous key "
                    "was found in declared history.",
                    ("referenced_columns_omitted",),
                    (
                        ("PostgreSQL requires a unique or primary key on the "
                         "referenced columns; it is not assumed here."),
                    ),
                )
            else:
                add(
                    "INT-FK-TARGET-RESOLVED", "foreign_key",
                    IntegrityKnowledge.INFERRED,
                    "Referenced columns were omitted and resolve to the "
                    "target's declared primary key.",
                    ("referenced_columns_resolved", "primary_key_target"),
                    (
                        ("Only resolution against a declared primary key is "
                         "attempted; type compatibility is checked "
                         "separately."),
                    ),
                )
                referenced_columns = resolved

    if (
        referenced_columns
        and len(item.columns) != len(referenced_columns)
    ):
        add(
            "INT-FK-COLUMN-COUNT-MISMATCH", "foreign_key",
            IntegrityKnowledge.KNOWN,
            "Referencing and referenced column counts differ.",
            ("column_count_mismatch",),
        )

    type_status = _fk_type_status(
        state, item, referenced_columns, target_table_known
    )

    if type_status == "compatible":
        add(
            "INT-FK-TYPE-COMPATIBLE", "foreign_key",
            IntegrityKnowledge.INFERRED,
            "Referencing and referenced columns share a canonical declared "
            "type.",
            ("types_match",),
            (
                ("Declared-type equality only; casts and existing row values "
                 "are not verified."),
            ),
        )
    else:
        add(
            "INT-FK-TYPE-UNKNOWN", "foreign_key",
            IntegrityKnowledge.UNKNOWN,
            "Foreign-key column type compatibility is not verified.",
            ("types_not_compared",),
            (
                ("Equal column types are not by themselves sufficient; casts "
                 "are not modelled."),
            ),
        )


def _dependency_finding(operation, impact, add):
    index = _index_of(operation)

    for item in impact.impacts:
        if item.statement_index != index:
            continue

        if item.direct:
            add(
                "INT-DEPENDENCY-DECLARED", "dependency",
                IntegrityKnowledge.INFERRED,
                "Declared dependents reference the target.",
                ("direct_dependency",),
                ("A declared dependency is not a proven violation.",),
            )


def _index_findings(operation, by_statement, add):
    declared = [
        item for item in _declared_for(operation, by_statement)
        if isinstance(item, IndexState)
    ]

    if "concurrent" in operation.flags:
        add(
            "INT-INDEX-CONCURRENTLY", "index",
            IntegrityKnowledge.INFERRED,
            "Index is built CONCURRENTLY; its final validity is not "
            "observed.",
            ("concurrently",),
        )

    for item in declared:
        if item.unique:
            add(
                "INT-INDEX-UNIQUE", "index", IntegrityKnowledge.KNOWN,
                "A unique index is declared.",
                ("unique_index",),
                (
                    ("A unique index is not automatically a valid "
                     "foreign-key target; that depends on the referenced "
                     "constraint."),
                ),
            )

        if item.partial:
            add(
                "INT-INDEX-PARTIAL", "index", IntegrityKnowledge.KNOWN,
                "A partial index is declared.",
                ("partial_index",),
            )

        if item.expression:
            add(
                "INT-INDEX-EXPRESSION", "index", IntegrityKnowledge.KNOWN,
                "An expression index is declared.",
                ("expression_index",),
            )

        if item.include_columns:
            add(
                "INT-INDEX-INCLUDE", "index", IntegrityKnowledge.KNOWN,
                "The index declares INCLUDE columns.",
                ("include_columns",),
            )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _normalize(migrations):
    if migrations is None:
        return ()

    normalized = []

    for item in migrations:
        if not isinstance(item, tuple) or len(item) != 2:
            raise ValueError("Migrations must be (filename, source)")

        normalized.append(item)

    return tuple(normalized)


def _bool_or_none(value):
    if value is None:
        return None

    return bool(value)


def _target_table_known(state, schema, table):
    """Whether the referenced table is in reconstructed history.

    ``True`` present, ``False`` provably absent from the *analyzed* history
    (never from a live database), ``None`` when structure is unknown.
    """

    if state is None or schema is None or table is None:
        return None

    identity = ObjectIdentity(kind="table", schema=schema, name=table)

    return state.table(identity) is not None


def _resolve_target_columns(constraints, schema, table):
    """Resolve omitted referenced columns via an unambiguous primary key.

    Only a single declared primary key on the referenced table resolves the
    column list. Mixed case, absence, or ambiguity yields ``None`` — the
    model never assumes ``public`` nor guesses a key.
    """

    if constraints is None or schema is None or table is None:
        return None

    primary_key = constraints.primary_key_of(schema, table)

    if primary_key is None or not primary_key.columns:
        return None

    return tuple(primary_key.columns)


def _fk_type_status(state, item, referenced_columns, target_table_known):
    """Classify FK column type compatibility conservatively.

    Returns ``"compatible"`` only when every referencing/referenced column
    pair resolves to the same canonical declared type through the Core 04
    type parser. Anything unresolvable — an absent referenced table, a
    column whose type is not stated, a user-defined type — is ``"unknown"``;
    the model never assumes compatibility.
    """

    if state is None or target_table_known is not True:
        return "unknown"

    if item.referenced_schema is None:
        return "unknown"

    if not referenced_columns or len(item.columns) != len(referenced_columns):
        return "unknown"

    for local_name, target_name in zip(
        item.columns, referenced_columns, strict=True
    ):
        local = schema_column(state, item.schema, item.table, local_name)
        target = schema_column(
            state, item.referenced_schema, item.referenced_table, target_name
        )

        if local is None or local.type is None:
            return "unknown"

        if target is None or target.type is None:
            return "unknown"

        local_type = parse_type(local.type.label())
        target_type = parse_type(target.type.label())

        if not local_type.resolved or not target_type.resolved:
            return "unknown"

        if local_type.canonical != target_type.canonical:
            return "unknown"

    return "compatible"


def _location_key(evidence):
    return (evidence.file, evidence.line, evidence.column)


def _index_of(operation):
    evidence = operation.evidence

    return -1 if evidence is None else evidence.statement_index


__all__ = [
    "IntegrityEngine",
]
