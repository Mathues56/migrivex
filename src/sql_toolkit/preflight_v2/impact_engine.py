"""Impact Analysis engine for a candidate migration.

Given a historical Dependency Graph V2 and the operations of a candidate
migration, this engine correlates each operation target with a graph node
and reports the declared dependents that could be affected. It never
asserts that a dependent will break, never invents edges, and never treats a
table-level reference as a proven column-level dependency.

The historical graph is read-only; the candidate is never folded into it.
Incremental graph updates are out of scope and reported as a limitation.
"""

import itertools

from .impact_adapter import GraphAdapter
from .impact_model import (
    ImpactCoverage,
    ImpactEvidence,
    ImpactKind,
    ImpactKnowledge,
    ImpactLevel,
    ImpactLimits,
    ImpactPath,
    ImpactRelationship,
    ImpactReport,
    OperationImpact,
)
from .impact_rules import CREATE_KINDS, intent_for, parse_target
from .limits import build_impact_budget
from .operation_model import OperationKind

#: Operation kinds whose effects land on a table/column a graph node can
#: represent. Everything else is skipped with explicit coverage.
_IMPACTFUL = frozenset({
    OperationKind.DROP_TABLE,
    OperationKind.ALTER_TABLE,
    OperationKind.TRUNCATE,
    OperationKind.RENAME_OBJECT,
    OperationKind.DROP_COLUMN,
    OperationKind.RENAME_COLUMN,
    OperationKind.ALTER_COLUMN_TYPE,
    OperationKind.ADD_COLUMN,
    OperationKind.SET_NOT_NULL,
    OperationKind.DROP_NOT_NULL,
    OperationKind.SET_DEFAULT,
    OperationKind.DROP_DEFAULT,
    OperationKind.ADD_CONSTRAINT,
    OperationKind.DROP_CONSTRAINT,
    OperationKind.VALIDATE_CONSTRAINT,
    OperationKind.CREATE_INDEX,
    OperationKind.DROP_INDEX,
    OperationKind.REINDEX,
})


