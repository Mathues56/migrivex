"""Conservative PostgreSQL AST adapter for security state."""

from collections import Counter
from dataclasses import dataclass


from ..source_location import SourceLocator
from .limits import ResourceBudget
from .model import Evidence
from .state import SecurityStateRegistry, StateStatus
from ..parser_backend import ast, ParseError, get_backend

MAX_PARSER_INPUT_BYTES = 2 * 1024 * 1024

#: Module-level parse seam, routed through the active backend. Kept as a
#: module attribute so callers/tests can substitute it without reaching into
#: the backend selection.
parse_sql = get_backend().parse

RLS_ACTIONS = {
    "AT_EnableRowSecurity": ("rls", True),
    "AT_DisableRowSecurity": ("rls", False),
    "AT_ForceRowSecurity": ("force", True),
    "AT_NoForceRowSecurity": ("force", False),
}


@dataclass(frozen=True, slots=True)
class AdapterReport:
    statements_seen: int
    statements_applied: int
    statements_unresolved: int
    statements_unsupported: int
    parse_failed: bool
    coverage_complete: bool
    reasons: tuple[str, ...]
    status_counts: tuple[tuple[str, int], ...]


class SecurityAstAdapter:
    """Interpret a bounded subset of historical declarations."""

    def __init__(self, registry=None):
        self.registry = (
            SecurityStateRegistry()
            if registry is None
            else registry
        )

        if not isinstance(
            self.registry, SecurityStateRegistry
        ):
            raise TypeError("SecurityStateRegistry required")

        self.budget = self.registry.budget
        self._stream_blocked = False

    @staticmethod
    def _relation(node):
        if not isinstance(node, ast.RangeVar):
            return None

        if getattr(node, "catalogname", None):
            return None

        if not node.schemaname or not node.relname:
            return None

        return node.schemaname, node.relname

    @staticmethod
    def _drop_relation(parts):
        if not isinstance(parts, tuple):
            return None

        if len(parts) != 2:
            return None

        if not all(
            isinstance(part, ast.String)
            for part in parts
        ):
            return None

        return parts[0].sval, parts[1].sval

    @staticmethod
    def _enum_name(value):
        return getattr(value, "name", None)

    def _dispatch(self, stmt, evidence):
        if isinstance(stmt, ast.CreateStmt):
            return self._create(stmt, evidence)

        if isinstance(stmt, ast.AlterTableStmt):
            return self._alter(stmt, evidence)

        if isinstance(stmt, ast.DropStmt):
            return self._drop(stmt, evidence)

        return StateStatus.UNSUPPORTED

    def _create(self, stmt, evidence):
        relation = self._relation(stmt.relation)

        if relation is None:
            return StateStatus.UNKNOWN

        if stmt.if_not_exists:
            return StateStatus.UNSUPPORTED

        if stmt.relation.relpersistence != "p":
            return StateStatus.UNSUPPORTED

        if stmt.inhRelations or stmt.partbound:
            return StateStatus.UNSUPPORTED

        if stmt.partspec or stmt.ofTypename:
            return StateStatus.UNSUPPORTED

        result = self.registry.create_table(
            *relation,
            evidence,
            initial_rls=False,
            initial_force=False,
        )

        return result.status

    def _alter(self, stmt, evidence):
        relation = self._relation(stmt.relation)

        if relation is None:
            return StateStatus.UNKNOWN

        if self._enum_name(stmt.objtype) != "OBJECT_TABLE":
            return StateStatus.UNSUPPORTED

        if stmt.missing_ok:
            return StateStatus.UNSUPPORTED

        commands = stmt.cmds or ()

        # Multi-action statements require atomic staging.
        # They are intentionally deferred.
        if len(commands) != 1:
            return StateStatus.UNSUPPORTED

        command = commands[0]

        action = RLS_ACTIONS.get(
            self._enum_name(command.subtype)
        )

        if action is None:
            return StateStatus.UNSUPPORTED

        mode, value = action

        if mode == "rls":
            result = self.registry.set_rls(
                *relation,
                value,
                evidence,
            )
        else:
            result = self.registry.set_force_rls(
                *relation,
                value,
                evidence,
            )

        return result.status

    def _drop(self, stmt, evidence):
        if self._enum_name(stmt.removeType) != "OBJECT_TABLE":
            return StateStatus.UNSUPPORTED

        if self._enum_name(stmt.behavior) != "DROP_RESTRICT":
            return StateStatus.UNSUPPORTED

        if stmt.missing_ok:
            return StateStatus.UNSUPPORTED

        objects = stmt.objects or ()

        # Multi-object drops need atomic state transitions.
        if len(objects) != 1:
            return StateStatus.UNSUPPORTED

        relation = self._drop_relation(objects[0])

        if relation is None:
            return StateStatus.UNKNOWN

        result = self.registry.drop_table(
            *relation,
            evidence,
        )

        return result.status

    def _report(self, counts, reasons, parse_failed=False):
        unresolved = sum(
            counts[status]
            for status in (
                StateStatus.UNKNOWN,
                StateStatus.AMBIGUOUS,
                StateStatus.CONFLICT,
                StateStatus.LIMIT_REACHED,
            )
        )

        reasons.update(
            self.budget.truncation_reasons
        )

        return AdapterReport(
            statements_seen=sum(counts.values()),
            statements_applied=counts[StateStatus.APPLIED],
            statements_unresolved=unresolved,
            statements_unsupported=counts[
                StateStatus.UNSUPPORTED
            ],
            parse_failed=parse_failed,
            coverage_complete=not reasons,
            reasons=tuple(sorted(reasons)),
            status_counts=tuple(
                sorted(
                    (str(status), count)
                    for status, count in counts.items()
                    if count
                )
            ),
        )

    def ingest(self, source, filename):
        if not isinstance(source, str):
            raise TypeError("SQL source must be text")

        if not isinstance(filename, str) or not filename:
            raise ValueError("Source filename required")

        counts = Counter()
        reasons = set()

        if self._stream_blocked:
            reasons.add("previous_stream_incomplete")
            return self._report(counts, reasons)

        if not self.budget.reserve("files"):
            self._stream_blocked = True
            return self._report(counts, reasons)

        # Reject oversized individual inputs before encoding.
        if len(source) > MAX_PARSER_INPUT_BYTES:
            reasons.add("parser_input_limit")
            self._stream_blocked = True
            return self._report(counts, reasons)

        # Cheap character bound before UTF-8 encoding.
        remaining = self.budget.remaining("bytes")

        if len(source) > remaining:
            self.budget.reserve("bytes", remaining + 1)
            self._stream_blocked = True
            return self._report(counts, reasons)

        try:
            size = len(source.encode("utf-8"))
        except UnicodeError:
            reasons.add("invalid_encoding")
            self._stream_blocked = True
            return self._report(counts, reasons)

        if size > MAX_PARSER_INPUT_BYTES:
            reasons.add("parser_input_limit")
            self._stream_blocked = True
            return self._report(counts, reasons)

        if not self.budget.reserve("bytes", size):
            self._stream_blocked = True
            return self._report(counts, reasons)

        try:
            statements = parse_sql(source)

            remaining_declarations = self.budget.remaining(
                "declarations"
            )

            if len(statements) > remaining_declarations:
                reasons.add("parser_declaration_limit")
                self._stream_blocked = True
                return self._report(counts, reasons)

            locator = SourceLocator(source)
        except ParseError:
            reasons.add("parse_error")
            self._stream_blocked = True
            return self._report(
                counts, reasons, parse_failed=True
            )

        # Do not replay a file containing transactions as
        # unconditional state changes.
        if any(
            isinstance(raw.stmt, ast.TransactionStmt)
            for raw in statements
        ):
            reasons.add("transaction_unsupported")
            self._stream_blocked = True
            return self._report(counts, reasons)

        for raw in statements:
            if self.budget.remaining("declarations") == 0:
                self.budget.reserve("declarations")
                reasons.add("declaration_processing_limit")
                break

            stmt = raw.stmt
            location = locator.for_statement(raw)

            evidence = Evidence(
                file=filename,
                line=location["line"],
                column=location["column"],
                offset=location["offset"],
                statement_type=type(stmt).__name__,
            )

            status = self._dispatch(stmt, evidence)
            counts[status] += 1

            if status != StateStatus.APPLIED:
                reasons.add(str(status))

                # Stop at the first unknown state transition.
                # Later declarations cannot be treated as
                # reliable after a missing historical change.
                break

        if reasons or not self.budget.complete:
            self._stream_blocked = True

        return self._report(counts, reasons)


def analyze_source(source, filename="fixture.sql", limits=None):
    registry = SecurityStateRegistry(
        ResourceBudget(limits)
    )

    adapter = SecurityAstAdapter(registry)
    report = adapter.ingest(source, filename)

    return registry, report
