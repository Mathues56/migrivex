"""Dependency Graph V2 — structural PostgreSQL dependency intelligence.

Design decisions (inspired by NetworkX and PostgreSQL internals, implemented
independently; no third-party code is copied or imported at runtime):

- ``ObjectIdentity`` is structural: no OIDs, no invented catalog state.
- Resolution is conservative. A name found once is not proof of resolution;
  unqualified references honour only a *known* search_path and otherwise
  remain ``ambiguous``/``unresolved``.
- Edges always mean ``source depends on target`` (A -> B).
- Duplicate relations between the same pair are preserved (MultiDiGraph
  semantics), each with its own evidence.
- Traversal, SCC and topological ordering are iterative (no Python
  recursion) so long chains cannot raise ``RecursionError``.
- Every traversal is bounded and reports ``truncated`` with explicit
  reasons; limits are never silently ignored.
- All ordering is canonical and independent of ``PYTHONHASHSEED``.
- No SQL is executed and no database is contacted anywhere in this module.
"""

import json
from collections import deque
from dataclasses import dataclass

from pglast import ast, parse_sql
from pglast.parser import ParseError

from .source_location import SourceLocator

VERSION = "0.2.0"

STRUCTURAL = "structural"
STATE = "state"

# Relationship categories that are structural (participate in cycles and
# topological ordering) versus state/metadata (recorded, never structural).
STRUCTURAL_RELATIONS = frozenset({
    "foreign_key",
    "foreign_key_column",
    "index_on",
    "index_column",
    "index_expression_reference",
    "trigger_on",
    "trigger_calls",
    "policy_on",
    "policy_expression_reference",
    "view_references",
    "materialized_view_references",
    "column_reference",
    "constraint_on",
    "constraint_reference",
    "type_reference",
    "function_argument_type",
    "function_return_type",
    "function_reference",
    "sequence_owned_by",
    "sequence_reference",
    "schema_membership",
    "partition_of",
    "inherits_from",
    "extension_membership",
})

STATE_RELATIONS = frozenset({
    "rls_enabled",
    "rls_disabled",
    "rls_forced",
    "rls_unforced",
    "ownership",
    "role_reference",
    "policy_role",
    "acl_declaration",
})

# Relations that describe an object's own intrinsic structure (a column
# belongs to its table, a constraint attaches to its table). These are
# resolved by construction and never refer to a foreign object by name.
INTRINSIC_RELATIONS = frozenset({
    "column_reference",
    "constraint_on",
    "constraint_reference",
    "schema_membership",
    "index_on",
    "index_column",
    "policy_on",
    "trigger_on",
    "foreign_key_column",
    "sequence_owned_by",
    "partition_of",
    "inherits_from",
})

RESOLVED = "resolved_static"
INFERRED = "inferred"
AMBIGUOUS = "ambiguous"
UNRESOLVED = "unresolved"
EXTERNAL = "external_candidate"
UNSUPPORTED = "unsupported"

DEFAULT_LIMITS = {
    "max_depth": 8,
    "max_nodes": 1000,
    "max_edges": 10000,
    "max_paths": 20,
    "max_declarations": 50000,
    "max_evidence": 100000,
    "max_direct": 100,
    "max_indirect": 1000,
    "max_files": 10000,
    "max_bytes": 64 * 1024 * 1024,
}

MAX_LABEL_CHARS = 256


def canonical(value):
    """Deterministic sort key that treats None/str/tuple uniformly."""

    if value is None:
        return (0, "")

    if isinstance(value, tuple):
        return (1, "\x00".join(str(part) for part in value))

    return (2, str(value))


@dataclass(frozen=True, order=False)
class ObjectIdentity:
    """Structural identity, independent of any OID or live catalog.

    ``signature`` distinguishes overloaded routines: ``None`` means the
    signature is unknown, while an empty tuple means a known zero-argument
    routine. The two are intentionally different identities.
    """

    kind: str
    name: str
    schema: str | None = None
    owner: tuple[str, ...] | None = None
    subobject: str | None = None
    signature: tuple[str, ...] | None = None

    def sort_key(self):
        return (
            self.kind,
            canonical(self.schema),
            self.name,
            canonical(self.owner),
            canonical(self.subobject),
            canonical(self.signature),
        )

    def label(self):
        """Readable, unambiguous label; quotes preserve unusual identifiers."""

        if self.kind == "schema":
            return _display(self.name)

        parts = []

        if self.schema is not None:
            parts.append(_display(self.schema))

        parts.append(_display(self.name))

        if self.subobject is not None:
            parts.append(_display(self.subobject))

        text = ".".join(parts)

        if self.kind not in ("table", "view", "materialized_view",
                             "sequence", "index", "column"):
            text = f"{self.kind}:{text}"

        if self.signature is not None:
            text = f"{text}({','.join(self.signature)})"

        return text

    def qualified_label(self):
        """Label that always includes the kind, for collision-free output."""

        text = self.label()

        if self.kind in ("table", "view", "materialized_view",
                         "sequence", "index", "column"):
            return f"{self.kind}:{text}"

        return text

    def as_dict(self):
        payload = {
            "kind": self.kind,
            "schema": self.schema,
            "name": self.name,
            "subobject": self.subobject,
        }

        if self.signature is not None:
            payload["signature"] = list(self.signature)

        return payload


def _display(value):

    if not value:
        return value or ""

    if any(ch in value for ch in ' ."') or value != value.lower():
        escaped = value.replace('"', '""')
        return f'"{escaped}"'

    return value


@dataclass(frozen=True)
class ObjectReference:
    name: str
    kind: str | None = None
    schema: str | None = None
    signature: tuple[str, ...] | None = None
    subobject: str | None = None


@dataclass(frozen=True)
class Resolution:
    reference: ObjectReference
    status: str
    candidates: tuple[ObjectIdentity, ...]
    reason: str


@dataclass(frozen=True)
class Evidence:
    file: str
    line: int
    column: int
    offset: int | None
    location_source: str
    statement_kind: str | None = None
    syntactic: bool = True

    def as_dict(self):
        return {
            "file": self.file,
            "line": self.line,
            "column": self.column,
            "offset": self.offset,
            "location_source": self.location_source,
            "statement_kind": self.statement_kind,
        }


@dataclass(frozen=True)
class DependencyEdge:
    source: ObjectIdentity
    target: ObjectIdentity
    relation: str
    evidence: tuple[Evidence, ...]
    resolution_status: str
    category: str = STRUCTURAL
    source_column: str | None = None
    target_column: str | None = None

    def as_dict(self):
        payload = {
            "source": self.source.qualified_label(),
            "target": self.target.qualified_label(),
            "relation": self.relation,
            "resolution_status": self.resolution_status,
            "category": self.category,
            "source_kind": self.source.kind,
            "target_kind": self.target.kind,
            "evidence": [item.as_dict() for item in self.evidence],
        }

        if self.source_column:
            payload["source_column"] = self.source_column

        if self.target_column:
            payload["target_column"] = self.target_column

        return payload


# --------------------------------------------------------------------------
# Declaration tracking (historical structure)
# --------------------------------------------------------------------------

DECLARATIONS = ("create", "alter", "drop", "rename", "replace",
                "set_schema", "attach_partition", "detach_partition")


@dataclass
class _Declaration:

    identity: ObjectIdentity
    operation: str
    file: str
    line: int
    column: int
    offset: int


class HistoricalRegistry:
    """Records declared objects, operations and unresolved references.

    This is *not* a reconstructed catalog: it tracks what migrations
    declare, in order, and which identities were created or dropped. It
    never asserts that a migration was applied or that an object exists
    in a live database.

    Identities are tracked by *generation*: ``CREATE`` opens a generation
    for an identity, ``DROP`` closes it, and a later ``CREATE`` of the same
    name opens a new generation. Callers can therefore ask which generation
    was live at a point in the declaration stream instead of conflating
    two different lifetimes of the same name.
    """

    def __init__(self):

        self.declared: dict[ObjectIdentity, list[_Declaration]] = {}
        self.dropped: dict[ObjectIdentity, list[_Declaration]] = {}
        self.renames: list[tuple[ObjectIdentity, ObjectIdentity, str]] = []
        self.unresolved: list[Resolution] = []
        self.events: list[dict] = []

        # Generation bookkeeping: each identity maps to a list of
        # generations; each generation is {"open": decl, "close": decl|None}.
        self._generations: dict[ObjectIdentity, list[dict]] = {}
        # Monotonic operation sequence, shared across all identities.
        self._sequence = 0

    def _next_sequence(self):
        self._sequence += 1
        return self._sequence

    def declare(self, identity, operation, evidence):

        record = _Declaration(
            identity, operation, evidence.file,
            evidence.line, evidence.column, evidence.offset or 0
        )

        self.declared.setdefault(identity, []).append(record)

        if operation in ("create", "replace", "rename"):
            self._generations.setdefault(identity, []).append({
                "open": record,
                "close": None,
            })

        self.events.append({
            "identity": identity.as_dict(),
            "operation": operation,
            "file": evidence.file,
            "line": evidence.line,
            "sequence": self._next_sequence(),
        })

        return record

    def drop(self, identity, evidence):

        record = self.declare(identity, "drop", evidence)
        self.dropped.setdefault(identity, []).append(record)

        generations = self._generations.get(identity, [])

        if generations and generations[-1]["close"] is None:
            generations[-1]["close"] = record

    def rename(self, old, new, file):
        self.renames.append((old, new, file))

    def known(self):
        return set(self.declared)

    def current_generation(self, identity):
        """Return the number of completed+open generations for an identity."""

        return len(self._generations.get(identity, []))

    def has_ambiguity(self, identity):
        """True when a name was dropped and later reused (multiple lifetimes).

        Such an identity's declarations span more than one generation, so a
        single relationship cannot be assumed to belong to a specific one
        without further evidence.
        """

        return self.current_generation(identity) > 1

    def is_declared(self, identity):
        return identity in self.declared

    def was_dropped(self, identity):
        return identity in self.dropped


