"""Relevance & Ranking engine (Context Optimizer V3, Core 02).

Pipeline:

    TaskReport (Core 01)
        -> candidate corpus        (Motor 01 AST + Motor 02 graph, reused)
        -> exact match ranking
        -> BM25 lexical ranking
        -> personalized PageRank   (reverse by default: dependents)
        -> reciprocal rank fusion
        -> RelevanceReport

Every stage shares one budget. No stage restarts it, every examined edge,
posting and comparison is charged, and truncation is reported rather than
hidden. A run that did not converge is reported as ``converged: false``; its
ranking is never presented as a converged solution.
"""

import time
from dataclasses import replace

from . import exact_ranker, graph_ranker, lexical_ranker, rank_fusion
from .limits import TaskV3Error
from .relevance_corpus import (
    attach_requirements,
    build_corpus,
    is_security_task,
)
from .relevance_model import (
    RankedContextUnit,
    RankingSignal,
    RelevanceCoverage,
    RelevanceLimits,
    RelevanceReport,
)
from .task_model import TaskPriority, TaskReport

#: Units of the kinds a security question can be answered from. Used only to
#: decide which direction the structural pass should expand; it never filters
#: the corpus.
_SECURITY_KINDS = frozenset({"policy", "role", "table"})

_DEFAULT_K = 60.0


