"""Token Budget engine (Context Optimizer V3, Core 05).

Pipeline:

    TaskReport (Core 01)
      + RelevanceReport (Core 02)  -> priority bands
      + ContextGraphReport (Core 03) -> structural relationships
      + CompressionReport (Core 04)  -> rendered facts + protections
      + ContextBudget (consumer-supplied window and reserves)
        -> tokenizer profile (exact injected / local estimate / unavailable)
        -> category allocation (priority first, then weights)
        -> greedy, group-aware, adaptive selection
        -> final render and verification against bytes and tokens
        -> TokenBudgetReport

It re-runs none of the earlier engines. It reads their reports and renders
from the compression units they produced.

The bit that matters most: this core never presents an estimate as an exact
count. When no exact tokenizer is supplied, ``count_mode`` is ``estimated``
and ``token_limit_verified`` is false; when a byte-only policy is used, the
report says so. ``STRICT_EXACT`` without a tokenizer returns an explicit
"cannot verify" result rather than pretending the limit was met.
"""

import time

from . import budget_allocator, budget_selector, budget_verifier
from .token_counter import CountingStrategy
from .token_model import (
    BudgetCoverage,
    BudgetDecision,
    BudgetLimits,
    BudgetPolicy,
    BudgetPriority,
    ContextBudget,
    TokenBudgetReport,
    TokenCountMode,
)

#: Byte cost of the separator the renderer puts between unit blocks.
_SEPARATOR_BYTES = 2


class TokenBudgetEngine:
    """Choose what fits, and say honestly what the fit was measured with."""

    def __init__(self, limits=None, *, counter=None):
        self.limits = BudgetLimits() if limits is None else limits

        if not isinstance(self.limits, BudgetLimits):
            raise TypeError("BudgetLimits required")

        self.counter = counter

    # -- public API -----------------------------------------------------

    def budget(self, task, *, budget, compression=None, relevance=None,
               policy=None, limits=None):
        """Return a :class:`TokenBudgetReport`.

        ``compression`` is the Core 04 report; its units are the candidates.
        ``relevance`` supplies ranking priority. ``policy`` defaults to
        ``STRICT_EXACT`` when an exact tokenizer is available and
        ``ESTIMATED_WITH_MARGIN`` otherwise.
        """

        if not isinstance(budget, ContextBudget):
            raise TypeError("ContextBudget required")

        if limits is not None and not isinstance(limits, BudgetLimits):
            raise TypeError("BudgetLimits required")

        effective = self.limits if limits is None else limits

        classification = getattr(task, "classification", task)

        started = time.perf_counter()

        used = _Usage()

        strategy = CountingStrategy(self.counter)

        resolved_policy = _resolve_policy(policy, strategy)

        if compression is None or not compression.units:
            return _empty_report(
                classification, budget, strategy, resolved_policy, used,
                started, reason="no_compression_units",
            )

        if (
            resolved_policy is BudgetPolicy.STRICT_EXACT
            and not strategy.exact_available
        ):
            return _empty_report(
                classification, budget, strategy, resolved_policy, used,
                started, reason="exact_tokenizer_unavailable",
            )

        units = compression.units

        if len(units) > effective.max_units:
            units = units[:effective.max_units]
            used.truncate("units_limit")

        used.units_examined = len(units)

        priorities = _priorities(units, relevance, classification)

        by_priority = {}

        for unit in units:
            by_priority.setdefault(
                priorities[unit.identity.key()], []
            ).append(unit.identity.key())

        costs = _unit_costs(units, strategy, effective, used)

        intents = [
            str(item.intent) for item in classification.intents
        ] if classification is not None else []

        allocations, allocation_report = budget_allocator.allocate(
            budget, by_priority, intents,
            {key: value.get("tokens") for key, value in costs.items()},
        )

        byte_limit = min(budget.byte_limit, effective.max_bytes)

        if byte_limit != budget.byte_limit:
            used.truncate("bytes_limit")

        token_limit = budget.available_tokens()

        token_limit = _apply_margin(token_limit, strategy, budget)

        candidates = [
            (unit.identity.key(), priorities[unit.identity.key()])
            for unit in units
        ]

        by_key = {unit.identity.key(): unit for unit in units}

        # Groups are structural and derived from identity shape alone; they
        # are passed to selection and verification so no half-group survives.
        groups = budget_selector.build_groups(by_key)

        selected, _selector_decisions, stats = budget_selector.select(
            candidates,
            {
                (key, "structured_full"): costs[key]
                for key in costs
            },
            {"bytes": byte_limit, "tokens": token_limit},
            groups=groups,
        )

        order = [
            (key, str(priorities[key]), priorities[key] is BudgetPriority.MANDATORY)
            for key in (entry[0] for entry in selected)
        ]

        def render(keys):
            blocks = [
                _render(by_key[key]) for key in keys if key in by_key
            ]

            return "\n\n".join(blocks)

        final_text, kept, dropped, counts, recount, _within = (
            budget_verifier.verify(
                render,
                order,
                strategy.count,
                {
                    "bytes": byte_limit,
                    "tokens": token_limit,
                    "max_recounts": effective.max_recounts,
                },
                groups=groups,
            )
        )

        used.recounts = recount

        if dropped:
            used.truncate("units_omitted_by_budget")

        byte_satisfied = len(final_text.encode("utf-8")) <= byte_limit

        token_verified = _token_verified(
            counts, resolved_policy, strategy, token_limit,
        )

        coverage = _coverage(
            units,
            kept,
            dropped,
            stats,
            classification,
            resolved_policy,
            counts,
            token_verified,
            byte_satisfied,
            used,
        )

        decisions_ext = _decisions(
            order, by_key, costs, dropped, priorities, kept,
        )

        baseline = compression.structured_full or ""

        metrics = _metrics(
            baseline, compression.content, final_text,
            strategy, counts, used,
        )

        return TokenBudgetReport(
            policy=resolved_policy,
            count_mode=(
                counts.mode if counts is not None
                else TokenCountMode.UNAVAILABLE
            ),
            selected=kept,
            decisions=decisions_ext,
            allocations=allocations,
            reservations=budget_allocator.reservations_for(budget),
            coverage=coverage,
            content=final_text,
            counts={
                "selected_bytes": len(final_text.encode("utf-8")),
                "selected_characters": len(final_text),
                "selected_tokens": (
                    counts.as_report() if counts is not None else None
                ),
                "available_tokens": token_limit,
                "byte_limit": byte_limit,
            },
            metrics=metrics,
            unmet_requirements=_unmet(classification, by_key, kept),
            limitations=_limitations(
                strategy, resolved_policy, allocation_report, used,
            ),
            resources=_resources(used, effective),
            duration_ms=int((time.perf_counter() - started) * 1000),
            task_intents=tuple(intents),
        )

    # -- convenience ----------------------------------------------------

    @staticmethod
    def with_limits(limits, counter=None):
        return TokenBudgetEngine(limits, counter=counter)