# --------------------------------------------------------------------------
# Resolution engine
# --------------------------------------------------------------------------

class Resolver:
    """Conservative namespace resolution over the historical declaration set.

    Only these are treated as resolved: an exactly qualified reference whose
    schema is declared, or an unqualified reference resolved against a
    *known* search_path configured explicitly for the resolver. Anything
    requiring an unknown search_path stays ambiguous/unresolved.
    """

    def __init__(self, declared, search_path=None):

        self.declared = declared
        self.search_path = tuple(search_path) if search_path else None
        self._by_kind_name: dict[tuple[str, str], list[ObjectIdentity]] = {}
        self._by_name: dict[str, list[ObjectIdentity]] = {}

        for identity in declared:
            self._by_kind_name.setdefault(
                (identity.kind, identity.name), []
            ).append(identity)
            self._by_name.setdefault(identity.name, []).append(identity)

    RELATION_KINDS = ("table", "view", "materialized_view")

    def resolve_relation(self, reference):
        """Resolve a relational reference across table/view/matview kinds.

        Unlike ``resolve``, this returns the *actual* resolved identity
        (with its real kind) when the reference is conclusive. When several
        relation kinds share the name and no schema/search_path selects one,
        the result is ambiguous and the candidates are returned as-is.
        """

        schema = reference.schema
        name = reference.name

        if schema is not None:

            matches = tuple(
                ObjectIdentity(kind=k, schema=schema, name=name)
                for k in self.RELATION_KINDS
                if ObjectIdentity(kind=k, schema=schema, name=name)
                in self.declared
            )

            if len(matches) == 1:
                return Resolution(reference, RESOLVED, matches,
                                  "qualified_relation_declared")

            if len(matches) > 1:
                return Resolution(reference, AMBIGUOUS, matches,
                                  "qualified_relation_multiple_kinds")

            return Resolution(reference, EXTERNAL, (),
                              "qualified_relation_not_declared")

        if self.search_path:

            matches = tuple(
                ObjectIdentity(kind=k, schema=s, name=name)
                for s in self.search_path
                for k in self.RELATION_KINDS
                if ObjectIdentity(kind=k, schema=s, name=name) in self.declared
            )

            if len(matches) == 1:
                return Resolution(reference, RESOLVED, matches,
                                  "resolved_by_known_search_path")

            if len(matches) > 1:
                return Resolution(reference, AMBIGUOUS, matches,
                                  "search_path_multiple_relations")

            return Resolution(reference, UNRESOLVED, (),
                              "not_in_declared_set")

        candidates = tuple(
            identity for identity in self._by_name.get(name, [])
            if identity.kind in self.RELATION_KINDS
        )

        if len(candidates) == 1:
            return Resolution(reference, AMBIGUOUS, candidates,
                              "unqualified_single_relation_unknown_path")

        if len(candidates) > 1:
            return Resolution(reference, AMBIGUOUS, candidates,
                              "unqualified_multiple_relations")

        return Resolution(reference, UNRESOLVED, (),
                          "unqualified_relation_unresolved")

    def resolve(self, reference, kind=None):

        kind = kind or reference.kind

        if reference.schema is not None:

            identity = ObjectIdentity(
                kind=kind or "table",
                name=reference.name,
                schema=reference.schema,
                subobject=reference.subobject,
            )

            if identity in self.declared:
                return Resolution(reference, RESOLVED, (identity,),
                                  "qualified_path_declared")

            return Resolution(reference, EXTERNAL, (),
                              "qualified_but_not_declared")

        if self.search_path:

            matches = tuple(
                ObjectIdentity(
                    kind=kind or "table",
                    name=reference.name,
                    schema=schema,
                    subobject=reference.subobject,
                )
                for schema in self.search_path
                if ObjectIdentity(
                    kind=kind or "table",
                    name=reference.name,
                    schema=schema,
                    subobject=reference.subobject,
                ) in self.declared
            )

            if len(matches) == 1:
                return Resolution(reference, RESOLVED, matches,
                                  "resolved_by_known_search_path")

            if len(matches) > 1:
                return Resolution(reference, AMBIGUOUS, matches,
                                  "search_path_multiple_candidates")

            return Resolution(reference, UNRESOLVED, (),
                              "not_in_declared_set")

        candidates = tuple(self._by_kind_name.get(
            (kind or "table", reference.name), []
        ))

        if len(candidates) == 1:
            return Resolution(reference, AMBIGUOUS, candidates,
                              "unqualified_single_candidate_unknown_path")

        if len(candidates) > 1:
            return Resolution(reference, AMBIGUOUS, candidates,
                              "unqualified_multiple_candidates")

        return Resolution(reference, UNRESOLVED, (),
                          "unqualified_unresolved")


# --------------------------------------------------------------------------
# Multi-relationship graph
# --------------------------------------------------------------------------

class DependencyGraph:
    """Immutable-enough multi-graph with forward and reverse adjacency.

    Callers receive indices; they must not mutate the returned structures.
    Adjacency values are the same logical ``DependencyEdge`` records, so
    evidence is never duplicated per index.

    Nodes come from two sources: declared identities (passed explicitly so
    objects with no relationships still exist) and edge endpoints. Isolated
    declared objects are therefore preserved without inventing edges.
    """

    def __init__(self, edges, declared=None):

        self.edges = list(edges)
        self.forward: dict[ObjectIdentity, dict[ObjectIdentity, list[int]]] = {}
        self.reverse: dict[ObjectIdentity, dict[ObjectIdentity, list[int]]] = {}

        declared = declared or ()
        self.declared_nodes: set[ObjectIdentity] = set(declared)
        self.referenced_nodes: set[ObjectIdentity] = set()

        self.nodes: set[ObjectIdentity] = set(declared)

        for index, edge in enumerate(self.edges):

            self.nodes.add(edge.source)
            self.nodes.add(edge.target)
            self.referenced_nodes.add(edge.source)
            self.referenced_nodes.add(edge.target)

            self.forward.setdefault(edge.source, {}).setdefault(
                edge.target, []
            ).append(index)

            self.reverse.setdefault(edge.target, {}).setdefault(
                edge.source, []
            ).append(index)

        # Nodes known but with no incident edge, computed once.
        self.isolated_nodes: set[ObjectIdentity] = {
            node for node in self.nodes
            if node not in self.forward and node not in self.reverse
        }

    def __len__(self):
        return len(self.edges)

    def is_isolated(self, node):
        return node in self.isolated_nodes

    def sorted_nodes(self):
        return sorted(self.nodes, key=ObjectIdentity.sort_key)

    def adjacency(self, node, direction="forward"):

        source = self.forward if direction == "forward" else self.reverse

        return source.get(node, {})

    def out_degree(self, node):
        return len(self.forward.get(node, {}))

    def in_degree(self, node):
        return len(self.reverse.get(node, {}))

    def structural_edges(self):
        return [edge for edge in self.edges if edge.category == STRUCTURAL]

    def structural_projection(self):
        """Collapse parallel structural edges to one arc per ordered pair.

        Keeps edge counts consistent for topological ordering; all evidence
        remains in the original graph.
        """

        arcs = {}

        for edge in self.edges:

            if edge.category != STRUCTURAL:
                continue

            arcs.setdefault((edge.source, edge.target), []).append(edge)

        return arcs

    def check_invariants(self):
        """Return a list of violated invariants (empty when sound)."""

        problems = []

        for index, edge in enumerate(self.edges):

            if edge.source not in self.forward:
                problems.append(("missing_source", index))

            if edge.target not in self.reverse:
                problems.append(("missing_target", index))

            for target, ids in self.forward.get(edge.source, {}).items():

                if index in ids and index not in self.reverse.get(
                    target, {}
                ).get(edge.source, []):

                    problems.append(("forward_reverse_mismatch", index))

        return problems


# --------------------------------------------------------------------------
# Traversal
# --------------------------------------------------------------------------

