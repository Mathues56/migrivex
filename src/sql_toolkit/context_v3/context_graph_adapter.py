"""Adapter over the existing Dependency Graph V2 (Core 03).

This module is the only place Core 03 touches Motor 02. It does not build a
graph, does not parse SQL and does not implement a second traversal engine
where Motor 02 already has one.

It provides:

- ``identity_key`` / ``node_for``: the same explicit mapping Core 02 uses,
  so a unit and a graph node are never matched by label similarity;
- ``relation_catalogue``: the relation names Motor 02 actually produced in
  this graph, which is what the policies are validated against;
- ``walk``: ``dependency_graph_v2.bounded_walk`` with the expansion's own
  budget, returning the edges it examined so they can be charged once.

Charging is deliberately explicit: the caller adds the numbers to the *same*
budget used by every other stage. Nothing here keeps a private counter.
"""

from .context_graph_model import ContextPath, ContextRelationship
from .limits import TaskV3Error  # noqa: F401  (re-exported error type)
from .relevance_model import UnitEvidence

#: Relation names grouped by what they mean for context. Only names present in
#: Motor 02's vocabulary appear; an unknown name matches nothing.
RELATION_GROUPS = {
    "foreign_keys": ("foreign_key", "foreign_key_column"),
    "columns": ("column_reference",),
    "indexes": ("index_on", "index_column", "index_expression_reference"),
    "views": ("view_references", "materialized_view_references"),
    "policies": ("policy_on", "policy_expression_reference"),
    "triggers": ("trigger_on", "trigger_calls"),
    "routines": ("function_reference",),
    "types": ("type_reference", "function_argument_type",
              "function_return_type"),
    "sequences": ("sequence_owned_by", "sequence_reference"),
    "constraints": ("constraint_on", "constraint_reference"),
    "partitions": ("partition_of", "inherits_from"),
    "schemas": ("schema_membership", "extension_membership"),
    "state": (
        "rls_enabled", "rls_disabled", "rls_forced", "rls_unforced",
        "ownership", "role_reference", "policy_role", "acl_declaration",
    ),
}

#: Relations that describe an object's own intrinsic structure. Following
#: these expands one table into its own columns and back, which is context
#: about the seed rather than about a related object: they are excluded by
#: default so an expansion does not spend its budget on itself.
INTRINSIC_NAMES = (
    "column_reference",
    "constraint_on",
    "schema_membership",
    "index_column",
    "sequence_owned_by",
    "partition_of",
)


def identity_key(identity):
    """Map a Motor 02 ``ObjectIdentity`` to a Core 02 identity key."""

    return (
        identity.kind,
        identity.schema or "",
        identity.name,
        identity.subobject or "",
        -1 if identity.signature is None else len(identity.signature),
        "\x00".join(identity.signature or ()),
        -1,
        False,
    )


def node_for(graph, identity_key_value):
    """Return the graph node for a Core 02 identity key, or ``None``.

    The match is explicit (kind, schema, name, subobject); a generation is not
    compared because Motor 02's node identity does not carry one. The caller
    keeps generations distinct on the *unit* side.
    """

    kind, schema, name, subobject = identity_key_value[:4]

    for node in graph.sorted_nodes():
        if node.kind != kind or node.name != name:
            continue

        if (node.schema or "") != (schema or ""):
            continue

        if (node.subobject or "") != (subobject or ""):
            continue

        return node

    return None


def index_units_by_node(graph, units):
    """Map graph nodes to the units that describe them.

    A unit's identity key carries a generation while a graph node does not, so
    the mapping cannot be a plain dict lookup; it goes through the same
    explicit ``node_for`` rule the rest of the core uses. When two units
    describe one node (two generations of the same object) the unit with the
    recorded generation wins, because it is the one the graph is current for.
    """

    mapping = {}

    for unit in units:
        node = node_for(graph, unit.identity_key())

        if node is None:
            continue

        existing = mapping.get(node)

        if existing is None:
            mapping[node] = unit
            continue

        if (
            existing.identity.generation is None
            and unit.identity.generation is not None
        ):
            mapping[node] = unit

    return mapping


def relation_catalogue(graph):
    """Relation names produced by this graph, in stable order."""

    return tuple(sorted({edge.relation for edge in graph.edges}))