class ImpactEngine:
    """Investigate the declared impact of candidate operations."""

    def __init__(self, limits=None):
        self.limits = ImpactLimits() if limits is None else limits

        if not isinstance(self.limits, ImpactLimits):
            raise TypeError("ImpactLimits required")

    def analyze(self, graph, operations, limits=None):
        """Investigate ``operations`` against ``graph``.

        ``operations`` is the ``OperationReport.operations`` from Core 02.
        One shared budget spans every operation.
        """

        adapter = GraphAdapter(graph)
        budget = build_impact_budget(self.limits if limits is None
                                     else limits)

        impacts = []
        reasons = set()
        skipped = 0

        for operation in operations:

            if not budget.reserve("operations"):
                reasons.add("operations_limit")
                break

            if operation.kind not in _IMPACTFUL:
                if operation.kind in CREATE_KINDS:
                    # Objects created by the candidate have no historical
                    # dependents yet; this is known, not unknown.
                    continue

                skipped += 1
                continue

            intent = intent_for(operation.kind)

            if intent is None:
                skipped += 1
                continue

            impact, stop = self._investigate(
                adapter, budget, operation, intent, reasons
            )

            if impact is not None:
                impacts.append(impact)

            if stop:
                break

        coverage = ImpactCoverage(
            complete=not reasons,
            reasons=tuple(sorted(reasons)),
            truncated=bool(reasons),
            examined_edges=budget.used.get("edges", 0),
            examined_nodes=budget.used.get("nodes", 0),
        )

        return ImpactReport(
            impacts=tuple(impacts),
            coverage=coverage,
            reasons=tuple(sorted(reasons)),
            resources=budget.snapshot(),
            skipped_operations=skipped,
        )

    # -- one operation --------------------------------------------------

    def _investigate(self, adapter, budget, operation, intent, reasons):
        cascade = _cascade_from(operation)
        restrict = _restrict_from(operation)

        schema, table, column = parse_target(operation.target, intent.level)

        base = OperationImpact(
            operation_kind=str(operation.kind),
            target=operation.target,
            statement_index=_statement_index(operation),
            impact_kind=ImpactKind.NO_KNOWN_DEPENDENTS,
            knowledge=ImpactKnowledge.UNKNOWN,
            resolved=False,
            cascade=cascade,
            restrict=restrict,
        )

        if schema is None:
            # The schema was not stated; relating the target to a graph node
            # would be an invention. Report inconclusive coverage.
            return _with(
                base,
                impact_kind=ImpactKind.UNKNOWN_IMPACT,
                knowledge=ImpactKnowledge.INCONCLUSIVE,
                unknowns=("target_schema_not_stated",),
                coverage=_coverage(False, ("target_schema_not_stated",)),
            ), budget.remaining("operations") < 1

        if intent.level == ImpactLevel.COLUMN:
            return self._investigate_column(
                adapter, budget, operation, base, schema, table, column,
                intent, reasons,
            )

        return self._investigate_table(
            adapter, budget, operation, base, schema, table, intent, reasons,
        )

    def _investigate_table(self, adapter, budget, operation, base,
                           schema, table, intent, reasons):
        node = adapter.resolve_table(schema, table)

        if node is None:
            # The target is not a uniquely known table in the graph.
            if adapter.resolve_relation(schema, table) is not None:
                # It exists but is not a table (e.g. a view); treat as
                # table-level potential impact on that relation.
                node = adapter.resolve_relation(schema, table)

            if node is None:
                return _with(
                    base,
                    impact_kind=ImpactKind.UNKNOWN_IMPACT,
                    knowledge=ImpactKnowledge.UNKNOWN,
                    unknowns=("target_not_in_graph",),
                    coverage=_coverage(False, ("target_not_in_graph",)),
                ), False

        if not self._reserve(budget, nodes=1):
            reasons.add("nodes_limit")
            return None, True

        max_edges = min(self.limits.max_edges, budget.remaining("edges"))

        dependents, examined = adapter.direct_dependents(
            node, max_edges=max_edges
        )
        budget.reserve("edges", examined)
        budget.reserve("work", examined)

        truncated = examined >= max_edges and (
            budget.remaining("edges") <= 0
        )

        direct = _relationships(dependents, ImpactLevel.TABLE, budget)

        # Transitive dependents and paths come from the graph's own bounded
        # walk (public API), sharing the same edge budget.
        transitive, paths, walk_reasons = self._transitive(
            adapter, budget, node, direct
        )

        # Propagate the walk's own reasons (``depth_limit``, ``node_limit``,
        # ``edge_limit``) instead of collapsing them all into one label.
        for reason in walk_reasons:
            reasons.add(reason)

        if walk_reasons:
            truncated = True

        impact_kind = (
            ImpactKind.DIRECT_DEPENDENCY if direct
            else ImpactKind.TRANSITIVE_DEPENDENCY if transitive
            else ImpactKind.NO_KNOWN_DEPENDENTS
        )

        if truncated:
            reasons.add("edge_limit")

        return _with(
            base,
            impact_kind=impact_kind,
            knowledge=(
                ImpactKnowledge.KNOWN if (direct or transitive)
                else ImpactKnowledge.INFERRED
            ),
            resolved=True,
            direct=direct,
            transitive=transitive,
            paths=paths,
            unknowns=(
                ("dependents_may_be_truncated",) if truncated else ()
            ),
            coverage=_coverage(not truncated, ("edge_limit",)
                               if truncated else ()),
        ), False

    def _investigate_column(self, adapter, budget, operation, base,
                            schema, table, column, intent, reasons):
        table_node = adapter.resolve_table(schema, table)

        if table_node is None:
            return _with(
                base,
                impact_kind=ImpactKind.UNKNOWN_IMPACT,
                knowledge=ImpactKnowledge.UNKNOWN,
                unknowns=("target_table_not_in_graph",),
                coverage=_coverage(False, ("target_table_not_in_graph",)),
            ), False

        if not self._reserve(budget, nodes=1):
            reasons.add("nodes_limit")
            return None, True

        column_node = adapter.resolve_column(schema, table, column) \
            if column else None

        direct = []
        unknowns = []
        truncated = False

        if column_node is not None:
            max_edges = min(
                self.limits.max_edges, budget.remaining("edges")
            )
            column_edges, examined = adapter.dependent_of_column(
                column_node, max_edges=max_edges
            )
            budget.reserve("edges", examined)
            budget.reserve("work", examined)

            direct = _relationships(
                column_edges, ImpactLevel.COLUMN, budget
            )
            truncated = examined >= max_edges and (
                budget.remaining("edges") <= 0
            )

            if truncated:
                reasons.add("edge_limit")
        else:
            unknowns.append("column_node_not_in_graph")

        # Table-level dependents are potential impact at table level only;
        # they must never be promoted to column-level. An index built on a
        # different column is not a dependent of *this* column, so only
        # relations that can touch any column (views, foreign keys,
        # constraints, policies) are carried as table-level candidates.
        max_edges = min(self.limits.max_edges, budget.remaining("edges"))
        table_edges, examined = adapter.direct_dependents(
            table_node, max_edges=max_edges
        )
        budget.reserve("edges", examined)
        budget.reserve("work", examined)

        table_level = _relationships(
            [
                (dependent, edge)
                for dependent, edge in table_edges
                if edge.relation in _COLUMN_RELEVANT_RELATIONS
            ],
            ImpactLevel.TABLE,
            budget,
        )

        if examined >= max_edges and budget.remaining("edges") <= 0:
            truncated = True
            reasons.add("edge_limit")

        if direct:
            impact_kind = ImpactKind.DIRECT_DEPENDENCY
            knowledge = ImpactKnowledge.KNOWN
        elif table_level:
            # A view/index references the table but column precision is not
            # provable from the graph; report table-level potential impact.
            impact_kind = ImpactKind.POTENTIAL_STRUCTURAL_IMPACT
            knowledge = ImpactKnowledge.INFERRED
            if column_node is None:
                unknowns.append("column_level_precision_unavailable")
        else:
            impact_kind = ImpactKind.NO_KNOWN_DEPENDENTS
            knowledge = ImpactKnowledge.INFERRED

        return _with(
            base,
            impact_kind=impact_kind,
            knowledge=knowledge,
            resolved=True,
            direct=direct,
            unknowns=tuple(unknowns) + (
                ("dependents_may_be_truncated",) if truncated else ()
            ),
            coverage=_coverage(
                not truncated and not unknowns,
                tuple(["edge_limit"] if truncated else []) + tuple(unknowns),
            ),
            # Table-level dependents are carried as transitive/potential.
            transitive=table_level,
        ), False

    def _reserve(self, budget, **amounts):
        return budget.reserve_many(**amounts)

    def _transitive(self, adapter, budget, node, direct):
        """Return ``(transitive_relationships, paths, truncated)``.

        Uses the graph's bounded walk so cycles and depth are handled by
        Motor 02. Nodes already reported as direct dependents are not
        duplicated into the transitive set.
        """

        from ..dependency_graph_v2 import DEFAULT_LIMITS, bounded_walk

        path_limit = min(
            DEFAULT_LIMITS["max_paths"], self.limits.max_paths,
            budget.remaining("paths"),
        )

        if path_limit < 1:
            return (), (), ("edge_limit",)

        max_edges = min(self.limits.max_edges, budget.remaining("edges"))
        max_nodes = min(self.limits.max_nodes, budget.remaining("nodes"))

        if max_edges < 1 or max_nodes < 1:
            return (), (), ("edge_limit" if max_edges < 1 else "nodes_limit",)

        walk = bounded_walk(
            adapter.graph,
            node,
            direction="reverse",
            relation_filter=_STRUCTURAL_RELATIONS,
            max_depth=self.limits.max_depth,
            max_nodes=max_nodes,
            max_edges=max_edges,
        )

        used_edges = walk.get("examined_edges", 0)
        budget.reserve("edges", used_edges)
        budget.reserve("work", used_edges)

        if walk.get("status") == "unknown_root":
            return (), (), ()

        walk_reasons = tuple(walk.get("reasons", ()))

        direct_ids = {item.identity for item in direct}

        transitive = []
        paths = []

        for dependent, depth in walk.get("results", ()):

            if depth <= 1:
                continue

            label = dependent.qualified_label()

            if label in direct_ids:
                continue

            if not budget.reserve_many(results=1, nodes=1):
                walk_reasons = (*walk_reasons, "results_limit")
                break

            transitive.append(ImpactRelationship(
                identity=label,
                kind=dependent.kind,
                relation="transitive",
                level=ImpactLevel.UNKNOWN,
                knowledge=ImpactKnowledge.INFERRED,
            ))

        if transitive and len(paths) < path_limit:
            paths = list(_build_paths(adapter, node, walk, path_limit))

        transitive = tuple(sorted(
            transitive, key=lambda item: item.identity
        ))

        return transitive, tuple(paths), walk_reasons


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _with(impact, **changes):
    data = {
        "operation_kind": impact.operation_kind,
        "target": impact.target,
        "statement_index": impact.statement_index,
        "impact_kind": impact.impact_kind,
        "knowledge": impact.knowledge,
        "resolved": impact.resolved,
        "direct": impact.direct,
        "transitive": impact.transitive,
        "paths": impact.paths,
        "unknowns": impact.unknowns,
        "coverage": impact.coverage,
        "cascade": impact.cascade,
        "restrict": impact.restrict,
    }
    data.update(changes)

    return OperationImpact(**data)