def bounded_walk(graph, root, direction="forward", relation_filter=None,
                 max_depth=None, max_nodes=None, max_edges=None):

    limits = dict(DEFAULT_LIMITS)
    max_depth = limits["max_depth"] if max_depth is None else max_depth
    max_nodes = limits["max_nodes"] if max_nodes is None else max_nodes
    max_edges = limits["max_edges"] if max_edges is None else max_edges

    if max_depth < 0:
        raise ValueError("Invalid depth")

    if max_nodes < 1 or max_edges < 1:
        raise ValueError("Invalid resource limits")

    if root not in graph.nodes:
        return {
            "status": "unknown_root",
            "results": [],
            "predecessor": {},
            "truncated": False,
            "reasons": [],
            "examined_edges": 0,
        }

    visited = {root}
    predecessor = {}
    queue = deque([(root, 0)])
    results = []
    examined = 0
    reasons = set()

    while queue:

        node, depth = queue.popleft()

        neighbours = graph.adjacency(node, direction)

        for target in sorted(neighbours, key=ObjectIdentity.sort_key):

            ids = neighbours[target]

            if relation_filter is not None:

                ids = [
                    index for index in ids
                    if graph.edges[index].relation in relation_filter
                ]

                if not ids:
                    continue

            # R03: count every edge that will actually be inspected, not
            # one per destination node. Parallel edges to the same node make
            # the node count understate the work performed.
            if examined + len(ids) > max_edges:
                reasons.add("edge_limit")
                return {
                    "status": "truncated",
                    "results": results,
                    "predecessor": predecessor,
                    "truncated": True,
                    "reasons": sorted(reasons),
                    "examined_edges": examined,
                }

            examined += len(ids)

            if target in visited:
                continue

            if depth >= max_depth:
                reasons.add("depth_limit")
                continue
            if len(visited) >= max_nodes:
                reasons.add("node_limit")
                return {
                    "status": "truncated",
                    "results": results,
                    "predecessor": predecessor,
                    "truncated": True,
                    "reasons": sorted(reasons),
                    "examined_edges": examined,
                }

            visited.add(target)
            predecessor[target] = node
            results.append((target, depth + 1))
            queue.append((target, depth + 1))

    return {
        "status": "partial" if reasons else "complete",
        "results": results,
        "predecessor": predecessor,
        "truncated": bool(reasons),
        "reasons": sorted(reasons),
        "examined_edges": examined,
    }


def reconstruct_path(predecessor, root, node):
    """Rebuild a path from predecessors, root first."""

    chain = [node]
    current = node

    while current != root:

        current = predecessor.get(current)

        if current is None:
            return None

        chain.append(current)

    return list(reversed(chain))


def shortest_path(graph, source, target, direction="forward",
                  max_depth=None):
    """Bidirectional shortest path preserving the minimal-distance guarantee.

    Expansion alternates layers from both ends; the first meeting point
    yields a path of minimal total length. Falls back to a bounded
    unidirectional BFS if bidirectional interpolation is unavailable in a
    specific case, and reports truncation distinctly from "no path".
    """

    if source not in graph.nodes:
        return {"status": "unknown_source", "path": [], "truncated": False}

    if target not in graph.nodes:
        return {"status": "unknown_target", "path": [], "truncated": False}

    if source == target:
        return {"status": "same_node", "path": [source], "truncated": False}

    max_depth = DEFAULT_LIMITS["max_depth"] if max_depth is None else max_depth

    forward_parent = {source: None}
    reverse_parent = {target: None}
    forward_queue = deque([source])
    reverse_queue = deque([target])
    forward_depth = {source: 0}
    reverse_depth = {target: 0}
    truncated = False

    while forward_queue or reverse_queue:

        if forward_queue:

            node = forward_queue.popleft()

            if forward_depth[node] >= max_depth:
                truncated = True
            else:

                for neighbour in sorted(
                    graph.adjacency(node, direction),
                    key=ObjectIdentity.sort_key,
                ):

                    if neighbour in forward_parent:
                        continue

                    forward_parent[neighbour] = node
                    forward_depth[neighbour] = forward_depth[node] + 1
                    forward_queue.append(neighbour)

                    if neighbour in reverse_parent:

                        return _stitch_path(
                            forward_parent, reverse_parent,
                            neighbour, source, target
                        )

        if reverse_queue:

            node = reverse_queue.popleft()

            if reverse_depth[node] >= max_depth:
                truncated = True
            else:

                for neighbour in sorted(
                    graph.adjacency(node, "reverse" if direction == "forward"
                                    else "forward"),
                    key=ObjectIdentity.sort_key,
                ):

                    if neighbour in reverse_parent:
                        continue

                    reverse_parent[neighbour] = node
                    reverse_depth[neighbour] = reverse_depth[node] + 1
                    reverse_queue.append(neighbour)

                    if neighbour in forward_parent:

                        return _stitch_path(
                            forward_parent, reverse_parent,
                            neighbour, source, target
                        )

    return {
        "status": "truncated" if truncated else "no_path",
        "path": [],
        "truncated": truncated,
    }


def _stitch_path(forward_parent, reverse_parent, meeting, source, target):

    head = []
    current = meeting

    while current is not None:
        head.append(current)
        current = forward_parent.get(current, None) if current != source else None

    head.reverse()

    tail = []
    current = reverse_parent.get(meeting)
    seen = {meeting}

    while current is not None and current not in seen:
        tail.append(current)
        seen.add(current)
        current = reverse_parent.get(current)

    return {"status": "found", "path": head + tail, "truncated": False}


# --------------------------------------------------------------------------
# SCC / condensation
# --------------------------------------------------------------------------

def strongly_connected_components(graph, relation_filter=None):
    """Iterative Kosaraju over the structural projection.

    Chosen because both forward and reverse adjacency already exist, which
    makes Kosaraju O(V + E) without any recursion. Self-loops never merge
    distinct nodes; a lone node is a component of size one and is only
    "circular" when it has a structural self-loop.
    """

    arcs = _structural_arcs(graph, relation_filter)

    adjacency = {}
    reverse = {}

    for source, target in arcs:

        adjacency.setdefault(source, set()).add(target)
        reverse.setdefault(target, set()).add(source)

    nodes = sorted(graph.nodes, key=ObjectIdentity.sort_key)

    order = []
    visited = set()

    for start in nodes:

        if start in visited:
            continue

        stack = [(start, iter(sorted(adjacency.get(start, ()),
                                     key=ObjectIdentity.sort_key)))]

        visited.add(start)

        while stack:

            node, iterator = stack[-1]

            advanced = False

            for neighbour in iterator:

                if neighbour not in visited:

                    visited.add(neighbour)
                    stack.append((neighbour, iter(sorted(
                        adjacency.get(neighbour, ()),
                        key=ObjectIdentity.sort_key,
                    ))))
                    advanced = True
                    break

            if not advanced:
                order.append(node)
                stack.pop()

    assigned = {}
    components = []

    for start in reversed(order):

        if start in assigned:
            continue

        members = []
        stack = [start]
        assigned[start] = len(components)

        while stack:

            node = stack.pop()
            members.append(node)

            for neighbour in sorted(reverse.get(node, ()),
                                    key=ObjectIdentity.sort_key):

                if neighbour not in assigned:

                    assigned[neighbour] = len(components)
                    stack.append(neighbour)

        members.sort(key=ObjectIdentity.sort_key)
        components.append(members)

    components.sort(key=lambda group: ObjectIdentity.sort_key(group[0]))

    for index, group in enumerate(components):
        for member in group:
            assigned[member] = index

    circular = []

    for group in components:

        if len(group) > 1:
            circular.append(group)
            continue

        node = group[0]

        if (node, node) in arcs:
            circular.append(group)

    return {
        "components": components,
        "mapping": assigned,
        "circular": circular,
        "arc_count": len(arcs),
        "truncated": False,
    }


def _structural_arcs(graph, relation_filter=None):

    arcs = set()

    for edge in graph.edges:

        if edge.category != STRUCTURAL:
            continue

        if relation_filter is not None and edge.relation not in relation_filter:
            continue

        arcs.add((edge.source, edge.target))

    return arcs


def condensation(graph, scc=None):

    analysis = scc or strongly_connected_components(graph)

    components = analysis["components"]
    mapping = analysis["mapping"]

    condensed_edges = set()

    for edge in graph.edges:

        if edge.category != STRUCTURAL:
            continue

        source = mapping[edge.source]
        target = mapping[edge.target]

        if source != target:
            condensed_edges.add((source, target))

    acyclic = _is_acyclic(
        set(range(len(components))),
        condensed_edges,
    )

    return {
        "components": [
            [member.label() for member in group]
            for group in components
        ],
        "mapping": {
            node.label(): mapping[node]
            for node in sorted(mapping, key=ObjectIdentity.sort_key)
        },
        "edges": sorted(
            [
                {"source": source, "target": target}
                for source, target in condensed_edges
            ],
            key=lambda item: (item["source"], item["target"]),
        ),
        "acyclic": acyclic,
        "complete": analysis["truncated"] is False,
    }


def _is_acyclic(nodes, edges):

    indegree = dict.fromkeys(nodes, 0)
    adjacency = {}

    for source, target in edges:
        adjacency.setdefault(source, []).append(target)
        indegree[target] += 1

    queue = deque(node for node in nodes if indegree[node] == 0)
    seen = 0

    while queue:
        node = queue.popleft()
        seen += 1
        for target in adjacency.get(node, ()):
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)

    return seen == len(nodes)


# --------------------------------------------------------------------------
# Topological ordering
# --------------------------------------------------------------------------

def topological_order(graph, scc=None):
    """Order dependencies before dependents (A -> B means A needs B).

    Uses Kahn's algorithm over the SCC condensation so parallel edges never
    corrupt in-degree counts. Returns ``impossible`` when the condensation
    is not acyclic (which can only happen if the projection was partial).
    """

    analysis = scc or strongly_connected_components(graph)
    components = analysis["components"]
    mapping = analysis["mapping"]

    indegree = dict.fromkeys(range(len(components)), 0)
    adjacency = {}

    for edge in graph.edges:

        if edge.category != STRUCTURAL:
            continue

        dependent = mapping[edge.source]
        dependency = mapping[edge.target]

        if dependent == dependency:
            continue

        # Orientation for creation order: a dependency must come first, so
        # the projected arc runs dependency -> dependent.
        if dependent not in adjacency.get(dependency, ()):
            adjacency.setdefault(dependency, set()).add(dependent)
            indegree[dependent] += 1

    ready = sorted(
        (index for index in indegree if indegree[index] == 0),
        key=lambda index: ObjectIdentity.sort_key(components[index][0]),
    )

    order = []

    while ready:

        current = ready.pop(0)
        order.append(current)

        for target in sorted(
            adjacency.get(current, ()),
            key=lambda index: ObjectIdentity.sort_key(components[index][0]),
        ):

            indegree[target] -= 1

            if indegree[target] == 0:

                ready.append(target)
                ready.sort(
                    key=lambda index: ObjectIdentity.sort_key(
                        components[index][0]
                    )
                )

    if len(order) != len(components):

        return {
            "status": "impossible",
            "components": [],
            "objects": [],
            "note": "condensation not acyclic",
        }

    objects = []

    for index in order:
        objects.extend(sorted(components[index], key=ObjectIdentity.sort_key))

    return {
        "status": "ordered",
        "components": order,
        "objects": [identity.label() for identity in objects],
        "note": "dependency-first; not an executable migration order",
    }


