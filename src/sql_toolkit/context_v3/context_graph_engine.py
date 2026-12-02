"""Context Graph engine (Context Optimizer V3, Core 03).

Pipeline:

    TaskReport (Core 01) + optional RelevanceReport (Core 02)
        -> expansion policy chosen by task intent
        -> seeds (explicit targets, mandatory units, top ranked candidates)
        -> bounded walk over the existing Dependency Graph V2
           (one shared budget, both directions when the policy asks)
        -> related units with depth, relationship and path
        -> ContextGraphReport

What this core does **not** do: it selects no final context, compresses
nothing and counts no tokens. ``context_selected`` stays false.

Rules enforced in the code below:

- The graph is the one Core 02 built. If a Core 02 report is supplied it
  carries the graph it used; only when no report is supplied is the graph
  built once, through the same Motor 02 extractor.
- Every edge examined is charged to one ``_Usage`` counter, together with
  nodes, seeds, paths, relationships and total work. The budget is never
  restarted for a second seed.
- A discovered relationship never becomes a mandatory requirement. Mandatory
  status only follows a Core 01 ``MANDATORY`` requirement.
- Hard limits (``max_results``, ``max_relationships``, ``max_nodes``,
  ``max_edges``) are never exceeded. What does not fit is reported as a
  truncation or as an unfulfilled mandatory unit, never silently dropped.
"""

import time

from . import context_graph_adapter as adapter
from . import expansion_policy
from .context_graph_model import (
    ContextGraphReport,
    ExpandedContextUnit,
    ExpansionPolicy,
    ExpansionSeed,
    GraphContextCoverage,
    GraphContextLimits,
)
from .limits import TaskV3Error
from .relevance_corpus import build_corpus
from .relevance_model import RelevanceReport
from .task_model import TaskPriority, TaskReport

#: Seed precedence: an explicit target seeds before a mandatory unit, which
#: seeds before a ranked candidate.
_SEED_ORDER = {
    "explicit_target": 0,
    "mandatory_context": 1,
    "task_requirement": 2,
    "ranked_candidate": 3,
}

#: How many optionally-ranked units may become seeds on their own. A high
#: score alone never causes expansion of an arbitrary number of candidates.
_MAX_RANKED_SEEDS = 3

#: Unit kinds a seed may be. A column, index, constraint or schema is
#: reachable *from* an object; it is not itself a starting point, because
#: seeding every column would multiply one expansion per column of one table.
_SEEDABLE_KINDS = frozenset({
    "table",
    "view",
    "materialized_view",
    "function",
    "policy",
    "sequence",
    "type",
    "trigger",
})

class ContextGraphEngine:
    """Expand a ranking into related, justified context units."""

    def __init__(self, limits=None):
        self.limits = GraphContextLimits() if limits is None else limits

        if not isinstance(self.limits, GraphContextLimits):
            raise TypeError("GraphContextLimits required")

    # -- public API -----------------------------------------------------

    def expand(self, task, migrations=None, *, relevance=None,
               limits=None, depth=None, policy=None):
        """Return a :class:`ContextGraphReport`.

        ``task`` is a Core 01 :class:`TaskReport`. ``migrations`` is the
        ordered ``(filename, source)`` history and is required unless the
        graph is available from ``relevance``. ``relevance`` is an optional
        Core 02 report, used for its ranking and its graph. ``depth`` can
        lower, never raise, the policy's depth bound. ``policy`` overrides
        the intent-derived policy, which the benchmark uses to compare
        strategies; it is never chosen from a unit's score.
        """

        if limits is not None and not isinstance(limits, GraphContextLimits):
            raise TypeError("GraphContextLimits required")

        effective = self.limits if limits is None else limits

        classification = (
            task.classification if isinstance(task, TaskReport) else task
        )

        if classification is None:
            raise TaskV3Error("Task classification required")

        if relevance is not None and not isinstance(
            relevance, RelevanceReport
        ):
            raise TaskV3Error("RelevanceReport required")

        started = time.perf_counter()

        used = _Usage()

        policy = (
            expansion_policy.policies_for(classification)
            if policy is None
            else _require_policy(policy)
        )

        effective_depth = expansion_policy.depth_bound(
            classification, policy, depth,
        )

        if not expansion_policy.expansion_enabled(policy):
            return _empty_report(
                classification, policy, used, started,
                reason="expansion_not_requested",
            )

        # -- the graph --------------------------------------------------
        graph, units = _obtain_graph(
            classification, migrations, relevance, used,
        )

        if graph is None:
            return _empty_report(
                classification, policy, used, started,
                reason="graph_not_built",
            )

        # -- seeds ------------------------------------------------------
        seeds, all_units, ambiguous = _select_seeds(
            classification, units, relevance, graph, effective, used,
        )

        if not seeds:
            return _empty_report(
                classification, policy, used, started,
                reason="no_expansion_seed",
                ambiguous=ambiguous,
            )

        # -- traversal --------------------------------------------------
        expanded, relationships, paths = _expand(
            seeds, all_units, graph, policy, effective_depth, effective,
            used,
        )

        expanded = _apply_hard_limits(expanded, effective, used)

        unmet = _unmet_requirements(classification, expanded)

        deferred = _out_of_scope_requirements(classification)

        return _report(
            classification,
            policy,
            seeds,
            expanded,
            relationships,
            paths,
            ambiguous,
            used,
            effective,
            effective_depth,
            started,
            unmet=unmet,
            deferred=deferred,
        )

    # -- convenience ----------------------------------------------------

    @staticmethod
    def with_limits(limits):
        return ContextGraphEngine(limits)


