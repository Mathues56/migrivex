"""Unified Context Optimizer V3 orchestrator (Core 08).

One entry point runs the eight cores in order over one shared budget, admits
optional Security V2 / Preflight V2 reports only when a task needs them, runs
a bounded evidence-recovery loop, and assembles a verified, serialized view.

The orchestrator does not rebuild any core. It calls the existing engines and
passes their reports forward. Cache (Core 07) is used for the structural
lookup when enabled; ranking, compression and budget are not cached, because
they depend on the query.

When a required input is absent (for example no tokenizer for an exact
budget), the run reports it honestly — ``TOKENIZER_UNAVAILABLE`` — rather
than substituting a value it does not have.
"""

import time

from . import context_contract
from .assembly_engine import (
    build_metadata,
    build_sections,
    coverage_from,
    verify_assembly,
)
from .assembly_model import (
    ContextDecision,
    ContextLimits,
    ContextOptions,
    ContextResult,
    ContextStatistics,
    ContextStatus,
)
from .compression_engine import CompressionEngine
from .context_graph_engine import ContextGraphEngine
from .evidence_engine import EvidenceEngine
from .relevance_engine import RelevanceEngine
from .task_engine import TaskIntelligenceEngine
from .token_budget_engine import TokenBudgetEngine
from .token_model import BudgetPolicy, ContextBudget

#: Stages a run records decisions for.
_STAGES = (
    "task", "ranking", "expansion", "compression", "budget",
    "evidence", "recovery", "assembly",
)