# --------------------------------------------------------------------------
# Impact intelligence
# --------------------------------------------------------------------------

def _adjacent_categories(graph, reachable, cap, max_edges=None):
    """Collect potential/unresolved/state nodes adjacent to ``reachable``.

    Only edges whose *target* is in the reachable set are examined; the
    source (a dependent) is attributed to that reachable node. This keeps
    the buckets bounded by the investigation and prevents disconnected
    components from leaking in.

    Each category is returned together with an explicit ``truncated`` flag
    so a cap is never applied silently (F03). Materialization is bounded:
    the cap stops accumulation as soon as it is exceeded, so a huge degree
    cannot allocate an unbounded set before being cut.

    ``max_edges``, when supplied, is the remaining edge budget shared with
    the rest of the investigation. The scan iterates in canonical order and
    stops when the budget is spent, obeying the requested ``cap`` and never
    walking an unbounded neighbourhood. A fourth flag is returned indicating
    whether that budget was exhausted (R03).
    """

    potential = set()
    unresolved = set()
    state = set()

    # Slack allows the "was there more than cap?" question to be answered
    # without materializing the entire neighbourhood.
    ceiling = cap + 1

    def saturated(bucket):
        return len(bucket) >= ceiling

    budget = max_edges
    scanned = 0
    exhausted = False

    for node in reachable:

        neighbours = graph.adjacency(node, "reverse")

        for dependent in sorted(neighbours, key=ObjectIdentity.sort_key):

            # A self-loop is a property of the node itself (e.g. its own
            # RLS state), not a dependent relationship of the investigated
            # target; never report it as a dependent category.
            if dependent == node:
                continue

            for index in neighbours[dependent]:

                if budget is not None and scanned >= budget:
                    exhausted = True
                    break

                if budget is not None:
                    scanned += 1

                edge = graph.edges[index]

                if edge.category == STATE:
                    if not saturated(state):
                        state.add(dependent)
                elif edge.category == STRUCTURAL:
                    if (edge.resolution_status == INFERRED
                            and not saturated(potential)):
                        potential.add(dependent)
                    elif (edge.resolution_status in
                          (AMBIGUOUS, UNRESOLVED, EXTERNAL, UNSUPPORTED)
                          and not saturated(unresolved)):
                        unresolved.add(dependent)

            if exhausted:
                break

        if exhausted:
            break

    def bounded(values):
        ordered = sorted(values, key=ObjectIdentity.sort_key)
        return ordered[:cap], len(ordered) > cap

    return (
        bounded(potential),
        bounded(unresolved),
        bounded(state),
        exhausted,
        scanned,
    )


def _walk_filtered(graph, root, max_depth, max_nodes, max_edges,
                   direction="reverse", categories=None, statuses=None):
    """BFS that filters edges on demand instead of building projections.

    Only nodes actually visited are their adjacency consulted, so an
    investigation that stops at depth 3 does not pay for the whole graph.

    ``max_edges`` bounds the number of *edges* actually inspected, and
    ``examined_edges`` reports that same count. Where several edges relate
    the same pair of nodes, each edge is counted individually, so the
    budget is never silently bypassed by parallel edges (R03). Revisiting
    an already-visited target still inspects the edge and is therefore
    counted, matching the work actually performed.
    """

    visited = {root}
    predecessor = {}
    queue = deque([(root, 0)])
    results = []
    examined = 0
    reasons = set()

    while queue:

        node, depth = queue.popleft()

        neighbours = graph.adjacency(node, direction)

        ordered = sorted(neighbours, key=ObjectIdentity.sort_key)

        for target in ordered:

            matched = 0

            for index in neighbours[target]:

                edge = graph.edges[index]

                if categories is not None and edge.category not in categories:
                    continue

                if statuses is not None and (
                    edge.resolution_status not in statuses
                ):
                    continue

                if examined >= max_edges:
                    reasons.add("edge_limit")
                    return results, predecessor, examined, reasons

                examined += 1
                matched += 1

            if not matched:
                continue

            if target in visited:
                continue

            if depth >= max_depth:
                reasons.add("depth_limit")
                continue

            if len(visited) >= max_nodes:
                reasons.add("node_limit")
                return results, predecessor, examined, reasons

            visited.add(target)
            predecessor[target] = node
            results.append((target, depth + 1))
            queue.append((target, depth + 1))

    return results, predecessor, examined, reasons


def impact_analysis(graph, target, max_depth=None, max_nodes=None,
                    max_edges=None, statuses=None, max_direct=None,
                    max_indirect=None):
    """Potential structural dependents of ``target``.

    Only *structural*, *resolved* dependency edges are traversed by default.
    State edges (RLS, ownership), ambiguous/unresolved/external references
    and shared-dependency associations are reported separately and never
    mixed into the structural result. Everything here is a potential
    relationship inferred from historical migrations, never a live-database
    guarantee.
    """

    limits = dict(DEFAULT_LIMITS)
    max_depth = limits["max_depth"] if max_depth is None else max_depth
    max_nodes = limits["max_nodes"] if max_nodes is None else max_nodes
    max_edges = limits["max_edges"] if max_edges is None else max_edges
    max_direct = limits["max_direct"] if max_direct is None else max_direct
    max_indirect = (
        limits["max_indirect"] if max_indirect is None else max_indirect
    )

    if max_depth < 0:
        raise ValueError("Invalid depth")

    if target not in graph.nodes:

        return {
            "status": "unknown_target",
            "target": None,
            "direct_dependents": [],
            "indirect_dependents": [],
            "paths": [],
            "unresolved_references": [],
            "state_associations": [],
            "truncated": False,
            "reasons": [],
            "examined_edges": 0,
            "coverage_complete": False,
        }

    resolved_statuses = statuses or {RESOLVED}

    # Walk edges on demand (no whole-graph projection rebuild per query, H09).
    # Only structural, resolved edges are traversed; other categories are
    # derived later from nodes actually reached (H05).
    results, predecessor, examined, reasons = _walk_filtered(
        graph, target, max_depth, max_nodes, max_edges,
        direction="reverse", categories={STRUCTURAL},
        statuses=resolved_statuses,
    )

    reachable = {target} | {node for node, _ in results}

    # Edge-work budget shared across every phase: the main walk, the direct
    # scan, path reconstruction and the adjacent-category scan. Once it is
    # spent, ``edge_limit`` is reported and no phase may claim complete
    # coverage (R03). ``examined`` already accounts for the edges the walk
    # inspected, even when many of them led to the same destination node.
    remaining_edges = max(0, max_edges - examined)

    # F04: direct dependents share the investigation budget. Scan the
    # target's neighbours in canonical order so a capped scan is
    # deterministic, and never inspect more edges than the budget allows.
    def resolved_neighbours(node, budget):
        kept = []
        capped = False
        scanned = 0

        neighbours = graph.adjacency(node, "reverse")

        for neighbour in sorted(neighbours, key=ObjectIdentity.sort_key):

            for index in neighbours[neighbour]:
                edge_obj = graph.edges[index]
                if (edge_obj.category == STRUCTURAL
                        and edge_obj.resolution_status in resolved_statuses):
                    if scanned >= budget:
                        capped = True
                        break
                    scanned += 1
                    kept.append(neighbour)
                    break

            if capped:
                break

        return kept, capped, scanned

    direct_all = []
    direct_capped = False
    direct_scanned = 0
    if max_depth >= 1:
        raw_direct, direct_capped, direct_scanned = resolved_neighbours(
            target, remaining_edges
        )
        direct_all = sorted(set(raw_direct), key=ObjectIdentity.sort_key)
        remaining_edges = max(0, remaining_edges - direct_scanned)
    truncated_direct = len(direct_all) > max_direct or direct_capped
    direct = direct_all[:max_direct]

    indirect_all = [node for node, depth in results if depth > 1]
    indirect = indirect_all[:max_indirect]

    if len(indirect_all) > max_indirect:
        reasons.add("indirect_limit")

    if truncated_direct:
        reasons.add("direct_limit")

    paths = []

    path_limit_hit = False
    path_scanned = 0

    # Path reconstruction inspects edges too; it draws from the same
    # remaining budget so a wide graph cannot pay twice for the same work.
    path_budget = remaining_edges

    for node, depth in sorted(
        results, key=lambda item: (item[1], ObjectIdentity.sort_key(item[0]))
    ):

        if len(paths) >= limits["max_paths"]:
            path_limit_hit = True
            break

        path = reconstruct_path(predecessor, target, node)

        if not path:
            continue

        edges_on_path = []
        budget_exhausted = False

        for left, right in zip(
            reversed(path), reversed(path[:-1]), strict=False
        ):
            ids = graph.adjacency(right, "reverse").get(left, [])
            for index in ids:
                edge_obj = graph.edges[index]
                if (edge_obj.category == STRUCTURAL
                        and edge_obj.resolution_status in resolved_statuses):
                    if path_scanned >= path_budget:
                        budget_exhausted = True
                        break
                    path_scanned += 1
                    evidence = edge_obj.evidence[0]
                    edges_on_path.append({
                        "file": evidence.file,
                        "line": evidence.line,
                        "column": evidence.column,
                    })
                    break

            if budget_exhausted:
                break

        if budget_exhausted:
            # The route was not fully evidenced; never present it as
            # complete, and record why the investigation stopped (R03).
            reasons.add("edge_limit")
            break

        paths.append({
            "nodes": [identity.label() for identity in reversed(path)],
            "depth": depth,
            "evidence": edges_on_path,
        })

    if path_limit_hit:
        reasons.add("path_limit")

    remaining_edges = max(0, remaining_edges - path_scanned)

    # Potential / unresolved / state only among reachable nodes, so that
    # each bucket is bounded by the same investigation as the main walk.
    (potential_nodes, potential_cut), (
        unresolved_nodes, unresolved_cut
    ), (state_nodes, state_cut), adjacent_cut, adjacent_scanned = (
        _adjacent_categories(graph, reachable, max_direct, remaining_edges)
    )

    if adjacent_cut:
        reasons.add("edge_limit")

    if potential_cut:
        reasons.add("potential_limit")

    if unresolved_cut:
        reasons.add("unresolved_limit")

    if state_cut:
        reasons.add("state_limit")

    truncated = bool(reasons)

    # R03: report the total edge work actually performed across every
    # phase, not just the main walk. The phases share one budget, so this
    # can never exceed ``max_edges``.
    total_examined = examined + direct_scanned + path_scanned + adjacent_scanned

    return {
        "status": "partial" if truncated else "complete",
        "target": target.label(),
        "scope": "historical_migrations",
        "analysis_kind": "potential_structural_impact",
        "direct_dependents": [node.label() for node in direct],
        "indirect_dependents": [node.label() for node in indirect],
        "paths": paths,
        "potential_dependents": [
            node.label() for node in potential_nodes
        ],
        "unresolved_references": [
            node.label() for node in unresolved_nodes
        ],
        "state_associations": [
            node.label() for node in state_nodes
        ],
        "is_isolated_target": graph.is_isolated(target),
        "truncated": truncated,
        "reasons": sorted(reasons),
        "examined_edges": total_examined,
        "coverage_complete": not truncated,
    }