def _relationships(entries, level, budget):
    """Convert ``(dependent, edge)`` pairs into deduplicated relationships."""

    merged = {}

    for dependent, edge in entries:

        if not budget.reserve_many(results=1, evidence=1):
            break

        evidence = tuple(
            ImpactEvidence(
                file=item.file,
                line=item.line,
                column=item.column,
                statement_kind=item.statement_kind,
                relation=edge.relation,
                origin="historical",
            )
            for item in edge.evidence
        )

        key = (dependent.qualified_label(), edge.relation)

        previous = merged.get(key)

        if previous is None:
            merged[key] = ImpactRelationship(
                identity=dependent.qualified_label(),
                kind=dependent.kind,
                relation=edge.relation,
                level=level,
                evidence=evidence,
                knowledge=ImpactKnowledge.KNOWN,
            )
        else:
            merged[key] = ImpactRelationship(
                identity=previous.identity,
                kind=previous.kind,
                relation=previous.relation,
                level=previous.level,
                evidence=(previous.evidence + evidence)[:4],
                knowledge=previous.knowledge,
            )

    ordered = sorted(
        merged.values(), key=lambda item: (item.identity, item.relation)
    )

    return tuple(ordered)


def _coverage(complete, reasons):
    reasons = tuple(reasons)

    return ImpactCoverage(
        complete=complete and not reasons,
        reasons=reasons,
        truncated=not complete,
    )