def _resolve_policy(policy, strategy):
    if policy is not None:
        if not isinstance(policy, BudgetPolicy):
            raise TypeError("BudgetPolicy required")

        return policy

    if strategy.exact_available:
        return BudgetPolicy.STRICT_EXACT

    return BudgetPolicy.ESTIMATED_WITH_MARGIN


def _apply_margin(token_limit, strategy, budget):
    if token_limit is None:
        return None

    # An estimated count reserves room for its own uncertainty; the reserved
    # safety margin is already subtracted by ContextBudget.available_tokens.
    margin = (
        0 if strategy.supplied is not None else int(token_limit * 0.15)
    )

    return max(0, token_limit - margin)


def _priorities(units, relevance, classification):
    """Priority band per unit, from requirement and ranking signals."""

    mandatory_ids = set()

    if classification is not None:
        from .task_model import TaskPriority

        mandatory_ids = {
            requirement.requirement_id
            for requirement in classification.requirements
            if requirement.priority is TaskPriority.MANDATORY
        }

    ranked = {}

    if relevance is not None:
        for item in relevance.ranked:
            ranked[item.unit.identity_key()] = (
                item.mandatory, item.fusion_score,
            )

    result = {}

    for unit in units:
        key = unit.identity.key()

        if unit.protected or mandatory_ids.intersection(
            unit.requirement_ids
        ):
            result[key] = BudgetPriority.MANDATORY
            continue

        if ranked.get(key, (False, None))[0]:
            result[key] = BudgetPriority.MANDATORY
            continue

        if unit.evidence and (
            unit.identity.kind in ("table", "policy", "view")
        ):
            result[key] = BudgetPriority.HIGH_PRIORITY
            continue

        if unit.evidence:
            result[key] = BudgetPriority.SUPPORTING
            continue

        result[key] = BudgetPriority.OPTIONAL

    return result