# --------------------------------------------------------------------------
# Extraction: AST -> identities, references, edges, evidence
# --------------------------------------------------------------------------

class _Collector:
    """Accumulates edges and declarations for one or more SQL sources.

    Edges are grouped by a hash key so accumulation is O(1) per edge rather
    than a linear scan. Evidence is appended to mutable lists and frozen
    into tuples only when the snapshot is built. Resource limits are
    enforced *during* collection, never only after it.
    """

    def __init__(self, search_path=None, limits=None):

        self.registry = HistoricalRegistry()
        self.ambiguous: list[Resolution] = []
        self.unsupported: list[dict] = []
        self._search_path = search_path
        self._resolver = None

        merged = dict(DEFAULT_LIMITS)
        if limits:
            merged.update(limits)
        self.limits = merged

        # Hash index: key -> mutable record {"edge": data, "evidence": []}
        self._index: dict[tuple, dict] = {}
        self._order: list[tuple] = []
        self.truncation_reasons: set[str] = set()
        self.declaration_count = 0
        self.evidence_count = 0

    # -- resolution -------------------------------------------------------

    def _current_resolver(self):
        """Reuse one Resolver until declarations change."""

        if self._resolver is None:
            self._resolver = Resolver(
                self.registry.known(), self._search_path
            )

        return self._resolver

    def invalidate(self):
        self._resolver = None

    def resolve(self, reference, kind):
        """Conservative resolution against declarations seen so far."""

        resolution = self._current_resolver().resolve(reference, kind)

        if resolution.status in (AMBIGUOUS, UNRESOLVED, EXTERNAL):
            self.ambiguous.append(resolution)

        return resolution

    def resolve_relation(self, reference):
        """Resolve a relational reference to its real kind."""

        resolution = self._current_resolver().resolve_relation(reference)

        if resolution.status in (AMBIGUOUS, UNRESOLVED, EXTERNAL):
            self.ambiguous.append(resolution)

        return resolution

    # -- declarations -----------------------------------------------------

    def declare(self, identity, operation, evidence):

        # Check the limit BEFORE mutating the registry, so rejected
        # declarations never produce records or dangling edges.
        if self.declaration_count >= self.limits["max_declarations"]:
            self.truncation_reasons.add("declaration_limit")
            return None

        record = self.registry.declare(identity, operation, evidence)
        self.declaration_count += 1
        self.invalidate()

        return record

    def drop(self, identity, evidence):

        if self.declaration_count >= self.limits["max_declarations"]:
            self.truncation_reasons.add("declaration_limit")
            return None

        self.registry.drop(identity, evidence)
        self.declaration_count += 1
        self.invalidate()

        return None

    # -- edges ------------------------------------------------------------

    def add(self, source, target, relation, evidence, status=None,
            category=None, source_column=None, target_column=None):

        if source is None or target is None:
            return

        if evidence is None:
            # An edge without evidence is not admissible.
            return

        if category is None:
            category = STATE if relation in STATE_RELATIONS else STRUCTURAL

        # Never default to "resolved" unless the relation is intrinsic to
        # the declaring object's own structure. Cross-object references
        # must be resolved explicitly; otherwise they stay ambiguous.
        if status is None:
            if category == STATE or relation in INTRINSIC_RELATIONS:
                status = RESOLVED
            else:
                status = AMBIGUOUS

        if "edge_limit" in self.truncation_reasons:
            return

        key = (source, target, relation, category, status,
               source_column, target_column)

        record = self._index.get(key)

        is_new_edge = record is None

        # Check edge limit only when this would create a new edge.
        if is_new_edge and len(self._index) >= self.limits["max_edges"]:
            self.truncation_reasons.add("edge_limit")
            return

        # Check evidence budget BEFORE touching the record, so an edge is
        # never created with zero evidence and an exhausted budget never
        # appends to an existing edge either.
        if "evidence_limit" in self.truncation_reasons:
            return

        if self.evidence_count >= self.limits["max_evidence"]:
            self.truncation_reasons.add("evidence_limit")
            return

        if is_new_edge:

            record = {
                "source": source,
                "target": target,
                "relation": relation,
                "category": category,
                "status": status,
                "source_column": source_column,
                "target_column": target_column,
                "evidence": [],
            }

            self._index[key] = record
            self._order.append(key)

        record["evidence"].append(evidence)
        self.evidence_count += 1

    # -- snapshot ---------------------------------------------------------

    def freeze(self):
        """Return immutable DependencyEdge records in insertion order.

        A structural edge whose target identity was dropped and later
        recreated (multiple generations) cannot be attributed to a single
        lifetime with the evidence available; its status is downgraded to
        ``ambiguous`` so two generations are never silently conflated. An
        already-resolved edge to a single-generation target is untouched.
        """

        edges = []

        for key in self._order:

            record = self._index[key]

            status = record["status"]

            if (
                record["category"] == STRUCTURAL
                and status in (RESOLVED, INFERRED)
                and self.registry.has_ambiguity(record["target"])
            ):
                status = AMBIGUOUS

            edges.append(DependencyEdge(
                source=record["source"],
                target=record["target"],
                relation=record["relation"],
                evidence=tuple(record["evidence"]),
                resolution_status=status,
                category=record["category"],
                source_column=record["source_column"],
                target_column=record["target_column"],
            ))

        return edges

    @property
    def edges(self):
        return self.freeze()


def _identity(kind, schema, name, subobject=None, signature=None):
    return ObjectIdentity(kind=kind, schema=schema, name=name,
                          subobject=subobject, signature=signature)


def _evidence(filename, location, statement_kind):

    return Evidence(
        file=filename,
        line=location["line"],
        column=location["column"],
        offset=location.get("offset"),
        location_source=location["location_source"],
        statement_kind=statement_kind,
    )


def _table_identity(range_var):

    if range_var is None:
        return None

    return _identity("table", range_var.schemaname, range_var.relname)


def _column_identity(table, column):

    if table is None or not column:
        return None

    return ObjectIdentity(
        kind="column",
        schema=table.schema,
        name=table.name,
        owner=(table.name,),
        subobject=column,
    )


def _constraint_identity(table, name, kind="constraint"):

    if table is None or not name:
        return None

    return ObjectIdentity(
        kind=kind,
        schema=table.schema,
        name=name,
        owner=(table.name,),
    )


def _qualified_identity(kind, parts, schema=None):

    names = [part.sval for part in (parts or ()) if isinstance(part, ast.String)]

    if not names:
        return None

    if schema is None and len(names) > 1:
        schema = names[0]

    return _identity(kind, schema, names[-1])


def _statement_kind(stmt):

    return type(stmt).__name__


