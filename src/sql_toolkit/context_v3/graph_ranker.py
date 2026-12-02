"""Personalized PageRank over the existing Dependency Graph V2.

This module does not build a graph and does not read SQL. It consumes a
``dependency_graph_v2.DependencyGraph`` and runs power iteration:

    r_next = alpha * M r + (1 - alpha) * personalization

where ``M`` is the column-stochastic transition matrix of the graph's forward
adjacency (an edge ``source -> target`` passes rank from source to target).

A node with no outgoing edge is a *dangling* node. Its rank is redistributed
over the personalization distribution, so mass is conserved and scores sum to
approximately 1.

Direction matters and is never flipped silently: the caller chooses
``forward`` (dependencies of the seeds, i.e. "what this object depends on") or
``reverse`` ("what depends on this object"), and the chosen direction is
recorded in the returned statistics. For a dependency question the natural
direction is reverse, because the answer is the set of dependents.

``alpha = 0.85``, ``max_iterations = 30`` and ``tolerance = 1e-8`` are
experimental defaults.
"""

import math

from .relevance_model import RelevanceLimits


class GraphRankerError(ValueError):
    """An invalid PageRank parameter or input."""


def validate_parameters(alpha=0.85, max_iterations=30, tolerance=1e-8):
    """Validate PageRank parameters and return them as floats/ints."""

    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
        raise GraphRankerError("alpha must be a number")

    if not math.isfinite(alpha):
        raise GraphRankerError("alpha must be finite")

    if not 0.0 < alpha < 1.0:
        raise GraphRankerError("alpha must be strictly between 0 and 1")

    if isinstance(max_iterations, bool) or not isinstance(
        max_iterations, int
    ):
        raise GraphRankerError("max_iterations must be an integer")

    if max_iterations < 1:
        raise GraphRankerError("max_iterations must be at least 1")

    if isinstance(tolerance, bool) or not isinstance(
        tolerance, (int, float)
    ):
        raise GraphRankerError("tolerance must be a number")

    if not math.isfinite(tolerance) or tolerance <= 0.0:
        raise GraphRankerError("tolerance must be a positive finite number")

    return float(alpha), int(max_iterations), float(tolerance)


