"""Thin adapter over Dependency Graph V2 for impact investigation.

The adapter never re-implements traversal. It resolves a Core 01 / Core 02
target to a real graph node (identity correlation only), then delegates
dependent discovery to the graph's public ``impact_analysis`` and its
adjacency. No private graph structure is read. A target that cannot be
correlated to exactly one node yields an inconclusive result, never a
textual near-match.
"""

from ..dependency_graph_v2 import (
    RESOLVED,
    STRUCTURAL,
    DependencyGraph,
    ObjectIdentity,
)


class GraphAdapter:
    """Correlate operation targets with Dependency Graph V2 nodes."""

    def __init__(self, graph):
        if not isinstance(graph, DependencyGraph):
            raise TypeError("DependencyGraph required")

        self.graph = graph

    # -- identity correlation -------------------------------------------

    def resolve_table(self, schema, name):
        """Return exactly one ``table`` node, or ``None`` if ambiguous.

        ``schema`` is the literal schema from the operation; ``None`` means
        "not stated" and never falls back to ``public``.
        """

        if schema is None:
            return None

        return self._unique_node("table", schema, name)

    def resolve_column(self, schema, table, column):
        if schema is None:
            return None

        candidates = [
            node for node in self.graph.nodes
            if node.kind == "column"
            and node.schema == schema
            and node.name == table
            and node.subobject == column
        ]

        if len(candidates) != 1:
            return None

        return candidates[0]

    def resolve_relation(self, schema, name):
        """Return a single table/view/materialized_view node, if unique."""

        if schema is None:
            return None

        candidates = [
            node for node in self.graph.nodes
            if node.kind in ("table", "view", "materialized_view")
            and node.schema == schema
            and node.name == name
        ]

        if len(candidates) != 1:
            return None

        return candidates[0]

    def _unique_node(self, kind, schema, name):
        candidates = [
            node for node in self.graph.nodes
            if node.kind == kind
            and node.schema == schema
            and node.name == name
        ]

        if len(candidates) != 1:
            return None

        return candidates[0]

    # -- dependents -----------------------------------------------------

    def direct_dependents(self, node, *, max_edges):
        """Resolved structural edges whose target is ``node``.

        Returns ``(relationships, examined_edges)``. Each entry names the
        dependent, the relation, and the edge evidence. Parallel edges are
        each counted. Internal members of the same object (a column of the
        table itself, its own constraints/indexes) are intrinsic structure,
        not external dependents, and are excluded.
        """

        neighbours = self.graph.adjacency(node, "reverse")
        results = []
        examined = 0

        for dependent in sorted(neighbours, key=ObjectIdentity.sort_key):
            if examined >= max_edges:
                break

            for index in neighbours[dependent]:
                if examined >= max_edges:
                    break

                examined += 1
                edge = self.graph.edges[index]

                if not _is_structural_resolved(edge):
                    continue

                if _is_intrinsic(edge.source, edge.target):
                    continue

                results.append((dependent, edge))

        return results, examined

    def dependent_of_column(self, column_node, *, max_edges):
        """Relationships that reference a specific column.

        ``index_column`` and ``foreign_key_column`` are genuine column-level
        edges. A view that merely references the table is table-level and is
        deliberately *not* returned here.
        """

        neighbours = self.graph.adjacency(column_node, "reverse")
        results = []
        examined = 0

        for dependent in sorted(neighbours, key=ObjectIdentity.sort_key):
            if examined >= max_edges:
                break

            for index in neighbours[dependent]:
                if examined >= max_edges:
                    break

                examined += 1
                edge = self.graph.edges[index]

                if not _is_structural_resolved(edge):
                    continue

                if edge.relation not in (
                    "index_column", "foreign_key_column",
                ):
                    continue

                results.append((dependent, edge))

        return results, examined

    def relation_of(self, source, target):
        """Return the first structural-resolved edge between two nodes."""

        for index in self.graph.adjacency(target, "reverse").get(source, ()):
            edge = self.graph.edges[index]

            if _is_structural_resolved(edge):
                return edge

        return None

    def is_known(self, node):
        return node in self.graph.nodes


def _is_structural_resolved(edge):
    return (
        edge.category == STRUCTURAL
        and edge.resolution_status == RESOLVED
    )


#: Relations that describe an object's own membership rather than an
#: external dependency. A table's own columns and indexes are part of it,
#: not dependents of it.
_INTRINSIC_RELATIONS = frozenset({
    "column_reference",
    "constraint_on",
    "index_on",
    "index_column",
    "index_expression_reference",
    "policy_on",
    "trigger_on",
    "schema_membership",
    "partition_of",
    "inherits_from",
    "sequence_owned_by",
})


def _is_intrinsic(source, target):
    """True when ``source`` is an internal member of ``target``."""

    if source is target:
        return True

    # A column whose owner/name point at the same table as ``target``.
    if target.kind == "table" and source.kind == "column":
        return (
            source.schema == target.schema
            and source.name == target.name
        )

    # An index/constraint whose owner name matches the table.
    if target.kind == "table" and source.kind in (
        "index", "constraint", "policy", "trigger",
    ):
        owner = getattr(source, "owner", None)

        if owner and owner[-1] == target.name:
            return True

    return False


def graph_identity(identity):
    """Return the graph label for an identity used in reports."""

    return identity.qualified_label()


__all__ = [
    "GraphAdapter",
    "graph_identity",
]