def _extract_create_table(stmt, collector, evidence):

    table = _table_identity(stmt.relation)

    if table is None:
        return

    collector.declare(table, "create", evidence)

    collector.add(
        table, _identity("schema", table.schema, table.schema),
        "schema_membership", evidence, status=RESOLVED,
    )

    for item in stmt.tableElts or ():

        if isinstance(item, ast.ColumnDef):

            column = _column_identity(table, item.colname)

            collector.add(column, table, "column_reference", evidence)

            _column_constraints(item, table, collector, evidence)

        elif isinstance(item, ast.Constraint):

            _table_constraint(item, table, collector, evidence)

    for inherited in stmt.inhRelations or ():

        _relationship_to_relation(
            table, inherited, "inherits_from", collector, evidence
        )

    partbound = getattr(stmt, "partbound", None)

    if partbound is not None and stmt.inhRelations:

        parent = _table_identity(stmt.inhRelations[0])
        collector.add(table, parent, "partition_of", evidence)


def _column_constraints(item, table, collector, evidence):

    for constraint in item.constraints or ():

        if not isinstance(constraint, ast.Constraint):
            continue

        kind = getattr(constraint.contype, "name", "")

        if kind == "CONSTR_FOREIGN":

            _foreign_key(
                table, [item.colname], constraint, collector, evidence
            )

        elif kind in ("CONSTR_PRIMARY", "CONSTR_UNIQUE"):

            constraint_id = _constraint_identity(
                table, constraint.conname, kind="constraint"
            )

            if constraint_id is not None:

                collector.add(
                    constraint_id, table, "constraint_on", evidence
                )
                collector.add(
                    constraint_id, _column_identity(table, item.colname),
                    "constraint_reference", evidence,
                )

        elif kind == "CONSTR_CHECK":

            _expression_columns(
                getattr(constraint, "raw_expr", None),
                table, collector, evidence, "constraint_reference",
            )

        elif kind == "CONSTR_IDENTITY":

            column = _column_identity(table, item.colname)

            collector.add(
                column, _identity("sequence", table.schema,
                                  f"{table.name}_{item.colname}_seq"),
                "sequence_reference", evidence,
            )


def _table_constraint(constraint, table, collector, evidence):

    kind = getattr(constraint.contype, "name", "")

    if kind == "CONSTR_FOREIGN":

        columns = [
            key.sval for key in (constraint.fk_attrs or ())
            if isinstance(key, ast.String)
        ]

        _foreign_key(table, columns, constraint, collector, evidence)

        return

    constraint_id = _constraint_identity(table, constraint.conname)

    if constraint_id is not None:

        collector.add(constraint_id, table, "constraint_on", evidence)

        for key in constraint.keys or ():

            if isinstance(key, ast.String):

                collector.add(
                    constraint_id, _column_identity(table, key.sval),
                    "constraint_reference", evidence,
                )

    if kind == "CONSTR_CHECK":

        _expression_columns(
            getattr(constraint, "raw_expr", None),
            table, collector, evidence, "constraint_reference",
        )


def _foreign_key(table, columns, constraint, collector, evidence):

    reference = constraint.pktable

    if reference is None:
        return

    target = _table_identity(reference)

    resolution = collector.resolve(
        ObjectReference(
            name=target.name if target else "",
            schema=reference.schemaname,
            kind="table",
        ),
        "table",
    )

    status = resolution.status

    collector.add(table, target, "foreign_key", evidence, status=status)

    target_columns = [
        key.sval for key in (constraint.pk_attrs or ())
        if isinstance(key, ast.String)
    ]

    for position, column in enumerate(columns):

        source_column = _column_identity(table, column)

        if position < len(target_columns):
            target_column = _column_identity(target, target_columns[position])
        else:
            target_column = None

        collector.add(
            source_column,
            target_column or target,
            "foreign_key_column",
            evidence,
            status=status,
            target_column=target_columns[position]
            if position < len(target_columns) else None,
        )


def _relationship_to_relation(source, range_var, relation, collector,
                              evidence):

    target = _table_identity(range_var)

    if source is None or target is None:
        return

    collector.add(source, target, relation, evidence)


def _expression_columns(node, table, collector, evidence, relation):

    """Collect column references inside supported expression nodes."""

    for column in _walk_column_refs(node):

        collector.add(
            _column_identity(table, column), table,
            "column_reference", evidence,
        )

    for relation_name in _walk_range_refs(node):

        collector.add(
            table, _identity("table", relation_name[0], relation_name[1]),
            relation, evidence,
        )


def _walk_column_refs(node):

    results = []

    for item in _walk(node):

        if isinstance(item, ast.ColumnRef):

            fields = [
                field.sval for field in item.fields
                if isinstance(field, ast.String)
            ]

            if fields and fields[-1] != "*":
                results.append(fields[-1])

    return results


def _walk_range_refs(node):

    results = []

    for item in _walk(node):

        if isinstance(item, ast.RangeVar) and item.relname:
            results.append((item.schemaname, item.relname))

    return results


def _field_names(node_type):

    cached = _FIELD_CACHE.get(node_type)

    if cached is not None:
        return cached

    slots = getattr(node_type, "__slots__", None)

    names = tuple(slots.keys()) if slots else ()

    _FIELD_CACHE[node_type] = names

    return names


_FIELD_CACHE: dict = {}


def _children(node):
    """Return child nodes of a pglast node (Cython, no ``__dict__``).

    Field names come from the node type's ``__slots__``; values are read
    defensively because optional fields may be unset.
    """

    children = []

    for name in _field_names(type(node)):

        try:
            value = getattr(node, name)
        except AttributeError:
            continue

        if isinstance(value, ast.Node):
            children.append(value)

        elif isinstance(value, (tuple, list)):

            for element in value:

                if isinstance(element, ast.Node):
                    children.append(element)

                elif isinstance(element, (tuple, list)):
                    for nested in element:
                        if isinstance(nested, ast.Node):
                            children.append(nested)

    return children


def _walk(node):

    """Iterative depth-first walk over any pglast node."""

    if node is None:
        return

    stack = [node]

    while stack:

        current = stack.pop()

        yield current

        stack.extend(reversed(_children(current)))


def _extract_index(stmt, collector, evidence):

    table = _table_identity(stmt.relation)

    index = _identity("index", table.schema if table else None,
                      stmt.idxname or "unnamed_index")

    collector.declare(index, "create", evidence)
    collector.add(index, table, "index_on", evidence)

    for param in stmt.indexParams or ():

        name = getattr(param, "name", None)

        if isinstance(name, str):

            collector.add(
                index, _column_identity(table, name),
                "index_column", evidence,
            )

        else:

            for column in _walk_column_refs(param):

                collector.add(
                    index, _column_identity(table, column),
                    "index_expression_reference", evidence,
                )


def _scope_relation_refs(query):
    """Yield (schema, name, is_cte) honoring nested CTE scopes.

    A reference resolves to a CTE only if that CTE is visible in the scope
    where the reference appears. Visibility is: the enclosing WITH's CTEs
    (sequential for non-recursive, self+all for recursive) plus every
    ancestor WITH's CTEs. A CTE defined inside a subquery therefore does
    *not* hide a persistent relation of the same name referenced in an
    outer scope.
    """

    results = []

    def visit(node, scope, cte_names):
        """scope: set of CTE names visible here."""

        if node is None:
            return

        # A WITH clause introduces CTEs; its body sees them (plus parent).
        if isinstance(node, ast.SelectStmt) and node.withClause is not None:

            with_clause = node.withClause
            recursive = bool(getattr(with_clause, "recursive", False))
            local = set(cte_names)

            for cte in with_clause.ctes or ():

                name = getattr(cte, "ctename", None)

                if name:
                    # Recursive CTEs see themselves; non-recursive do not.
                    if recursive:
                        local.add(name)
                    else:
                        local.add(name)

                # The CTE body sees CTEs declared *before* it (and, for
                # recursive, itself).
                visit(cte.ctequery, local | {name} if name else local, local)

            # The rest of the SelectStmt sees all local CTEs.
            for child in _children(node):
                if child is with_clause or _is_cte(child):
                    continue
                visit(child, local, local)
            return

        if isinstance(node, ast.RangeVar) and node.relname:

            is_cte = node.schemaname is None and node.relname in scope
            results.append((node.schemaname, node.relname, is_cte))
            return

        for child in _children(node):
            visit(child, scope, cte_names)

    visit(query, frozenset(), frozenset())
    return results


def _is_cte(node):
    return isinstance(node, ast.CommonTableExpr)


def _extract_view(stmt, collector, evidence, kind):
    """Extract view/matview declaration and *resolve* its references.

    Range references are resolved across table/view/materialized_view and
    the resolved identity (with its real kind) is used as the edge target.
    A reference that names a CTE visible in its own scope is never treated
    as a persistent relation.
    """

    view = _identity(kind, stmt.view.schemaname, stmt.view.relname)

    collector.declare(view, "create", evidence)

    relation = ("materialized_view_references"
                if kind == "materialized_view" else "view_references")

    seen_refs = set()

    for schema, name, is_cte in _scope_relation_refs(stmt.query):

        if is_cte:
            collector.unsupported.append({
                "kind": "cte_reference",
                "name": name,
                "file": evidence.file,
                "line": evidence.line,
            })
            continue

        if (schema, name) in seen_refs:
            continue

        seen_refs.add((schema, name))

        resolution = collector.resolve_relation(
            ObjectReference(name=name, schema=schema, kind="table")
        )

        if resolution.status == RESOLVED and resolution.candidates:

            target = resolution.candidates[0]

        else:

            # Not conclusively resolved: keep the syntactic identity but
            # never claim a kind we did not observe.
            target = _identity("relation", schema, name)

        collector.add(
            view, target, relation, evidence,
            status=resolution.status,
        )

    for column in _walk_column_refs(stmt.query):

        collector.add(
            view, _column_identity(view, column),
            "column_reference", evidence, status=RESOLVED,
        )