class RelevanceEngine:
    """Rank candidate context units for one classified task."""

    def __init__(self, limits=None):
        self.limits = RelevanceLimits() if limits is None else limits

        if not isinstance(self.limits, RelevanceLimits):
            raise TypeError("RelevanceLimits required")

    # -- public API -----------------------------------------------------

    def rank(self, task, migrations, *, limits=None, k=None):
        """Return a :class:`RelevanceReport` for ``task``.

        ``task`` is a Core 01 :class:`TaskReport` or its classification.
        ``migrations`` is the ordered ``(filename, source)`` history.
        """

        if limits is not None and not isinstance(limits, RelevanceLimits):
            raise TypeError("RelevanceLimits required")

        effective = self.limits if limits is None else limits

        classification = (
            task.classification if isinstance(task, TaskReport) else task
        )

        if classification is None:
            raise TaskV3Error("Task classification required")

        started = time.perf_counter()

        used = _Usage()

        corpus = build_corpus(
            classification, migrations, limits=effective,
        )

        for reason in corpus.truncated:
            used.truncate(reason)

        units = attach_requirements(
            corpus.units, corpus.requirements_by_unit,
        )

        if len(units) > effective.max_units:
            units = units[:effective.max_units]
            used.truncate("units_limit")

        used.units = len(units)
        used.bytes = sum(
            len(unit.search_text.encode("utf-8")) for unit in units
        )

        if used.bytes > effective.max_bytes:
            used.truncate("bytes_limit")

        if not units:
            return _report(
                (),
                (),
                used,
                classification,
                started,
                reason="no_candidate_units",
            )

        # -- exact match ------------------------------------------------
        exact_keys, exact_scores, target_matches = exact_ranker.exact_ranking(
            classification, units,
        )

        ambiguous_targets = tuple(
            name for name, item in target_matches.items()
            if item["reason"] == "ambiguous"
        )

        exact_signal = RankingSignal(
            name="exact",
            ranking=exact_keys,
            scores=exact_scores,
            notes=tuple(
                f"{name}:{item['reason']}"
                for name, item in sorted(target_matches.items())
            ),
        )

        # -- BM25 -------------------------------------------------------
        query = lexical_ranker.query_terms(classification)
        intent_terms = lexical_ranker.target_terms(classification)

        lexical = lexical_ranker.LexicalRanker(
            k1=1.2, b=0.75,
        )

        lexical_ranking, lexical_scores, lexical_stats = lexical.rank(
            units, query, limits=effective, intent_terms=intent_terms,
        )

        used.edges_examined += lexical_stats.get(
            "postings_examined", 0
        )

        if lexical_stats.get("truncated"):
            used.truncate("postings_limit")

        lexical_signal = RankingSignal(
            name="bm25",
            ranking=tuple(lexical_ranking),
            scores=tuple(lexical_scores),
            parameters=tuple(
                sorted(lexical_stats.get("parameters", {}).items())
            ),
            notes=(
                f"documents:{lexical_stats.get('documents', 0)}",
                f"average_length:{lexical_stats.get('average_length', 0.0):.4f}",
                "scores_are_relevance_not_probability",
            ),
        )

        # -- structural --------------------------------------------------
        structural_ranking, structural_scores, structural_stats = (
            _structural_ranking(corpus, units, classification, used, effective)
        )

        structural_signal = RankingSignal(
            name="pagerank",
            ranking=tuple(structural_ranking),
            scores=tuple(structural_scores),
            parameters=(
                ("alpha", 0.85),
                ("max_iterations", float(effective.max_iterations)),
            ),
            notes=(
                f"direction:{structural_stats.get('direction', 'none')}",
                f"iterations:{structural_stats.get('iterations', 0)}",
                f"converged:{structural_stats.get('converged', False)}",
            ),
        )

        # -- fusion -----------------------------------------------------
        fusion_k = _DEFAULT_K if k is None else rank_fusion.validate_k(k)

        try:
            fused_keys, fused_scores, fusion_stats = (
                rank_fusion.reciprocal_rank_fusion(
                    (
                        exact_keys,
                        lexical_ranking,
                        tuple(structural_ranking),
                    ),
                    k=fusion_k,
                    max_rankings=effective.max_rankings,
                    max_comparisons=effective.max_comparisons,
                )
            )
        except rank_fusion.RankFusionError as error:
            raise TaskV3Error(str(error)) from error

        used.comparisons += fusion_stats["comparisons"]

        fused_score = dict(fused_scores)

        # -- assemble ---------------------------------------------------
        by_key = {unit.identity_key(): unit for unit in units}

        exact_set = set(exact_keys)
        lexical_positions = {
            key: position
            for position, key in enumerate(lexical_ranking, 1)
        }
        lexical_score = dict(lexical_scores)

        structural_positions = {
            key: position
            for position, key in enumerate(structural_ranking, 1)
        }
        structural_score = dict(structural_scores)

        mandatory_ids = {
            requirement.requirement_id
            for requirement in classification.requirements
            if requirement.priority is TaskPriority.MANDATORY
        }

        mandatory_keys = _mandatory_keys(units, mandatory_ids)

        ranked = []

        for key in fused_keys:
            unit = by_key.get(key)

            if unit is None:
                continue

            reasons = []

            if key in exact_set:
                reasons.append("exact_target_match")

            if lexical_positions.get(key):
                reasons.append("lexical_match")

            if structural_positions.get(key):
                reasons.append("structural_relationship")

            if unit.requirement_ids:
                reasons.append("task_requirement")

            if key in mandatory_keys:
                reasons.append("mandatory_context")

            if unit.knowledge in ("declared", "referenced"):
                reasons.append("historical_reference")

            if not reasons:
                # A fused key always came from one of the three rankings, so
                # this branch only fires if a signal produced a key that no
                # unit maps to; skip rather than report a reasonless unit.
                continue

            ranked.append(RankedContextUnit(
                unit=unit,
                fusion_score=float(fused_score.get(key, 0.0)),
                reasons=tuple(dict.fromkeys(reasons)),
                signals=(
                    ("exact", 1.0 if key in exact_set else None),
                    ("bm25", lexical_score.get(key)),
                    ("pagerank", structural_score.get(key)),
                    ("rrf", float(fused_score.get(key, 0.0))),
                ),
                positions=(
                    ("bm25", lexical_positions.get(key)),
                    ("pagerank", structural_positions.get(key)),
                ),
                mandatory=key in mandatory_keys,
                limitations=_limitations(unit),
            ))

        # Mandatory units are re-appended if fusion dropped them: a unit that
        # satisfies a mandatory requirement is not discarded for a low score.
        # This is a ranking *preference*. ``max_results`` is a hard limit, so
        # the re-append never grows the result past it; a mandatory unit that
        # does not fit is reported as unfulfilled instead of being returned.
        present = {item.unit.identity_key() for item in ranked}

        for key in sorted(mandatory_keys):
            if key in present:
                continue

            unit = by_key.get(key)

            if unit is None:
                continue

            ranked.append(RankedContextUnit(
                unit=unit,
                fusion_score=float(fused_score.get(key, 0.0)),
                reasons=tuple(dict.fromkeys((
                    "mandatory_context",
                    "task_requirement",
                    *(
                        ("historical_reference",)
                        if unit.knowledge in ("declared", "referenced")
                        else ()
                    ),
                ))),
                signals=(("rrf", float(fused_score.get(key, 0.0))),),
                positions=(),
                mandatory=True,
                limitations=_limitations(unit),
            ))

        ranked.sort(key=lambda item: (
            0 if item.mandatory else 1,
            -item.fusion_score,
            item.unit.identity_key(),
        ))

        total_ranked = len(ranked)

        unfulfilled = ()

        if total_ranked > effective.max_results:
            dropped = {
                item.unit.identity_key() for item in ranked[
                    effective.max_results:
                ]
            }

            ranked = ranked[:effective.max_results]
            used.truncate("results_limit")

            # A mandatory unit cut by the hard result limit is not silently
            # lost and is not "fulfilled": it becomes a reported gap.
            unfulfilled = tuple(sorted(dropped.intersection(mandatory_keys)))

            if unfulfilled:
                used.note("mandatory_context_unfulfilled")

        unmet = _unmet_requirements(classification, ranked)

        signals = (exact_signal, lexical_signal, structural_signal)

        return _report(
            ranked,
            signals,
            used,
            classification,
            started,
            ambiguous_targets=ambiguous_targets,
            unmet=unmet,
            unfulfilled=unfulfilled,
            ranked_total=total_ranked,
            structural_stats=structural_stats,
            graph=corpus.graph,
        )

    # -- convenience ----------------------------------------------------

    @staticmethod
    def require_report(report):
        if not isinstance(report, RelevanceReport):
            raise TaskV3Error("RelevanceReport required")

        return report

    @staticmethod
    def with_limits(limits):
        return RelevanceEngine(limits)