def _render(unit):
    from . import representation_catalog

    return representation_catalog.render_unit(unit)


def _unit_costs(units, strategy, limits, used):
    """Bytes and token cost of each unit at its current rendering."""

    costs = {}

    for unit in units:
        text = _render(unit)
        size = len(text.encode("utf-8"))

        counts = strategy.count(text)
        used.count_calls += 1
        used.tokens_processed += counts.tokens or 0

        costs[unit.identity.key()] = {
            "bytes": size,
            "tokens": counts.tokens
            if counts.mode is not TokenCountMode.UNAVAILABLE else None,
            "mode": counts.mode,
        }

    return costs


def _token_verified(counts, policy, strategy, token_limit):
    if policy is BudgetPolicy.BYTE_LIMIT_ONLY:
        return False

    if token_limit is None:
        return False

    if counts is None:
        return False

    if counts.mode is TokenCountMode.EXACT:
        return True

    if counts.mode is TokenCountMode.ESTIMATED and policy is (
        BudgetPolicy.ESTIMATED_WITH_MARGIN
    ):
        return False

    return False


def _coverage(units, kept, dropped, stats, classification, policy, counts,
              token_verified, byte_satisfied, used):
    reasons = []

    if kept is None:
        kept = ()

    if stats["mandatory_shortfall"]:
        reasons.append("mandatory_budget_insufficient")

    if dropped or stats["omitted"]:
        reasons.append("units_omitted_by_budget")

    if not byte_satisfied:
        reasons.append("byte_limit_exceeded")

    if policy is BudgetPolicy.STRICT_EXACT and not token_verified:
        reasons.append("token_limit_unverified")

    if used.truncations:
        reasons.append("truncated")

    expected = 0
    satisfied = 0

    if classification is not None:
        from .task_model import TaskPriority

        expected = sum(
            1 for requirement in classification.requirements
            if requirement.priority is TaskPriority.MANDATORY
        )

        selected_keys = set(kept)
        satisfied_ids = set()

        for unit in units:
            if unit.identity.key() in selected_keys:
                satisfied_ids.update(unit.requirement_ids)

        satisfied = sum(
            1 for requirement in classification.requirements
            if requirement.priority is TaskPriority.MANDATORY
            and requirement.requirement_id in satisfied_ids
        )

    return BudgetCoverage(
        complete=not reasons,
        reasons=tuple(dict.fromkeys(reasons)),
        units_examined=len(units),
        units_selected=len(kept),
        units_omitted=max(0, len(units) - len(kept)),
        requirements_expected=expected,
        requirements_satisfied=satisfied,
        token_limit_verified=token_verified,
        byte_limit_satisfied=byte_satisfied,
        truncations=tuple(used.truncations),
    )


def _decisions(order, by_key, costs, dropped, priorities, kept):
    decisions = []
    kept_set = set(kept)
    dropped_set = set(dropped)

    for key, band, _mandatory in order:
        if key not in kept_set:
            continue

        cost = costs.get(key, {})
        decisions.append(BudgetDecision(
            identity_key=key,
            priority=BudgetPriority(band),
            selected=True,
            mode="structured_full",
            tokens=cost.get("tokens"),
            bytes=cost.get("bytes", 0),
            reason="fits",
        ))

    for key in dropped_set:
        cost = costs.get(key, {})
        decisions.append(BudgetDecision(
            identity_key=key,
            priority=priorities.get(key, BudgetPriority.OPTIONAL),
            selected=False,
            mode="structured_full",
            tokens=cost.get("tokens"),
            bytes=cost.get("bytes", 0),
            reason="omitted_after_verification",
        ))

    return tuple(decisions)