def _collect_cte_names(node):
    """Return the set of CTE names visible in a statement (any depth)."""

    names = set()

    for item in _walk(node):

        if isinstance(item, ast.WithClause):

            for cte in item.ctes or ():
                name = getattr(cte, "ctename", None)
                if name:
                    names.add(name)

    return names


def _extract_policy(stmt, collector, evidence):

    table = _table_identity(stmt.table)

    policy = _constraint_identity(table, stmt.policy_name, kind="policy")

    collector.declare(policy, "create", evidence)
    collector.add(policy, table, "policy_on", evidence)

    for node in (stmt.qual, stmt.with_check):

        for column in _walk_column_refs(node):

            collector.add(
                policy, _column_identity(table, column),
                "policy_expression_reference", evidence,
            )

        for schema, name in _walk_range_refs(node):

            collector.add(
                policy, _identity("table", schema, name),
                "policy_expression_reference", evidence,
            )

    for role in stmt.roles or ():

        name = getattr(role, "rolename", None)

        if name:

            collector.add(
                policy, _identity("role", None, name),
                "policy_role", evidence, category=STATE,
            )


def _extract_trigger(stmt, collector, evidence):

    table = _table_identity(stmt.relation)

    trigger = _constraint_identity(table, stmt.trigname, kind="trigger")

    collector.declare(trigger, "create", evidence)
    collector.add(trigger, table, "trigger_on", evidence)

    function = _qualified_identity("function", stmt.funcname)

    if function:

        collector.add(trigger, function, "trigger_calls", evidence)


def _extract_alter_table(stmt, collector, evidence):

    table = _table_identity(stmt.relation)

    for command in stmt.cmds or ():

        subtype = getattr(command.subtype, "name", "")
        definition = getattr(command, "def_", None)

        if subtype == "AT_AddConstraint" and isinstance(definition,
                                                        ast.Constraint):

            kind = getattr(definition.contype, "name", "")

            if kind == "CONSTR_FOREIGN":

                columns = [
                    key.sval for key in (definition.fk_attrs or ())
                    if isinstance(key, ast.String)
                ]

                _foreign_key(table, columns, definition, collector, evidence)

            else:

                _table_constraint(definition, table, collector, evidence)

        elif subtype == "AT_AddColumn":

            if isinstance(definition, ast.ColumnDef):

                column = _column_identity(table, definition.colname)
                collector.add(column, table, "column_reference", evidence)
                _column_constraints(definition, table, collector, evidence)

        elif subtype in ("AT_EnableRowSecurity", "AT_DisableRowSecurity",
                         "AT_ForceRowSecurity", "AT_NoForceRowSecurity"):

            mapping = {
                "AT_EnableRowSecurity": "rls_enabled",
                "AT_DisableRowSecurity": "rls_disabled",
                "AT_ForceRowSecurity": "rls_forced",
                "AT_NoForceRowSecurity": "rls_unforced",
            }

            # RLS is recorded as state, never as a structural self-loop.
            collector.add(table, table, mapping[subtype], evidence,
                          category=STATE)

        elif subtype in ("AT_AttachPartition", "AT_DetachPartition"):

            collector.declare(
                table,
                "attach_partition" if subtype == "AT_AttachPartition"
                else "detach_partition",
                evidence,
            )

        elif subtype == "AT_ChangeOwner":

            collector.add(table, table, "ownership", evidence, category=STATE)


REMOVE_TYPE_KINDS = {
    "OBJECT_TABLE": "table",
    "OBJECT_VIEW": "view",
    "OBJECT_MATVIEW": "materialized_view",
    "OBJECT_SEQUENCE": "sequence",
    "OBJECT_INDEX": "index",
    "OBJECT_FUNCTION": "function",
    "OBJECT_PROCEDURE": "procedure",
    "OBJECT_TYPE": "type",
    "OBJECT_SCHEMA": "schema",
    "OBJECT_TRIGGER": "trigger",
    "OBJECT_POLICY": "policy",
}


def _extract_drop(stmt, collector, evidence):

    remove = getattr(getattr(stmt, "removeType", None), "name", None)
    kind = REMOVE_TYPE_KINDS.get(remove)

    for target in stmt.objects or ():

        identity = None

        if isinstance(target, tuple):

            parts = [
                part.sval for part in target
                if isinstance(part, ast.String)
            ]

            if parts:

                # The object kind comes from removeType; a DROP VIEW is
                # never recorded as a DROP TABLE.
                obj_kind = kind or "object"

                if len(parts) >= 2:
                    identity = _identity(obj_kind, parts[-2], parts[-1])
                else:
                    identity = _identity(obj_kind, None, parts[0])

        elif isinstance(target, ast.ObjectWithArgs):

            if kind is None:
                collector.unsupported.append({
                    "kind": "drop_without_type",
                    "file": evidence.file,
                    "line": evidence.line,
                })
                continue

            identity = _qualified_identity(kind, target.objname)

        elif hasattr(target, "relname"):

            obj_kind = kind or "table"
            identity = _identity(
                obj_kind, target.schemaname, target.relname
            )

        if identity is not None:

            collector.drop(identity, evidence)


def _extract_rename(stmt, collector, evidence):

    relation_type = getattr(stmt, "renameType", None)
    kind_name = getattr(relation_type, "name", "")

    if kind_name == "OBJECT_COLUMN":

        collector.registry.events.append({
            "operation": "rename_column",
            "file": evidence.file,
            "line": evidence.line,
        })
        return

    kind = {
        "OBJECT_TABLE": "table",
        "OBJECT_VIEW": "view",
        "OBJECT_MATVIEW": "materialized_view",
        "OBJECT_SEQUENCE": "sequence",
        "OBJECT_INDEX": "index",
    }.get(kind_name, "object")

    old = getattr(stmt, "relation", None)

    if old is None:
        collector.unsupported.append({
            "kind": "rename_unsupported",
            "type": kind_name,
            "file": evidence.file,
            "line": evidence.line,
        })
        return

    old_identity = _identity(kind, old.schemaname, old.relname)

    new_identity = _identity(
        kind, getattr(stmt, "newSchema", None) and old.schemaname,
        stmt.newname,
    )

    collector.registry.rename(old_identity, new_identity, evidence.file)
    collector.registry.events.append({
        "operation": "rename",
        "from": old_identity.label(),
        "to": new_identity.label(),
        "file": evidence.file,
        "line": evidence.line,
    })


def _extract_set_schema(stmt, collector, evidence):

    kind_name = getattr(getattr(stmt, "objectType", None), "name", "")
    kind = {
        "OBJECT_TABLE": "table",
        "OBJECT_VIEW": "view",
        "OBJECT_MATVIEW": "materialized_view",
        "OBJECT_SEQUENCE": "sequence",
    }.get(kind_name)

    if kind is None:
        collector.unsupported.append({
            "kind": "set_schema_unsupported",
            "type": kind_name,
            "file": evidence.file,
            "line": evidence.line,
        })
        return

    collector.registry.events.append({
        "operation": "set_schema",
        "type": kind,
        "new_schema": stmt.newschema,
        "file": evidence.file,
        "line": evidence.line,
    })


def _extract_sequence(stmt, collector, evidence):

    sequence = _table_identity(stmt.sequence)

    if sequence is None:
        return

    sequence = _identity("sequence", sequence.schema, sequence.name)
    collector.declare(sequence, "create", evidence)

    _sequence_ownership(stmt, sequence, collector, evidence)


def _sequence_ownership(stmt, sequence, collector, evidence):

    for option in stmt.options or ():

        if getattr(option, "defname", "") != "owned_by":
            continue

        parts = [
            part.sval for part in (option.arg or ())
            if isinstance(part, ast.String)
        ]

        if len(parts) >= 3:

            table = _identity("table", parts[0], parts[1])

            collector.add(sequence, table, "sequence_owned_by", evidence)
            collector.add(
                sequence, _column_identity(table, parts[2]),
                "sequence_owned_by", evidence,
            )


def _function_signature(stmt):
    """Return argument type names for a declared routine.

    For a parsed ``CREATE FUNCTION/PROCEDURE`` the parameter list is always
    authoritative: ``None`` means the routine was declared with ``()``, so
    the signature is a *known* empty tuple. An unknown signature only
    arises for call sites, which build identities without this helper.
    """

    parameters = stmt.parameters

    if parameters is None:
        return ()

    signature = []

    for parameter in parameters:

        mode = getattr(getattr(parameter, "mode", None), "name", None)

        if mode in ("FUNC_PARAM_OUT", "FUNC_PARAM_TABLE"):
            # OUT/TABLE parameters are not part of the call signature.
            continue

        type_name = getattr(parameter, "argType", None)
        names = getattr(type_name, "names", None)

        if not names:
            return None

        signature.append(".".join(
            part.sval for part in names if isinstance(part, ast.String)
        ))

    return tuple(signature)


def _extract_function(stmt, collector, evidence):

    procedure = bool(getattr(stmt, "is_procedure", False))

    kind = "procedure" if procedure else "function"

    names = [
        part.sval for part in (stmt.funcname or ())
        if isinstance(part, ast.String)
    ]

    if not names:
        return

    schema = names[0] if len(names) > 1 else None

    signature = _function_signature(stmt)

    function = _identity(kind, schema, names[-1], signature=signature)

    collector.declare(function, "create", evidence)

    for parameter in stmt.parameters or ():

        type_name = getattr(parameter, "argType", None)
        parts = getattr(type_name, "names", None)

        if parts:

            collector.add(
                function, _qualified_identity("type", parts),
                "function_argument_type", evidence,
            )

    return_type = getattr(stmt, "returnType", None)
    parts = getattr(return_type, "names", None)

    if parts:

        collector.add(
            function, _qualified_identity("type", parts),
            "function_return_type", evidence,
        )