def _require_policy(policy):
    if not isinstance(policy, ExpansionPolicy):
        raise TaskV3Error("ExpansionPolicy required")

    return policy


def _obtain_graph(classification, migrations, relevance, used):
    """Reuse the Core 02 graph when it is available; else build it once."""

    if relevance is not None:
        graph = getattr(relevance, "graph", None)

        if graph is not None:
            return graph, tuple(item.unit for item in relevance.ranked)

    if migrations is None:
        raise TaskV3Error(
            "migrations are required when no relevance report carrying a "
            "graph is supplied"
        )

    corpus = build_corpus(classification, migrations)

    for reason in corpus.truncated:
        used.truncate(reason)

    return corpus.graph, corpus.units


def _select_seeds(classification, units, relevance, graph, limits, used):
    """Choose the objects expansion starts from.

    Only an object that exists as a graph node can seed expansion. A name
    that matches more than one schema, or matches nothing, is recorded as an
    ambiguous identity and never guessed.
    """

    by_key = {unit.identity_key(): unit for unit in units}

    mandatory_ids = {
        requirement.requirement_id
        for requirement in classification.requirements
        if requirement.priority is TaskPriority.MANDATORY
    }

    ranked_flags = {}

    if relevance is not None:
        for item in relevance.ranked:
            ranked_flags[item.unit.identity_key()] = (
                item.mandatory, item.fusion_score,
            )

    options = {}

    def offer(key, origin, score=None):
        if adapter.node_for(graph, key) is None:
            return False

        options.setdefault(key, []).append((origin, score))
        return True

    # 1. Explicit and mandatory target units.
    for target in classification.targets:
        wanted = target.name if target.quoted else _fold(target.name)

        matches = [
            unit for unit in units
            if unit.identity.name == wanted
            and (
                target.schema is None
                or unit.identity.schema == target.schema
            )
        ]

        if target.schema is None and len({
            unit.identity.schema for unit in matches
        }) > 1:
            ambiguous_keys = frozenset(
                unit.identity_key() for unit in matches
            )
        else:
            ambiguous_keys = frozenset()

        for unit in matches:
            key = unit.identity_key()

            if key in ambiguous_keys:
                continue

            mandatory, score = ranked_flags.get(key, (False, None))
            mandatory = mandatory or bool(
                mandatory_ids.intersection(unit.requirement_ids)
            )

            offer(
                key,
                "mandatory_context" if mandatory else "explicit_target",
                score,
            )

    # 2. A mandatory requirement only seeds the units whose *identity* it
    # names. Requirements such as "object_identity" or "direct_dependencies"
    # link every candidate by category; offering those as seeds would start
    # one expansion from every table in the project. Only an
    # ``explicit_target``-scoped requirement contributes a seed here.
    satisfied_by_target = frozenset(
        requirement.requirement_id
        for requirement in classification.requirements
        if requirement.priority is TaskPriority.MANDATORY
        and requirement.target is not None
    )

    for unit in units:
        if not satisfied_by_target.intersection(unit.requirement_ids):
            continue

        if unit.identity.kind not in _SEEDABLE_KINDS:
            continue

        if not _unit_in_targets(unit, classification.targets):
            continue

        offer(unit.identity_key(), "mandatory_context")

    # 3. A bounded number of top ranked candidates, used only when the request
    # produced no explicit or mandatory seed of its own. Adding them beside a
    # named target would expand from a neighbour that the walk can reach
    # anyway, and nothing would then be "discovered".
    ranked_candidates = 0

    if relevance is not None and not options:
        for item in relevance.ranked:
            if ranked_candidates >= _MAX_RANKED_SEEDS:
                break

            if item.unit.identity.kind not in _SEEDABLE_KINDS:
                continue

            if offer(
                item.unit.identity_key(), "ranked_candidate",
                item.fusion_score,
            ):
                ranked_candidates += 1

    seeds = []

    for key in sorted(options, key=_seed_sort_key):
        origin, score = sorted(
            options[key],
            key=lambda item: (_SEED_ORDER[item[0]], -1.0 if item[1] is None
                              else -item[1]),
        )[0]

        seeds.append(ExpansionSeed(
            identity_key=key,
            origin=origin,
            score=score,
            mandatory=origin == "mandatory_context",
        ))

    if len(seeds) > limits.max_seeds:
        seeds = seeds[:limits.max_seeds]
        used.truncate("seeds_limit")

    used.seeds = len(seeds)

    all_units = dict(by_key)

    if relevance is not None:
        for item in relevance.ranked:
            all_units.setdefault(item.unit.identity_key(), item.unit)

    # A unit's key carries a generation and a node does not, so the expansion
    # maps nodes to units through the adapter rather than by dict lookup.
    by_node = adapter.index_units_by_node(graph, all_units.values())

    ambiguous_identities = tuple(sorted({
        *(
            unit.identity_key()
            for unit in units
            if unit.identity.name in _ambiguous_names(units)
            and unit.identity.schema is not None
        ),
    }))

    return tuple(seeds), by_node, ambiguous_identities