def _structural_ranking(corpus, units, classification, used, limits):
    """Run PageRank over the corpus graph and map nodes to identity keys."""

    graph = corpus.graph

    if graph is None or not len(graph):
        return (), (), {
            "nodes": 0,
            "edges_examined": 0,
            "iterations": 0,
            "converged": False,
            "direction": "none",
        }

    allowed = {unit.identity_key() for unit in units}

    key_by_node = {}

    for unit in units:
        node = graph_ranker.identity_to_node(graph, unit.identity_key())

        if node is not None:
            key_by_node[node] = unit.identity_key()

    def node_filter(node):
        return node in key_by_node

    seeds = []

    for target in classification.targets:
        for unit in units:
            if unit.identity.name != _fold(target.name):
                continue

            if target.schema is not None and (
                unit.identity.schema != target.schema
            ):
                continue

            node = graph_ranker.identity_to_node(
                graph, unit.identity_key()
            )

            if node is not None:
                seeds.append(node)

    # A security question reads forward: which policies, roles and grants
    # touch this table. A dependency question reads backward: what depends on
    # this object. The direction is recorded in the signal notes.
    direction = (
        "forward" if is_security_task(classification) else "reverse"
    )

    ranker = graph_ranker.PersonalizedPageRank(
        alpha=0.85,
        max_iterations=limits.max_iterations,
        tolerance=1e-8,
    )

    _nodes, scores, stats = ranker.rank(
        graph,
        seeds,
        direction=direction,
        limits=limits,
        node_filter=node_filter,
    )

    used.edges_examined += stats.get("edges_examined", 0)
    used.iterations += stats.get("iterations", 0)
    used.converged = stats.get("converged", False)

    if stats.get("truncated"):
        used.truncate("nodes_limit")

    if not stats.get("converged") and stats.get("nodes"):
        used.converged = False
        used.note("pagerank_not_converged")

    ranking = []
    score_pairs = []
    seen = set()

    for node, score in scores:
        key = key_by_node.get(node)

        if key is None or key in seen:
            continue

        if key not in allowed:
            continue

        seen.add(key)
        ranking.append(key)
        score_pairs.append((key, score))

    return tuple(ranking), tuple(score_pairs), stats


def _fold(value):
    return value if value is None else value.lower()