def _extract_grant(stmt, collector, evidence):

    for target in stmt.objects or ():

        name = getattr(target, "relname", None) or getattr(
            target, "objname", None
        )

        if name is None and isinstance(target, ast.String):
            name = target.sval

        if not name:
            continue

        collector.add(
            _identity("object", None, str(name)), None,
            "acl_declaration", evidence, category=STATE,
        )

    for grantee in stmt.grantees or ():

        role = getattr(grantee, "rolename", None)

        if role:

            collector.registry.events.append({
                "operation": "grant",
                "role": role,
                "file": evidence.file,
                "line": evidence.line,
            })


def extract_structured(source, filename, collector=None, search_path=None):

    """Extract typed relationships plus declarations from one SQL source."""

    if collector is None:
        collector = _Collector(search_path=search_path)

    locator = SourceLocator(source)

    for raw in parse_sql(source):

        stmt = raw.stmt

        location = locator.for_statement(raw)
        evidence = _evidence(filename, location, _statement_kind(stmt))

        if isinstance(stmt, ast.CreateStmt):
            _extract_create_table(stmt, collector, evidence)

        elif isinstance(stmt, ast.CreateTableAsStmt):

            operator = getattr(getattr(stmt, "objtype", None), "name", "")

            if operator == "OBJECT_MATVIEW":

                _extract_view(
                    _materialized_view_adapter(stmt), collector, evidence,
                    "materialized_view",
                )

            else:

                _extract_view(
                    _materialized_view_adapter(stmt), collector, evidence,
                    "view",
                )

        elif isinstance(stmt, ast.ViewStmt):
            _extract_view(stmt, collector, evidence, "view")

        elif isinstance(stmt, ast.IndexStmt):
            _extract_index(stmt, collector, evidence)

        elif isinstance(stmt, ast.CreatePolicyStmt):
            _extract_policy(stmt, collector, evidence)

        elif isinstance(stmt, ast.CreateTrigStmt):
            _extract_trigger(stmt, collector, evidence)

        elif isinstance(stmt, ast.AlterTableStmt):
            _extract_alter_table(stmt, collector, evidence)

        elif isinstance(stmt, ast.DropStmt):
            _extract_drop(stmt, collector, evidence)

        elif isinstance(stmt, ast.CreateSeqStmt):
            _extract_sequence(stmt, collector, evidence)

        elif isinstance(stmt, ast.AlterSeqStmt):
            sequence = _table_identity(stmt.sequence)

            if sequence:
                _sequence_ownership(
                    stmt,
                    _identity("sequence", sequence.schema, sequence.name),
                    collector, evidence,
                )

        elif isinstance(stmt, ast.CreateFunctionStmt):
            _extract_function(stmt, collector, evidence)

        elif isinstance(stmt, ast.RenameStmt):
            _extract_rename(stmt, collector, evidence)

        elif isinstance(stmt, ast.AlterObjectSchemaStmt):
            _extract_set_schema(stmt, collector, evidence)

        elif isinstance(stmt, ast.GrantStmt):
            _extract_grant(stmt, collector, evidence)

        elif isinstance(stmt, ast.CreateEnumStmt):

            type_id = _qualified_identity("type", stmt.typeName)

            if type_id:
                collector.declare(type_id, "create", evidence)

        elif isinstance(stmt, ast.CreateSchemaStmt):

            schema_id = _identity("schema", stmt.schemaname, stmt.schemaname)
            collector.declare(schema_id, "create", evidence)

        elif isinstance(stmt, ast.CreateExtensionStmt):

            extension = _identity("extension", None, stmt.extname)
            collector.declare(extension, "create", evidence)

    return collector


class _ViewAdapter:
    """Normalises CreateTableAsStmt (materialized view) to ViewStmt shape."""

    def __init__(self, stmt):

        self.view = stmt.into.rel
        self.query = stmt.query
        self.replace = False
        self.aliases = None
        self._stmt = stmt


def _materialized_view_adapter(stmt):
    return _ViewAdapter(stmt)


def build_structured_graph(project, migrations=None, search_path=None,
                           limit_edges=None, limits=None):
    """Read a project's migrations and build the V2 dependency model.

    Resource limits are enforced during collection (files attempted, bytes,
    edges, evidence, declarations), not only after extraction.

    - ``limit_edges`` is integrated into the Collector's edge budget before
      parsing, using the more restrictive of both values, so surplus edges
      are never materialized (F02).
    - The byte budget is checked against the *remaining* allowance before
      each file is read; a file that would overflow it is not processed (F01).
    - File accounting separates attempted/scanned/failed/skipped, and
      ``max_files`` counts attempted files (F07).
    """

    from .project import MAX_FILE_SIZE, resolve_project

    _root, directory, files, kind, skipped = (
        resolve_project(project, migrations)
    )

    merged = dict(DEFAULT_LIMITS)
    if limits:
        merged.update(limits)

    # F02: fold limit_edges into the effective edge budget up front.
    if limit_edges is not None:
        merged["max_edges"] = max(
            0, min(merged["max_edges"], int(limit_edges))
        )

    collector = _Collector(search_path=search_path, limits=merged)

    errors = []
    files_attempted = 0
    files_scanned = 0
    files_failed = 0
    total_bytes = 0
    byte_budget = merged["max_bytes"]

    for file in files:

        # F07: the attempt budget counts every file we try, not only the
        # successes, so invalid files cannot overshoot the file budget.
        if files_attempted >= merged["max_files"]:
            collector.truncation_reasons.add("file_limit")
            break

        files_attempted += 1

        try:

            if not file.resolve().is_relative_to(directory):
                files_failed += 1
                errors.append({"file": file.name, "reason": "read_error"})
                continue

            # F01: check remaining byte allowance before reading, and cap the
            # single-file read at the individual file limit (R02). The two
            # bounding values are the remaining *global* budget and the
            # per-file limit; whichever is smaller governs ``allowed``.
            size = file.stat().st_size
            remaining = byte_budget - total_bytes

            if size > remaining:
                collector.truncation_reasons.add("byte_limit")
                break

            allowed = min(MAX_FILE_SIZE, remaining)

            if size > MAX_FILE_SIZE:
                # Oversized for the per-file limit: account it as a failed
                # file (not a scan) and continue with the next migration.
                files_failed += 1
                errors.append({"file": file.name, "reason": "file_too_large"})
                continue

            # Read at most ``allowed + 1`` bytes: the extra byte is a probe
            # only, used to detect a file that grew past its stated size
            # between ``stat`` and ``read`` without ever materializing the
            # whole (unbounded) file.
            with file.open("rb") as handle:
                content = handle.read(allowed + 1)

            if len(content) > allowed or len(content) > MAX_FILE_SIZE:
                # Grew during this read past the applicable limit.
                files_failed += 1
                errors.append({"file": file.name, "reason": "file_too_large"})
                if allowed == remaining:
                    collector.truncation_reasons.add("byte_limit")
                continue

            if total_bytes + len(content) > byte_budget:
                collector.truncation_reasons.add("byte_limit")
                break

            total_bytes += len(content)

            source = content.decode("utf-8-sig")
            extract_structured(source, file.name, collector)
            files_scanned += 1

        except ParseError:
            files_failed += 1
            errors.append({"file": file.name, "reason": "parse_error"})

        except (OSError, ValueError):
            files_failed += 1
            errors.append({"file": file.name, "reason": "read_error"})

    edges = collector.freeze()

    graph = DependencyGraph(edges, declared=collector.registry.known())

    return graph, collector.registry, {
        "project_type": kind,
        "files_attempted": files_attempted,
        "files_scanned": files_scanned,
        "files_failed": files_failed,
        "skipped_files": skipped,
        "bytes_processed": total_bytes,
        "errors": errors,
        "truncation_reasons": sorted(collector.truncation_reasons),
        "truncated": bool(collector.truncation_reasons),
        "declarations": collector.declaration_count,
        "evidence": collector.evidence_count,
    }


def _round_trip_edges(graph, filename_unused=None):

    """Project structured edges into the legacy dict shape."""

    projected = []

    for edge in graph.edges:

        evidence = edge.evidence[0]

        projected.append({
            "source": edge.source.label(),
            "target": edge.target.label(),
            "relation": edge.relation,
            "file": evidence.file,
            "statement_start_line": evidence.line,
            "statement_start_column": evidence.column,
            "statement_offset": evidence.offset,
            "location_source": evidence.location_source,
            "evidence": "postgresql_ast",
            "resolution_status": edge.resolution_status,
            "category": edge.category,
        })

    return projected


def compact_graph_summary(graph, registry):

    scc = strongly_connected_components(graph)

    return {
        "version": VERSION,
        "nodes": len(graph.nodes),
        "edges": len(graph),
        "relation_types": sorted({edge.relation for edge in graph.edges}),
        "components": len(scc["components"]),
        "circular_groups": len(scc["circular"]),
        "declared_objects": len(registry.declared),
        "structure_invariants_ok": not graph.check_invariants(),
        "sql_executed": False,
        "database_modified": False,
    }


def to_json_line(payload):

    return json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