def _unit_in_targets(unit, targets):
    for target in targets:
        wanted = target.name if target.quoted else _fold(target.name)

        if unit.identity.name != wanted:
            continue

        if target.schema is not None and (
            unit.identity.schema != target.schema
        ):
            continue

        return True

    return False


def _ambiguous_names(units):
    """Names declared under more than one schema in the same corpus."""

    schemas = {}

    for unit in units:
        if unit.identity.schema is None:
            continue

        schemas.setdefault(unit.identity.name, set()).add(
            unit.identity.schema
        )

    return frozenset(
        name for name, values in schemas.items() if len(values) > 1
    )


def _seed_sort_key(key):
    return key


def _expand(seeds, units, graph, policy, max_depth, limits, used):
    """Run the bounded walk once per seed and direction."""

    relation_filter = set(policy.relations) if policy.relations else None

    discovered = {}
    relationships = {}
    paths = []
    seen_paths = set()

    # Mandatory status belongs to the seed object the request requires, never
    # to everything reachable from it. A dependent discovered while expanding
    # a mandatory table is structurally related; it is not itself mandatory.
    mandatory_seeds = frozenset(
        seed.identity_key for seed in seeds if seed.mandatory
    )

    # The seed objects themselves are part of the context at depth 0: a
    # question about a table needs that table, not only its neighbours.
    for seed in seeds:
        unit = units.get(adapter.node_for(graph, seed.identity_key))

        if unit is None:
            continue

        reason = (
            "explicit_target" if seed.origin == "explicit_target"
            else "mandatory_context" if seed.origin == "mandatory_context"
            else "ranked_candidate"
        )

        discovered[unit.identity_key()] = ExpandedContextUnit(
            unit=unit,
            depth=0,
            reasons=(reason,),
            seed_keys=(seed.identity_key,),
            mandatory=seed.mandatory,
            score=seed.score,
            knowledge=unit.knowledge,
            limitations=_limitations(unit),
        )

    for seed in seeds:
        root = adapter.node_for(graph, seed.identity_key)

        if root is None:
            continue

        for direction in policy.direction.graph_directions():
            if used.edges >= limits.max_edges:
                used.truncate("edges_limit")
                break

            walk = adapter.walk(
                graph,
                root,
                direction,
                relation_filter=relation_filter,
                max_depth=max_depth,
                max_nodes=max(1, limits.max_nodes - used.nodes),
                max_edges=max(1, limits.max_edges - used.edges),
            )

            used.nodes += 1
            used.edges += walk["examined_edges"]
            used.work += walk["examined_edges"] + 1

            for reason in walk["reasons"]:
                used.truncate(reason)

            predecessor = walk["predecessor"]

            for node, depth in walk["results"]:
                unit = units.get(node)

                if unit is None:
                    # A related node the corpus never described (for example
                    # a catalog type) is not invented as a unit. It is counted
                    # separately: it is a fact about the corpus, not a budget
                    # truncation.
                    used.undescribed += 1
                    continue

                if used.nodes >= limits.max_nodes:
                    used.truncate("nodes_limit")
                    break

                if used.work >= limits.max_work:
                    used.truncate("work_limit")
                    break

                used.nodes += 1
                used.work += 1

                path = adapter.path_from_chain(
                    graph, predecessor, root, node, direction,
                    depth=depth,
                    complete=not walk["truncated"],
                    partial_reason=(
                        walk["reasons"][0] if walk["truncated"] else None
                    ),
                )

                if path is None:
                    continue

                if (
                    used.paths < limits.max_paths
                    and path.identity_key() not in seen_paths
                ):
                    seen_paths.add(path.identity_key())
                    paths.append(path)
                    used.paths += 1
                elif used.paths >= limits.max_paths:
                    used.truncate("paths_limit")

                hop_relationships = adapter.chain_relationships(
                    graph, predecessor, root, node, direction,
                )

                for relationship in hop_relationships:
                    relationships.setdefault(
                        relationship.identity_key(), relationship,
                    )

                _merge(
                    discovered,
                    unit=unit,
                    depth=depth,
                    seed_key=seed.identity_key,
                    mandatory=(
                        seed.identity_key in mandatory_seeds
                        and unit.identity_key() == seed.identity_key
                    ),
                    relationships=hop_relationships,
                    path=path,
                )

    expanded = sorted(
        discovered.values(),
        key=lambda item: (
            0 if item.mandatory else 1,
            item.depth,
            item.unit.identity_key(),
        ),
    )

    ordered_relationships = tuple(
        sorted(relationships.values(), key=lambda item: item.identity_key())
    )

    # A mandatory unit is never cut by the *preference* ordering; only the
    # hard result limit in ``_apply_hard_limits`` can remove one, and that is
    # reported. Sorting above already puts them first.
    return tuple(expanded), ordered_relationships, tuple(paths)