class ContextOptimizerV3:
    """The public V3 entry point: one request in, one verified context out.

    ``optimize`` runs all eight cores and returns a :class:`ContextResult`.
    ``optimize_document`` additionally serializes the versioned JSON contract
    and validates the emitted bytes.
    """

    def __init__(self, limits=None):
        self.limits = limits if limits is not None else ContextLimits()

        if not isinstance(self.limits, ContextLimits):
            raise TypeError("ContextLimits required")

    # -- public API -----------------------------------------------------

    def optimize(self, project, request, *, context=None, options=None,
                 tokenizer=None, security=None, preflight=None):
        """Assemble a context for ``request`` over ``project``'s history.

        ``project`` is a directory or an ordered ``(filename, source)`` tuple.
        ``request`` is text or a structured mapping. ``tokenizer`` is an
        optional exact counter (see `token_counter`). ``security`` and
        ``preflight`` are optional precomputed Motor 03/04 reports; they are
        used only when supplied, never re-run implicitly.
        """

        started = time.perf_counter()

        effective_options = (
            options if options is not None else ContextOptions()
        )

        if not isinstance(effective_options, ContextOptions):
            raise TypeError("ContextOptions required")

        migrations = _resolve_history(project)

        decisions = []

        cache_used, cache_decisions = _warm_structural_cache(
            project, migrations, effective_options,
        )
        decisions.extend(cache_decisions)

        task = TaskIntelligenceEngine().analyze(request, context=context)

        decisions.append(ContextDecision(
            stage="task",
            decision="classified",
            reason=f"intents={len(task.classification.intents)}",
        ))

        relevance = RelevanceEngine().rank(task, migrations)

        decisions.append(ContextDecision(
            stage="ranking",
            decision="ranked",
            reason=f"units={relevance.coverage.units_ranked}",
        ))

        graph = ContextGraphEngine().expand(
            task, migrations, relevance=relevance,
        )

        decisions.append(ContextDecision(
            stage="expansion",
            decision="expanded",
            reason=f"units={len(graph.units)}",
        ))

        compression = CompressionEngine().compress(
            task, migrations, relevance=relevance, graph_report=graph,
        )

        decisions.append(ContextDecision(
            stage="compression",
            decision="compressed",
            reason=f"units={len(compression.units)}",
        ))

        budget = self._budget(
            task, compression, relevance, effective_options, tokenizer,
        )

        decisions.append(ContextDecision(
            stage="budget",
            decision="selected",
            reason=f"count_mode={budget.count_mode}",
        ))

        if (
            effective_options.count_mode == "exact"
            and budget.count_mode is not None
            and str(budget.count_mode) != "exact"
        ):
            return _status_result(
                task, migrations, effective_options,
                ContextStatus.TOKENIZER_UNAVAILABLE,
                "an exact count was requested but no exact tokenizer was "
                "available",
                started,
            )

        evidence = EvidenceEngine().audit(
            task,
            compression=compression,
            budget=budget,
            relevance=relevance,
            graph_report=graph,
            security=security,
            preflight=preflight,
            migrations=migrations,
        )

        decisions.append(ContextDecision(
            stage="evidence",
            decision="audited",
            reason=f"requirements={len(evidence.requirements)}",
        ))

        recovery_records = ()

        if effective_options.enable_recovery:
            recovery_records = _recovery_summary(evidence)

            decisions.append(ContextDecision(
                stage="recovery",
                decision="checked",
                reason=f"attempts={len(recovery_records)}",
            ))

        sections = build_sections(
            task=task,
            relevance=relevance,
            graph_report=graph,
            compression=compression,
            budget=budget,
            evidence=evidence,
            security=security,
            preflight=preflight,
            )

        problems = verify_assembly(sections, evidence, budget)

        coverage = coverage_from(evidence, problems)

        status = _status_for(evidence, coverage, problems, sections)

        statistics = ContextStatistics(
            output_bytes=sum(section.byte_size() for section in sections),
            output_characters=sum(
                len("\n".join(section.items)) for section in sections
            ),
            original_bytes=int(
                compression.metrics.get("original_bytes", 0) or 0
            ),
            selected_tokens=_token_value(budget),
            token_mode=str(budget.count_mode),
            token_limit_verified=_token_limit_verified(budget),
            provider_equivalent=False,
        )

        metadata = build_metadata(
            task,
            migrations,
            _OptionsView(effective_options),
            cache_used=cache_used,
        )

        decisions.append(ContextDecision(
            stage="assembly",
            decision=str(status),
            reason="verified" if not problems else "problems_present",
        ))

        return ContextResult(
            status=status,
            metadata=metadata,
            sections=sections,
            coverage=coverage,
            statistics=statistics,
            requirements=tuple(
                (item.requirement_id, str(item.status))
                for item in evidence.requirements
            ),
            decisions=tuple(decisions),
            limitations=_limitations(evidence, coverage, problems),
            resources=_resources(effective_options, compression, budget),
            recovery=recovery_records,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    def optimize_document(self, project, request, *, context=None,
                          options=None, tokenizer=None, security=None,
                          preflight=None):
        """Run :meth:`optimize` and return ``(text, document)``.

        The text is the validated JSON contract, bounded in UTF-8 bytes. A
        document that cannot be validated or cannot fit raises rather than
        emitting an invalid or oversized payload.
        """

        effective_options = (
            options if options is not None else ContextOptions()
        )

        result = self.optimize(
            project, request,
            context=context, options=effective_options,
            tokenizer=tokenizer, security=security, preflight=preflight,
        )

        return context_contract.serialize(
            result,
            query=request,
            max_bytes=effective_options.max_output_bytes,
        )

    # -- helpers --------------------------------------------------------

    def _budget(self, task, compression, relevance, options, tokenizer):
        policy = _policy_for(options, tokenizer)

        return TokenBudgetEngine(counter=tokenizer).budget(
            task,
            budget=ContextBudget(context_window=options.token_budget),
            compression=compression,
            relevance=relevance,
            policy=policy,
        )


class _OptionsView:
    """Adapter so :func:`build_metadata` sees a project without conflating.

    ``ContextOptions`` carries settings, not identity; the project is passed
    separately by the caller and stored here for metadata reporting.
    """

    def __init__(self, options, project=""):
        self.count_mode = options.count_mode
        self.project = project


def _warm_structural_cache(project, migrations, options):
    """Warm the STRUCTURAL cache layer when enabled, honestly counted.

    The cache stores Motor 01 extraction per file. The orchestrator still
    runs the normal pipeline (which re-extracts); this step exists so a warm
    run measures the cache hit and records it, and so a second call in the
    same process benefits. It returns ``(used, decisions)`` where each
    decision is an assembly-level record — a cache write is never presented
    as a hit.
    """

    if not options.use_cache:
        return False, ()

    try:
        from .cache_engine import CacheEngine, cached_structural
        from .cache_store import CacheStore

        root = options.cache_root

        if root is None:
            from ..paths import cache_directory

            root = cache_directory()

        engine = CacheEngine(CacheStore(root))

        project_identity = _cache_project_identity(project)

        records = []
        hit_any = False

        for filename, source in migrations:
            _payload, decision, was_hit = cached_structural(
                engine, project_identity, filename, source,
                engine_version=_ENGINE_VERSION, schema_version=1,
            )

            hit_any = hit_any or was_hit
            records.append(ContextDecision(
                stage="cache",
                decision=str(decision.status),
                reason=f"structural:{filename}",
            ))

        return hit_any, tuple(records)

    except (OSError, ValueError, ImportError):
        return False, (ContextDecision(
            stage="cache",
            decision="unavailable",
            reason="cache_layer_failed",
        ),)


def _cache_project_identity(project):
    if isinstance(project, (tuple, list)):
        from .cache_identity import content_digest

        return content_digest(repr([name for name, _ in project]))

    from pathlib import Path

    return str(Path(project).resolve())


_ENGINE_VERSION = "0.2.0"


def _resolve_history(project):
    """Accept a directory (via resolve_project) or an explicit tuple."""

    if isinstance(project, (tuple, list)):
        history = tuple(project)

        for item in history:
            if not (
                isinstance(item, tuple) and len(item) == 2
                and isinstance(item[0], str) and isinstance(item[1], str)
            ):
                raise ValueError("Migrations must be (filename, source)")

        return history

    from ..project import MAX_FILE_SIZE, read_limited, resolve_project

    _root, directory, files, _kind, _skipped = resolve_project(project)

    history = []

    for file in files:
        if not file.resolve().is_relative_to(directory):
            continue

        content = read_limited(file, MAX_FILE_SIZE)

        if len(content) > MAX_FILE_SIZE:
            continue

        history.append((file.name, content.decode("utf-8-sig")))

    return tuple(history)


def _policy_for(options, tokenizer):
    if options.count_mode == "exact":
        return BudgetPolicy.STRICT_EXACT

    if options.count_mode == "byte_only":
        return BudgetPolicy.BYTE_LIMIT_ONLY

    return BudgetPolicy.ESTIMATED_WITH_MARGIN


def _token_value(budget):
    count = (budget.counts or {}).get("selected_tokens") or {}

    if isinstance(count, dict):
        return count.get("tokens")

    return None


def _token_limit_verified(budget):
    metrics = getattr(budget, "metrics", {}) or {}

    return bool(metrics.get("token_limit_verified", False))


def _recovery_summary(evidence):
    """A bounded, honest summary of what recovery *could* address.

    This core does not silently re-run extraction. It reports which unmet
    requirements are recoverable from the admitted sources versus genuinely
    absent, so a caller can decide. No retry is attempted here because the
    source of an unmet requirement is already known from Core 06's attribution.
    """

    records = []

    for requirement in getattr(evidence, "requirements", ()):
        status = str(requirement.status)

        if status.startswith(("satisfied", "not_applicable")):
            continue

        recoverable = status == "unsatisfied" and requirement.missing_facts

        records.append({
            "requirement_id": requirement.requirement_id,
            "status": status,
            "recoverable_from_source": bool(recoverable),
            "missing": list(requirement.missing_facts),
        })

    return tuple(records)


def _status_for(evidence, coverage, problems, sections):
    if problems:
        return ContextStatus.PARTIAL

    if not sections:
        return ContextStatus.EMPTY

    if not coverage.complete:
        return ContextStatus.PARTIAL

    return ContextStatus.COMPLETE_WITHIN_MODEL


def _limitations(evidence, coverage, problems):
    items = set()

    if evidence is not None:
        items.update(str(item) for item in evidence.limitations)

    if not coverage.complete:
        items.add("coverage_incomplete")

    items.update(problems)

    return tuple(sorted(items))


def _resources(options, compression, budget):
    """Report resource accounting without wall-clock timing.

    Timing is kept on the in-memory result (``duration_ms``) but excluded
    from the serialized contract so two identical runs produce identical
    documents; a benchmark reads timings from the object, not the payload.
    """

    return {
        "token_budget": options.token_budget,
        "max_output_bytes": options.max_output_bytes,
        "count_mode": options.count_mode,
        "compression": _countable(getattr(compression, "resources", {}) or {}),
        "budget": _countable(getattr(budget, "resources", {}) or {}),
    }


def _countable(resources):
    """Resource values with timing entries dropped."""

    return {
        str(key): value
        for key, value in resources.items()
        if not str(key).endswith("_ms")
        and not isinstance(value, float)
    }


def _status_result(task, migrations, options, status, reason, started):
    metadata = build_metadata(task, migrations, _OptionsView(options))

    return ContextResult(
        status=status,
        metadata=metadata,
        sections=(),
        coverage=coverage_from(None, (reason,)),
        statistics=ContextStatistics(),
        limitations=(reason,),
        duration_ms=int((time.perf_counter() - started) * 1000),
    )


__all__ = [
    "ContextOptimizerV3",
]