def validate_policy_relations(policy, graph):
    """Relations in ``policy`` that this graph actually declares.

    A policy naming a relation the graph does not use is not an error: the
    migration history may simply not contain that construct. The unknown
    names are returned so the report can say so rather than pretend the
    policy examined them.
    """

    available = set(relation_catalogue(graph))

    return (
        tuple(sorted(set(policy.relations).intersection(available))),
        tuple(sorted(set(policy.relations).difference(available))),
    )


def relation_group(relation):
    """Group name for one relation, or ``None`` when it is not catalogued."""

    for name, members in RELATION_GROUPS.items():
        if relation in members:
            return name

    return None


def walk(graph, root, direction, *, relation_filter=None, max_depth=1,
         max_nodes=1000, max_edges=10000):
    """Run Motor 02's bounded walk and return its own result.

    ``dependency_graph_v2.bounded_walk`` already charges every physical edge,
    reports ``depth_limit``/``node_limit``/``edge_limit`` and preserves the
    partial result. It is reused unchanged; nothing is reimplemented here.
    """

    from ..dependency_graph_v2 import bounded_walk

    return bounded_walk(
        graph,
        root,
        direction=direction,
        relation_filter=relation_filter,
        max_depth=max_depth,
        max_nodes=max_nodes,
        max_edges=max_edges,
    )


def edge_between(graph, source_node, target_node, direction):
    """The edges actually connecting two adjacent nodes, or ``()``."""

    if direction == "forward":
        indices = graph.adjacency(source_node, "forward").get(
            target_node, ()
        )
    else:
        indices = graph.adjacency(source_node, "reverse").get(
            target_node, ()
        )

    return tuple(graph.edges[index] for index in indices)


def relationships_for_edge(edge, direction):
    """Split one ``DependencyEdge`` into a directed relationship record."""

    if direction == "forward":
        source, target = edge.source, edge.target
        label = "dependency"
    else:
        source, target = edge.target, edge.source
        label = "dependent"

    evidence = tuple(
        UnitEvidence(
            file=str(item.file),
            line=max(1, int(item.line)),
            column=max(1, int(item.column)),
            statement_kind=item.statement_kind,
            origin="historical",
        )
        for item in edge.evidence
    )

    return ContextRelationship(
        source_key=identity_key(source),
        target_key=identity_key(target),
        relation=edge.relation,
        category=edge.category,
        resolution_status=edge.resolution_status,
        evidence=evidence,
        direction=label,
        origin="dependency_graph",
    )


def path_from_chain(graph, predecessor, root, node, direction, *, depth,
                    complete=True, partial_reason=None):
    """Rebuild a ``ContextPath`` from the walk's predecessor map.

    The predecessor is returned by ``bounded_walk``; ``reconstruct_path`` is
    Motor 02's own reconstruction, so this module only wraps it. The
    relations on each hop are read from the edges the graph actually holds,
    never invented from the direction name.
    """

    from ..dependency_graph_v2 import reconstruct_path

    chain = reconstruct_path(predecessor, root, node)

    if chain is None:
        return None

    relations = []

    for index in range(len(chain) - 1):
        edges = edge_between(graph, chain[index], chain[index + 1], direction)

        relations.append(
            edges[0].relation if edges else "unknown_relation"
        )

    return ContextPath(
        seed_key=identity_key(chain[0]),
        keys=tuple(identity_key(item) for item in chain),
        relations=tuple(relations),
        direction=direction,
        depth=depth,
        complete=complete,
        partial_reason=partial_reason,
    )


def chain_relationships(graph, predecessor, root, node, direction):
    """Every graph edge along the reconstructed chain, in hop order."""

    from ..dependency_graph_v2 import reconstruct_path

    chain = reconstruct_path(predecessor, root, node)

    if chain is None:
        return ()

    found = []

    for index in range(len(chain) - 1):
        for edge in edge_between(
            graph, chain[index], chain[index + 1], direction,
        ):
            found.append(relationships_for_edge(edge, direction))

    return tuple(found)


__all__ = [
    "INTRINSIC_NAMES",
    "RELATION_GROUPS",
    "edge_between",
    "identity_key",
    "index_units_by_node",
    "node_for",
    "path_from_chain",
    "relation_catalogue",
    "relation_group",
    "relationships_for_edge",
    "validate_policy_relations",
    "walk",
]