def _merge(discovered, *, unit, depth, seed_key, mandatory, relationships,
           path):
    """Merge one discovered unit, preserving every distinct origin."""

    key = unit.identity_key()
    existing = discovered.get(key)

    if existing is None:
        discovered[key] = ExpandedContextUnit(
            unit=unit,
            depth=depth,
            reasons=(
                "mandatory_context" if mandatory
                else "structural_relationship",
            ),
            seed_keys=(seed_key,),
            relationships=tuple(dict.fromkeys(relationships)),
            paths=(path,),
            mandatory=mandatory,
            knowledge=unit.knowledge,
            limitations=_limitations(unit),
        )
        return

    reasons = list(existing.reasons)

    if mandatory and "mandatory_context" not in reasons:
        reasons.append("mandatory_context")

    discovered[key] = ExpandedContextUnit(
        unit=existing.unit,
        depth=min(existing.depth, depth),
        reasons=tuple(reasons),
        seed_keys=tuple(dict.fromkeys((*existing.seed_keys, seed_key))),
        relationships=tuple(dict.fromkeys(
            (*existing.relationships, *relationships)
        )),
        paths=tuple(dict.fromkeys((*existing.paths, path))),
        mandatory=existing.mandatory or mandatory,
        knowledge=existing.knowledge,
        limitations=existing.limitations,
        external_signals=existing.external_signals,
    )


def _apply_hard_limits(units, limits, used):
    if len(units) > limits.max_results:
        units = units[:limits.max_results]
        used.truncate("results_limit")

    return units


def _limitations(unit):
    limitations = []

    if unit.knowledge == "referenced":
        limitations.append("identity_referenced_not_declared")

    if unit.requirement_ids:
        limitations.append("requirement_link_is_by_category")

    return tuple(limitations)


def _unmet_requirements(classification, expanded):
    """Mandatory requirements the expansion should have satisfied but did not.

    A requirement is *expandable* when it names at least one unit kind a graph
    walk can reach. ``graph_coverage`` and ``budget_statement`` are satisfied
    by migration records, not by a neighbour of the seed, so they belong to
    Core 05/08 and are not called unmet here; that is recorded as a
    limitation instead of a gap in the expansion.
    """

    from .relevance_corpus import _REQUIREMENT_KINDS

    satisfied = set()

    for item in expanded:
        satisfied.update(item.unit.requirement_ids)

    unmet = []

    for requirement in classification.requirements:
        if requirement.priority is not TaskPriority.MANDATORY:
            continue

        allowed = _REQUIREMENT_KINDS.get(requirement.category)

        if allowed is not None and (
            not allowed
            or set(allowed).issubset({"migration", "diagnostic"})
        ):
            continue

        if requirement.requirement_id in satisfied:
            continue

        unmet.append(requirement.requirement_id)

    return tuple(unmet)