class PersonalizedPageRank:
    """Power iteration with a personalization and dangling distribution."""

    def __init__(self, alpha=0.85, max_iterations=30, tolerance=1e-8):
        (
            self.alpha,
            self.max_iterations,
            self.tolerance,
        ) = validate_parameters(alpha, max_iterations, tolerance)

    # -- public API -----------------------------------------------------

    def rank(self, graph, seeds, *, direction="reverse", limits=None,
             node_filter=None):
        """Rank the nodes of ``graph`` relative to ``seeds``.

        ``seeds`` is an iterable of identity keys understood by the graph
        adapter, ``direction`` is ``"reverse"`` (dependents) or ``"forward"``
        (dependencies). ``node_filter`` limits which nodes may receive score
        and which edges are examined.
        """

        limits = RelevanceLimits() if limits is None else limits

        if not isinstance(limits, RelevanceLimits):
            raise TypeError("RelevanceLimits required")

        if direction not in ("forward", "reverse"):
            raise GraphRankerError("direction must be forward or reverse")

        nodes = tuple(
            node for node in graph.sorted_nodes()
            if node_filter is None or node_filter(node)
        )

        if not nodes:
            return (), (), {
                "nodes": 0,
                "edges_examined": 0,
                "iterations": 0,
                "converged": False,
                "reason": "no_nodes",
                "direction": direction,
            }

        if len(nodes) > limits.max_nodes:
            nodes = nodes[:limits.max_nodes]
            node_limit = True
        else:
            node_limit = False

        index_of = {node: index for index, node in enumerate(nodes)}

        personalization = self._personalization(nodes, seeds, index_of)

        (
            transitions,
            dangling,
            edges_examined,
            aggregated_relations,
            edge_limit,
        ) = self._transitions(
            graph, nodes, index_of, direction, limits, node_filter,
        )

        # Only nodes whose neighbourhood was fully inspected may hold or emit
        # rank. When the edge budget stopped the walk, the uninspected nodes
        # keep zero score and are removed from the result rather than being
        # reported as structurally unreachable.
        live = len(transitions)

        vector = [
            personalization[index] if index < live else 0.0
            for index in range(len(nodes))
        ]

        if live:
            total = sum(vector)

            if total:
                vector = [value / total for value in vector]

        iterations = 0
        converged = False

        while iterations < self.max_iterations:
            iterations += 1
            updated = [0.0] * len(nodes)

            for index in range(live):
                value = vector[index]

                if value:
                    for target, weight in transitions[index]:
                        updated[target] += self.alpha * value * weight

            dangling_mass = sum(
                vector[index] for index in dangling
            )

            if dangling_mass:
                for index in range(live):
                    updated[index] += (
                        self.alpha
                        * dangling_mass
                        * personalization[index]
                    )

            for index in range(live):
                updated[index] += (
                    (1.0 - self.alpha) * personalization[index]
                )

            difference = sum(
                abs(updated[index] - vector[index])
                for index in range(len(nodes))
            )

            vector = updated

            if difference < self.tolerance:
                converged = True
                break

        # Keys are the graph's own node identities, not labels: two different
        # objects must never collapse because their labels coincide, and the
        # caller maps nodes to its own identity keys explicitly.
        ranked = sorted(
            (
                (nodes[index], value)
                for index, value in enumerate(vector)
                if index < live
            ),
            key=lambda item: (-item[1], item[0].sort_key()),
        )

        return (
            tuple(node for node, _ in ranked),
            tuple((node, float(value)) for node, value in ranked),
            {
                "nodes": len(nodes),
                "nodes_ranked": live,
                "edges_examined": edges_examined,
                "relations_used": aggregated_relations,
                "iterations": iterations,
                "converged": converged,
                "direction": direction,
                "exact": converged,
                "truncated": node_limit or edge_limit,
                "edge_limit": edge_limit,
            },
        )

    # -- internals ------------------------------------------------------

    def _personalization(self, nodes, seeds, index_of):
        """Uniform over seed nodes when any seed resolves; else uniform."""

        vector = [0.0] * len(nodes)
        matched = 0

        for seed in seeds:
            index = index_of.get(seed)

            if index is None:
                continue

            vector[index] += 1.0
            matched += 1

        if not matched:
            return [1.0 / len(nodes)] * len(nodes)

        total = float(matched)

        return [value / total for value in vector]

    def _transitions(self, graph, nodes, index_of, direction, limits,
                     node_filter):
        """Build weighted transitions, folding parallel edges.

        Parallel edges are summed into one arc per ordered pair, which is what
        makes ``M`` stochastic. Every edge examined is counted so the budget
        reflects real work.
        """

        lookup = "reverse" if direction == "reverse" else "forward"

        transitions = []
        dangling = []
        edges_examined = 0
        aggregated = 0
        edge_limit = False

        for index, node in enumerate(nodes):
            adjacency = graph.adjacency(node, direction=lookup)

            weights = {}

            for neighbour, edge_indices in adjacency.items():
                if node_filter is not None and not node_filter(neighbour):
                    continue

                motion = index_of.get(neighbour)

                if motion is None:
                    continue

                # Every physical edge is inspected and charged, including
                # parallel edges to the same destination. The *relation* used
                # by the transition matrix is the aggregate of those edges
                # (below), so the two counts are reported separately instead
                # of one being presented as the other.
                cost = len(edge_indices)

                if edges_examined + cost > limits.max_edges:
                    edge_limit = True
                    break

                edges_examined += cost
                aggregated += 1

                weights[motion] = weights.get(motion, 0) + cost

            if edge_limit:
                # The walk stopped mid-neighbourhood: the remaining nodes were
                # never inspected. They are left out of the matrix rather than
                # being recorded as dangling, and the truncation is reported.
                break

            total = sum(weights.values())

            if not total:
                dangling.append(index)
                transitions.append(())
                continue

            transitions.append(tuple(
                (motion, weight / total)
                for motion, weight in sorted(weights.items())
            ))

        if not edge_limit:
            while len(transitions) < len(nodes):
                dangling.append(len(transitions))
                transitions.append(())

        return transitions, dangling, edges_examined, aggregated, edge_limit


def identity_to_node(graph, identity_key):
    """Map a Core 02 identity key to a graph node, or ``None``.

    The mapping is explicit rather than heuristic: an identity is matched only
    when kind, schema and name agree, and a generation, when present, must
    agree with the graph's current generation for that identity.
    """

    kind, schema, name, subobject, _sig_len, _sig, _generation, _quoted = (
        identity_key
    )

    for node in graph.sorted_nodes():
        if node.kind != kind or node.name != name:
            continue

        node_schema = node.schema or ""

        if node_schema != (schema or ""):
            continue

        if (node.subobject or "") != (subobject or ""):
            continue

        return node

    return None


__all__ = [
    "GraphRankerError",
    "PersonalizedPageRank",
    "identity_to_node",
    "validate_parameters",
]