def _metrics(baseline, compressed, selected, strategy, counts, used):
    original_bytes = len(baseline.encode("utf-8"))
    selected_bytes = len(selected.encode("utf-8"))

    return {
        "original_bytes": original_bytes,
        "compressed_bytes": len(compressed.encode("utf-8")),
        "selected_bytes": selected_bytes,
        "byte_reduction": _ratio(original_bytes, selected_bytes),
        "count_mode": str(
            counts.mode if counts is not None
            else TokenCountMode.UNAVAILABLE
        ),
        "selected_tokens": (
            counts.tokens if counts is not None else None
        ),
        "exact_available": strategy.exact_available,
        "provider_equivalent": strategy.provider_equivalent,
        "measurement": "utf8_bytes_and_(estimated_or_exact)_tokens",
        "recounts": used.recounts,
    }


def _ratio(original, selected):
    if original <= 0:
        return None

    return 1 - selected / original


def _unmet(classification, by_key, kept):
    if classification is None:
        return ()

    from .task_model import TaskPriority

    satisfied = set()

    for key in kept:
        unit = by_key.get(key)

        if unit is not None:
            satisfied.update(unit.requirement_ids)

    unmet = []

    for requirement in classification.requirements:
        if requirement.priority is not TaskPriority.MANDATORY:
            continue

        if requirement.requirement_id in satisfied:
            continue

        unmet.append(requirement.requirement_id)

    return tuple(unmet)


def _limitations(strategy, policy, allocation_report, used):
    limitations = list(strategy.profile_limitations())

    if policy is BudgetPolicy.ESTIMATED_WITH_MARGIN:
        limitations.append("token_limit_is_estimated_not_provider_verified")

    if policy is BudgetPolicy.BYTE_LIMIT_ONLY:
        limitations.append("only_byte_limit_enforced")

    if not allocation_report["counts_available"]:
        limitations.append("no_context_window_supplied")

    if used.recounts:
        limitations.append("final_rendering_remeasured")

    return tuple(sorted(set(limitations)))


def _resources(used, limits):
    return {
        "units_examined": used.units_examined,
        "count_calls": used.count_calls,
        "tokens_processed": used.tokens_processed,
        "recounts": used.recounts,
        "work": used.work,
        "truncations": list(used.truncations),
    }


def _empty_report(classification, budget, strategy, policy, used, started,
                  *, reason):
    coverage = BudgetCoverage(
        complete=False,
        reasons=(reason,),
        token_limit_verified=False,
        truncations=tuple(used.truncations),
    )

    return TokenBudgetReport(
        policy=policy,
        count_mode=TokenCountMode.UNAVAILABLE,
        selected=(),
        decisions=(),
        allocations=(),
        reservations=budget_allocator.reservations_for(budget),
        coverage=coverage,
        content="",
        counts={
            "selected_bytes": 0,
            "selected_characters": 0,
            "selected_tokens": None,
            "available_tokens": budget.available_tokens(),
            "byte_limit": budget.byte_limit,
        },
        metrics={
            "original_bytes": 0,
            "compressed_bytes": 0,
            "selected_bytes": 0,
            "byte_reduction": None,
            "count_mode": "unavailable",
            "selected_tokens": None,
            "exact_available": strategy.exact_available,
            "provider_equivalent": strategy.provider_equivalent,
            "measurement": "utf8_bytes_and_(estimated_or_exact)_tokens",
            "recounts": 0,
        },
        unmet_requirements=(),
        limitations=tuple(sorted(
            {*strategy.profile_limitations(), reason}
        )),
        resources=_resources(used, None),
        duration_ms=int((time.perf_counter() - started) * 1000),
        task_intents=(
            tuple(
                str(item.intent) for item in classification.intents
            )
            if classification is not None else ()
        ),
    )


class _Usage:
    __slots__ = (
        "count_calls",
        "recounts",
        "tokens_processed",
        "truncations",
        "units_examined",
        "work",
    )

    def __init__(self):
        self.units_examined = 0
        self.count_calls = 0
        self.tokens_processed = 0
        self.recounts = 0
        self.work = 0
        self.truncations = []

    def truncate(self, reason):
        if reason not in self.truncations:
            self.truncations.append(reason)


def budget_task(task, **options):
    """Module-level convenience wrapper."""

    limits = options.pop("limits", None)

    return TokenBudgetEngine(limits).budget(task, **options)


__all__ = [
    "TokenBudgetEngine",
    "budget_task",
]