def _out_of_scope_requirements(classification):
    """Mandatory requirements this core does not attempt to satisfy."""

    from .relevance_corpus import _REQUIREMENT_KINDS

    result = []

    for requirement in classification.requirements:
        if requirement.priority is not TaskPriority.MANDATORY:
            continue

        allowed = _REQUIREMENT_KINDS.get(requirement.category)

        if allowed is not None and (
            not allowed
            or set(allowed).issubset({"migration", "diagnostic"})
        ):
            result.append(requirement.requirement_id)

    return tuple(result)


def _empty_report(classification, policy, used, started, *, reason,
                  ambiguous=()):
    coverage = GraphContextCoverage(
        complete=False,
        reasons=(reason,),
        seeds_examined=used.seeds,
        nodes_examined=used.nodes,
        edges_examined=used.edges,
        paths_built=used.paths,
        units_expanded=0,
        max_depth_reached=0,
        truncations=tuple(used.truncations),
    )

    return ContextGraphReport(
        seeds=(),
        units=(),
        relationships=(),
        paths=(),
        coverage=coverage,
        policies=(policy,),
        unmet_requirements=(),
        ambiguous_identities=tuple(ambiguous),
        resources={
            "seeds": used.seeds,
            "nodes_examined": used.nodes,
            "edges_examined": used.edges,
            "paths": used.paths,
            "relationships": 0,
            "units_expanded": 0,
            "undescribed_relations": used.undescribed,
            "work": used.work,
            "truncations": list(used.truncations),
        },
        duration_ms=int((time.perf_counter() - started) * 1000),
        task_intents=tuple(
            str(item.intent) for item in classification.intents
        ),
    )


def _report(classification, policy, seeds, expanded, relationships, paths,
            ambiguous, used, limits, max_depth, started, *, unmet=(),
            deferred=()):
    truncations = tuple(used.truncations)
    reasons = []

    if truncations:
        reasons.append("truncated")

    if ambiguous:
        reasons.append("ambiguous_identity")

    if unmet:
        reasons.append("unmet_mandatory_requirement")

    if not expanded:
        reasons.append("no_related_units")

    if len(relationships) > limits.max_relationships:
        relationships = relationships[:limits.max_relationships]
        reasons.append("relationships_truncated")

    # A related node the corpus could not describe is a gap in coverage, not
    # a clean result: the compressor downstream must not treat a partial graph
    # as complete.
    if used.undescribed:
        reasons.append("undescribed_relation_omitted")

    coverage = GraphContextCoverage(
        complete=not reasons,
        reasons=tuple(dict.fromkeys(reasons)),
        seeds_examined=used.seeds,
        nodes_examined=used.nodes,
        edges_examined=used.edges,
        paths_built=used.paths,
        units_expanded=len(expanded),
        max_depth_reached=max(
            (item.depth for item in expanded), default=0,
        ),
        truncations=truncations,
    )

    return ContextGraphReport(
        seeds=tuple(seeds),
        units=tuple(expanded),
        relationships=tuple(relationships),
        paths=tuple(paths),
        coverage=coverage,
        policies=(policy,),
        unmet_requirements=tuple(unmet),
        ambiguous_identities=tuple(ambiguous),
        limitations=tuple(
            f"requirement_deferred_to_later_core:{item}"
            for item in deferred
        ),
        resources={
            "seeds": used.seeds,
            "nodes_examined": used.nodes,
            "edges_examined": used.edges,
            "paths": used.paths,
            "relationships": len(relationships),
            "units_expanded": len(expanded),
            "undescribed_relations": used.undescribed,
            "work": used.work,
            "max_depth": max_depth,
            "truncations": list(truncations),
        },
        duration_ms=int((time.perf_counter() - started) * 1000),
        task_intents=tuple(
            str(item.intent) for item in classification.intents
        ),
    )


def _fold(value):
    return value if value is None else value.lower()


class _Usage:
    """One shared counter for the whole expansion."""

    __slots__ = (
        "edges",
        "nodes",
        "paths",
        "seeds",
        "truncations",
        "undescribed",
        "work",
    )

    def __init__(self):
        self.seeds = 0
        self.nodes = 0
        self.edges = 0
        self.paths = 0
        self.work = 0
        self.undescribed = 0
        self.truncations = []

    def truncate(self, reason):
        if reason not in self.truncations:
            self.truncations.append(reason)


def expand_task(task, migrations=None, *, relevance=None, limits=None,
                depth=None):
    """Module-level convenience wrapper."""

    return ContextGraphEngine(limits).expand(
        task, migrations, relevance=relevance, depth=depth,
    )


__all__ = [
    "ContextGraphEngine",
    "expand_task",
]