def _mandatory_keys(units, mandatory_ids):
    """Units that satisfy at least one MANDATORY requirement.

    A unit linked only to a supporting or optional requirement is rankable but
    not mandatory; marking it mandatory would promote almost every table and
    defeat the point of the separate priority layer.
    """

    return {
        unit.identity_key() for unit in units
        if mandatory_ids.intersection(unit.requirement_ids)
    }


def _limitations(unit):
    limitations = []

    if unit.knowledge == "referenced":
        limitations.append("identity_referenced_not_declared")

    if unit.requirement_ids:
        limitations.append("requirement_link_is_by_category")

    return tuple(limitations)


def _unmet_requirements(classification, ranked):
    """Mandatory requirements no *returned* unit satisfies.

    ``ranked`` is the final, hard-limit-bounded list: a requirement whose only
    unit was dropped is unmet, not fulfilled.
    """

    satisfied = set()

    for item in ranked:
        satisfied.update(item.unit.requirement_ids)

    unmet = []

    for requirement in classification.requirements:
        if requirement.priority is not TaskPriority.MANDATORY:
            continue

        if requirement.requirement_id in satisfied:
            continue

        unmet.append(requirement.requirement_id)

    return tuple(unmet)


def _report(ranked, signals, used, classification, started, *,
            reason=None, ambiguous_targets=(), unmet=(), unfulfilled=(),
            ranked_total=None, structural_stats=None, graph=None):
    truncations = used.truncations
    reasons = []

    if reason:
        reasons.append(reason)

    if truncations:
        reasons.append("truncated")

    if used.truncated_notes.get("pagerank_not_converged"):
        reasons.append("pagerank_not_converged")

    if unfulfilled:
        reasons.append("mandatory_context_unfulfilled")

    if ambiguous_targets:
        reasons.append("ambiguous_target")

    complete = not reasons

    coverage = RelevanceCoverage(
        complete=complete,
        reasons=tuple(dict.fromkeys(reasons)),
        units_examined=used.units,
        units_ranked=(
            len(ranked) if ranked_total is None else ranked_total
        ),
        edges_examined=used.edges_examined,
        iterations=used.iterations,
        converged=used.converged,
        truncations=tuple(truncations),
    )

    elapsed = int((time.perf_counter() - started) * 1000)

    return RelevanceReport(
        ranked=tuple(ranked),
        signals=tuple(signals),
        coverage=coverage,
        unmet_requirements=tuple(unmet),
        resources={
            "units_examined": used.units,
            "bytes": used.bytes,
            "edges_examined": used.edges_examined,
            "comparisons": used.comparisons,
            "iterations": used.iterations,
            "units_ranked": (
                len(ranked) if ranked_total is None else ranked_total
            ),
            "returned": len(ranked),
            "truncations": list(truncations),
            "converged": used.converged,
            "mandatory_context_unfulfilled": [
                list(key) for key in unfulfilled
            ],
            "structural": structural_stats or {},
        },
        duration_ms=elapsed,
        task_intents=tuple(
            str(item.intent) for item in classification.intents
        ),
        ambiguities=tuple(
            item.code for item in classification.ambiguities
        ),
        graph=graph,
    )


class _Usage:
    """One shared counter for every stage of one ranking run."""

    __slots__ = (
        "bytes",
        "comparisons",
        "converged",
        "edges_examined",
        "iterations",
        "truncated_notes",
        "truncations",
        "units",
    )

    def __init__(self):
        self.units = 0
        self.bytes = 0
        self.edges_examined = 0
        self.comparisons = 0
        self.iterations = 0
        self.converged = False
        self.truncations = []
        self.truncated_notes = {}

    def truncate(self, reason):
        if reason not in self.truncations:
            self.truncations.append(reason)

    def note(self, name):
        self.truncated_notes[name] = True


def limits_with(limits, **changes):
    """Return ``limits`` with selected fields replaced."""

    return replace(limits, **changes)


def rank_task(task, migrations, *, limits=None):
    """Module-level convenience wrapper."""

    return RelevanceEngine(limits).rank(task, migrations)


__all__ = [
    "RelevanceEngine",
    "limits_with",
    "rank_task",
]