#: Relations through which a table dependency can plausibly involve any one
#: of its columns. Used to keep column-level investigations conservative.
_COLUMN_RELEVANT_RELATIONS = frozenset({
    "view_references",
    "materialized_view_references",
    "foreign_key",
    "foreign_key_column",
    "constraint_on",
    "constraint_reference",
})

_STRUCTURAL_RELATIONS = frozenset({
    "foreign_key",
    "foreign_key_column",
    "view_references",
    "materialized_view_references",
    "index_on",
    "index_column",
    "index_expression_reference",
    "trigger_on",
    "trigger_calls",
    "policy_on",
    "policy_expression_reference",
    "constraint_on",
    "constraint_reference",
    "type_reference",
    "function_argument_type",
    "function_return_type",
    "function_reference",
    "sequence_owned_by",
    "sequence_reference",
    "partition_of",
    "inherits_from",
})


def _build_paths(adapter, root, walk, limit):
    """Reconstruct impact paths from the walk's predecessor map."""

    from ..dependency_graph_v2 import reconstruct_path

    predecessor = walk.get("predecessor") or {}
    paths = []

    for dependent, depth in walk.get("results", ()):

        if len(paths) >= limit:
            break

        if depth <= 1:
            continue

        chain = reconstruct_path(predecessor, root, dependent)

        if not chain or len(chain) < 2:
            continue

        evidence = []

        for left, right in itertools.pairwise(chain):
            edge = adapter.relation_of(right, left)

            if edge is None:
                continue

            for item in edge.evidence:
                evidence.append(ImpactEvidence(
                    file=item.file,
                    line=item.line,
                    column=item.column,
                    statement_kind=item.statement_kind,
                    relation=edge.relation,
                    origin="historical",
                ))

        paths.append(ImpactPath(
            nodes=tuple(
                identity.qualified_label() for identity in reversed(chain)
            ),
            depth=len(chain) - 1,
            evidence=tuple(evidence[:4]),
        ))

    return tuple(paths)


def _statement_index(operation):
    evidence = operation.evidence

    return -1 if evidence is None else evidence.statement_index


def _cascade_from(operation):
    for item in operation.unknowns:
        if item == "cascade_targets_unknown":
            return "declared"

    return None


def _restrict_from(operation):
    # The classifier records CASCADE explicitly; its absence in a DROP that
    # could cascade is reported as unknown, so RESTRICT is only claimed when
    # the operation carried no cascade unknown and is a removal.
    return (
        operation.kind in (OperationKind.DROP_TABLE, OperationKind.DROP_INDEX)
        and "cascade_targets_unknown" not in operation.unknowns
    )


__all__ = [
    "ImpactEngine",
]
