"""Unified preflight orchestrator for Engine 04.

One call runs the eight cores in their documented order over one historical
snapshot and one isolated candidate:

    Migration State -> Operation Intelligence -> Dependency Graph V2 ->
    Impact -> Compatibility -> Integrity -> Lock -> Security Impact ->
    Risk & Diagnostic

The orchestrator owns the *shared* budget. Every core still builds its own
private budget internally (that is part of each core's contract), so the
orchestrator keeps a single admission ledger: it clamps each core's limits to
what remains, charges every core's reported usage afterwards, refuses further
cores once a resource is exhausted, and records the work that the cores
repeat — Integrity's second structural reconstruction and Security Impact's
two snapshot reconstructions plus its own operation parse — so the same cost
is never presented as a fresh budget.

Nothing here executes SQL, connects to a database or asserts effective
schema or permission state. An observed classification is never an upper
bound when coverage is incomplete.
"""

import time
from dataclasses import fields, replace

import sql_toolkit.dependency_graph_v2 as dependency_graph

from .compatibility_engine import CompatibilityEngine
from .compatibility_model import CompatibilityLimits
from .diagnostic_collector import DiagnosticCollector, coverage_state
from .impact_engine import ImpactEngine
from .impact_model import ImpactLimits
from .integrity_engine import IntegrityEngine
from .integrity_model import IntegrityLimits
from .limits import MigrationLimits
from .lock_engine import LockEngine
from .lock_model import LockLimits
from .migration_state import MigrationStateOrchestrator
from .operation_engine import OperationEngine
from .risk_classifier import RiskClassifier
from .risk_model import (
    CORE_NAMES,
    DiagnosticLimits,
    DiagnosticSource,
    DiagnosticState,
    RiskV2Error,
)
from .security_impact_engine import SecurityImpactEngine
from .security_impact_model import SecurityImpactLimits

#: Core limits dataclasses, in execution order.
_CORE_LIMIT_TYPES = (
    (MigrationLimits, "migration_state"),
    (MigrationLimits, "operation_intelligence"),
    (None, "dependency_graph"),
    (ImpactLimits, "impact"),
    (CompatibilityLimits, "compatibility"),
    (IntegrityLimits, "integrity"),
    (LockLimits, "lock"),
    (SecurityImpactLimits, "security_impact"),
)

#: Ledger resources in stable order.
_RESOURCES = (
    "files",
    "bytes",
    "declarations",
    "operations",
    "objects",
    "nodes",
    "edges",
    "comparisons",
    "rules",
    "evidence",
    "findings",
    "work",
    "cores",
)

#: Limitation recorded on every result.
_BASE_LIMITATIONS = (
    "static_analysis_of_declared_text_only",
    "no_sql_executed_and_no_database_contacted",
    "budget_limits_are_estimates_not_cpu_or_memory_isolation",
)

#: Coverage domain owned by each core, used to state a domain as not run
#: when its core was refused by the shared budget.
_CORE_DOMAINS = {
    "migration_state": "structural_state",
    "operation_intelligence": "operations",
    "dependency_graph": "dependencies",
    "impact": "dependencies",
    "compatibility": "compatibility",
    "integrity": "integrity",
    "lock": "locks",
    "security_impact": "security",
}


class _AdmissionLedger:
    """One global budget shared by every core of one analysis."""

    __slots__ = ("limits", "refused", "used")

    def __init__(self, limits):
        if not isinstance(limits, DiagnosticLimits):
            raise TypeError("DiagnosticLimits required")

        self.limits = limits
        self.used = dict.fromkeys(_RESOURCES, 0)
        self.refused = []

    def remaining(self, resource):
        if resource not in self.used:
            raise RiskV2Error(f"Unknown ledger resource: {resource}")

        return getattr(self.limits, f"max_{resource}") - self.used[resource]

    def spend(self, resource, amount=1):
        """Charge ``amount``; refuse (and record) when it does not fit."""

        if resource not in self.used:
            raise RiskV2Error(f"Unknown ledger resource: {resource}")

        if type(amount) is not int or amount < 0:
            raise RiskV2Error("Invalid ledger amount")

        if amount > self.remaining(resource):
            self.refused.append(f"{resource}_limit")
            self.used[resource] += max(self.remaining(resource), 0)
            return False

        self.used[resource] += amount
        return True

    def admit(self):
        return self.spend("cores", 1)

    def exhausted(self):
        return tuple(sorted(set(self.refused)))

    def snapshot(self):
        return {
            "limits": {
                f"max_{resource}": getattr(self.limits, f"max_{resource}")
                for resource in _RESOURCES
            },
            "used": dict(self.used),
            "refused": list(self.exhausted()),
        }


def _clamped(limit_type, ledger):
    """Return ``limit_type`` with every shared field clamped to remaining."""

    if limit_type is None:
        return None

    updates = {}

    for field in fields(limit_type):
        resource = field.name.removeprefix("max_")

        if resource not in _RESOURCES:
            continue

        if field.name != f"max_{resource}":
            continue

        remaining = ledger.remaining(resource)

        if remaining < field.default:
            updates[field.name] = max(remaining, 0)

    return limit_type() if not updates else replace(limit_type(), **updates)


def _charge(ledger, resources, reasons=()):
    """Charge a core's reported usage onto the shared ledger.

    A core that reported its own truncation (``<resource>_limit``) has
    already stopped work, so the same refusal is recorded on the shared
    ledger: the analysis is truncated whether the ledger or the core noticed
    first.
    """

    for reason in reasons:
        if isinstance(reason, str) and reason.endswith("_limit"):
            ledger.refused.append(reason)

    if not isinstance(resources, dict):
        return

    used = resources.get("used")

    if not isinstance(used, dict):
        used = resources.get("budget", {}).get("used")

    if not isinstance(used, dict):
        return

    for resource in _RESOURCES:
        amount = used.get(resource)

        if type(amount) is not int or amount <= 0:
            continue

        ledger.spend(resource, amount)


def _report_usage(resources):
    used = None

    if isinstance(resources, dict):
        used = resources.get("used")

        if not isinstance(used, dict):
            used = resources.get("budget", {}).get("used")

    return dict(used) if isinstance(used, dict) else {}


def _timed(function, *args, **kwargs):
    started = time.perf_counter()
    value = function(*args, **kwargs)
    elapsed = time.perf_counter() - started

    return value, int(elapsed * 1000)


def _context_value(context, name):
    if context is None:
        return None

    if isinstance(context, dict):
        return context.get(name)

    return getattr(context, name, None)


def _normalize_history(history):
    if history is None:
        return ()

    normalized = []

    for item in history:
        if not isinstance(item, tuple) or len(item) != 2:
            raise RiskV2Error("History items must be (filename, source)")

        filename, source = item

        if not isinstance(filename, str) or not filename:
            raise RiskV2Error("History filename required")

        if not isinstance(source, str):
            raise RiskV2Error("History source must be text")

        normalized.append((filename, source))

    return tuple(normalized)


def _normalize_candidate(candidate):
    if not isinstance(candidate, tuple) or len(candidate) != 2:
        raise RiskV2Error("Candidate must be (filename, source)")

    filename, source = candidate

    if not isinstance(filename, str) or not filename:
        raise RiskV2Error("Candidate filename required")

    if not isinstance(source, str):
        raise RiskV2Error("Candidate source must be text")

    return filename, source


class MigrationPreflightEngine:
    """Run every preflight core once and consolidate the diagnosis."""

    def __init__(self, limits=None):
        self.limits = DiagnosticLimits() if limits is None else limits

        if not isinstance(self.limits, DiagnosticLimits):
            raise TypeError("DiagnosticLimits required")

    # -- public API -----------------------------------------------------

    def analyze(self, history, candidate, *, context=None, limits=None):
        """Analyze one candidate migration against ``history``.

        ``history`` is the ordered historical migration list (never
        including the candidate); ``candidate`` is one ``(filename, source)``
        pair. ``context`` may carry ``postgres_version`` and
        ``supabase_context``. Returns a :class:`PreflightResult`.
        """

        effective = self.limits if limits is None else limits

        if not isinstance(effective, DiagnosticLimits):
            raise TypeError("DiagnosticLimits required")

        migrations = _normalize_history(history)
        filename, source = _normalize_candidate(candidate)

        if any(name == filename for name, _ in migrations):
            raise RiskV2Error(
                "Candidate filename collides with a historical migration; "
                "the candidate must not be counted twice"
            )

        postgres_version = _context_value(context, "postgres_version")
        supabase_context = _context_value(context, "supabase_context")

        ledger = _AdmissionLedger(effective)

        sources = {}
        domains = {}
        findings = []

        def record(core, ran, complete, reasons, duration, resources):
            sources[core] = DiagnosticSource(
                core=core,
                ran=ran,
                complete=complete,
                reasons=tuple(reasons),
                duration_ms=duration,
                resources=_report_usage(resources),
            )

        def skip(core):
            record(core, False, False, (), 0, {})

        # -- 01 Migration State ---------------------------------------
        if not ledger.admit():
            for core in CORE_NAMES:
                skip(core)

            return self._finish(
                findings, sources, domains, ledger, filename,
            )

        state_report, state_ms = _timed(
            MigrationStateOrchestrator(
                _clamped(MigrationLimits, ledger)
            ).reconstruct,
            migrations,
        )

        _charge(ledger, state_report.resources, state_report.coverage.reasons)

        record(
            "migration_state", True, state_report.coverage.complete,
            state_report.coverage.reasons, state_ms,
            state_report.resources,
        )

        structural_state = state_report.historical_state
        state_coverage = state_report.coverage

        domains["structural_state"] = coverage_state(
            state_coverage.complete, state_coverage.reasons,
        )
        domains["ast"] = (
            DiagnosticState.PARTIAL,
            ("ast_domain_inferred_from_operation_and_state_coverage",),
        )

        # -- 02 Operation Intelligence --------------------------------
        if not ledger.admit():
            for core in CORE_NAMES[1:]:
                skip(core)

            return self._finish(
                findings, sources, domains, ledger, filename,
            )

        operations, operations_ms = _timed(
            OperationEngine(
                _clamped(MigrationLimits, ledger)
            ).analyze,
            (*migrations, (filename, source)),
            postgres_version=postgres_version,
            state=structural_state,
        )

        _charge(ledger, operations.resources, operations.reasons)

        record(
            "operation_intelligence", True, operations.complete,
            operations.reasons, operations_ms, operations.resources,
        )

        domains["ast"] = coverage_state(
            operations.complete, operations.reasons,
        )
        domains["operations"] = coverage_state(
            operations.complete, operations.reasons,
        )

        candidate_operations = tuple(
            operation for operation in operations.operations
            if operation.evidence is not None
            and operation.evidence.file == filename
        )

        graph_ms = 0

        if not ledger.admit():
            for core in CORE_NAMES[2:]:
                skip(core)

            return self._finish(
                findings, sources, domains, ledger, filename,
            )

        # -- 03 Dependency Graph V2 (one historical graph) ------------
        graph, graph_ms = _timed(
            _build_graph, migrations,
        )

        record(
            "dependency_graph", True, graph is not None,
            () if graph is not None else (
                "history_unparseable", "graph_not_constructed",
            ),
            graph_ms, {},
        )

        domains["dependencies"] = (
            (DiagnosticState.COMPLETE_WITHIN_MODEL, ())
            if graph is not None
            else (
                DiagnosticState.UNKNOWN,
                ("dependency_graph_unavailable",),
            )
        )

        if graph is None:
            for core in CORE_NAMES[3:]:
                skip(core)

            return self._finish(
                findings, sources, domains, ledger, filename,
            )

        # -- 04 Impact -----------------------------------------------
        impact = None

        if not ledger.admit():
            for core in CORE_NAMES[3:]:
                skip(core)

            return self._finish(
                findings, sources, domains, ledger, filename,
            )

        impact, impact_ms = _timed(
            ImpactEngine(
                _clamped(ImpactLimits, ledger)
            ).analyze,
            graph, candidate_operations,
        )

        _charge(ledger, impact.resources, impact.reasons)

        record(
            "impact", True,
            bool(impact.coverage is not None and impact.coverage.complete),
            impact.reasons, impact_ms, impact.resources,
        )

        domains["dependencies"] = coverage_state(
            bool(impact.coverage is not None and impact.coverage.complete),
            impact.reasons,
        )

        # -- 05 Compatibility ----------------------------------------
        compatibility = None

        if not ledger.admit():
            for core in CORE_NAMES[4:]:
                skip(core)

            return self._finish(
                findings, sources, domains, ledger, filename,
            )

        compatibility, compatibility_ms = _timed(
            CompatibilityEngine(
                _clamped(CompatibilityLimits, ledger)
            ).analyze,
            candidate_operations,
            state=structural_state,
            impact=impact,
            postgres_version=postgres_version,
        )

        _charge(
            ledger, compatibility.resources,
            tuple(
                compatibility.coverage.reasons
                if compatibility.coverage is not None else ()
            ),
        )

        record(
            "compatibility", True,
            bool(
                compatibility.coverage is not None
                and compatibility.coverage.complete
            ),
            tuple(
                compatibility.coverage.reasons
                if compatibility.coverage is not None else ()
            ),
            compatibility_ms, compatibility.resources,
        )

        domains["compatibility"] = coverage_state(
            bool(
                compatibility.coverage is not None
                and compatibility.coverage.complete
            ),
            tuple(
                compatibility.coverage.reasons
                if compatibility.coverage is not None else ()
            ),
        )

        # -- 06 Integrity --------------------------------------------
        integrity = None

        if not ledger.admit():
            for core in CORE_NAMES[5:]:
                skip(core)

            return self._finish(
                findings, sources, domains, ledger, filename,
            )

        integrity, integrity_ms = _timed(
            IntegrityEngine(
                _clamped(IntegrityLimits, ledger)
            ).analyze,
            (*migrations, (filename, source)),
            candidate_operations,
            impact=impact,
        )

        _charge(
            ledger, integrity.resources,
            tuple(
                integrity.coverage.reasons
                if integrity.coverage is not None else ()
            ),
        )

        # Integrity re-reconstructs the structural state internally; that
        # repeated parse is charged instead of being hidden as free work.
        ledger.spend("work", operations.statements_seen)
        ledger.spend("declarations", operations.statements_seen)

        integrity_reasons = tuple(
            integrity.coverage.reasons
            if integrity.coverage is not None else ()
        )

        record(
            "integrity", True,
            bool(
                integrity.coverage is not None
                and integrity.coverage.complete
            ),
            integrity_reasons, integrity_ms, integrity.resources,
        )

        domains["integrity"] = coverage_state(
            bool(
                integrity.coverage is not None
                and integrity.coverage.complete
            ),
            integrity_reasons,
        )

        # -- 07 Lock & Execution Risk --------------------------------
        lock = None

        if not ledger.admit():
            for core in CORE_NAMES[6:]:
                skip(core)

            return self._finish(
                findings, sources, domains, ledger, filename,
            )

        lock, lock_ms = _timed(
            LockEngine(_clamped(LockLimits, ledger)).analyze,
            candidate_operations,
            postgres_version=postgres_version,
            integrity=integrity,
        )

        _charge(
            ledger, lock.resources,
            tuple(
                lock.coverage.reasons
                if lock.coverage is not None else ()
            ),
        )

        lock_reasons = tuple(
            lock.coverage.reasons if lock.coverage is not None else ()
        )

        record(
            "lock", True,
            bool(lock.coverage is not None and lock.coverage.complete),
            lock_reasons, lock_ms, lock.resources,
        )

        domains["locks"] = coverage_state(
            bool(lock.coverage is not None and lock.coverage.complete),
            lock_reasons,
        )

        # -- 08 Security Impact --------------------------------------
        security = None

        if not ledger.admit():
            skip("security_impact")

            return self._finish(
                findings, sources, domains, ledger, filename,
            )

        security, security_ms = _timed(
            SecurityImpactEngine(
                _clamped(SecurityImpactLimits, ledger)
            ).analyze,
            migrations,
            (filename, source),
            postgres_version=postgres_version,
            supabase_context=supabase_context,
            impact=impact,
            integrity=integrity,
            lock=lock,
        )

        _charge(
            ledger, security.resources,
            tuple(
                security.coverage.reasons
                if security.coverage is not None else ()
            ),
        )

        # Security Impact reconstructs two Motor 03 snapshots and parses the
        # candidate operations again. That repeated work is charged so the
        # cost of the analysis is accounted once, not reset per component.
        snapshots = (
            0 if security.coverage is None
            else security.coverage.snapshots_attempted
        )

        ledger.spend("work", operations.statements_seen * (1 + snapshots))

        security_reasons = tuple(
            security.coverage.reasons
            if security.coverage is not None else ()
        )

        record(
            "security_impact", True,
            bool(
                security.coverage is not None
                and security.coverage.complete
            ),
            security_reasons, security_ms, security.resources,
        )

        domains["security"] = coverage_state(
            bool(
                security.coverage is not None
                and security.coverage.complete
            ),
            security_reasons,
        )

        # -- 09 Risk & Diagnostic ------------------------------------
        findings = RiskClassifier().classify(
            candidate_filename=filename,
            operations=operations,
            candidate_operations=candidate_operations,
            state=structural_state,
            impact=impact,
            compatibility=compatibility,
            integrity=integrity,
            lock=lock,
            security=security,
            state_coverage=state_coverage,
            sources=tuple(sources.values()),
            budget_exhausted=ledger.exhausted(),
        )

        return self._finish(
            findings, sources, domains, ledger, filename,
        )

    # -- assembly -------------------------------------------------------

    def _finish(self, findings, sources, domains, ledger, filename):
        ordered_sources = tuple(
            sources.get(core) or DiagnosticSource(
                core=core, ran=False, complete=False,
            )
            for core in CORE_NAMES
        )

        for source in ordered_sources:
            domain = _CORE_DOMAINS.get(source.core)

            if domain is None or source.ran:
                continue

            domains.setdefault(
                domain, (DiagnosticState.NOT_RUN, ("core_not_executed",)),
            )

        domains.setdefault(
            "ast", (DiagnosticState.NOT_RUN, ("core_not_executed",)),
        )
        domains.setdefault(
            "operations",
            (DiagnosticState.NOT_RUN, ("core_not_executed",)),
        )

        exhausted = ledger.exhausted()

        if exhausted:
            domains["diagnostics"] = (
                DiagnosticState.PARTIAL,
                (*exhausted, "shared_budget_refused_work"),
            )
        else:
            domains["diagnostics"] = (
                DiagnosticState.COMPLETE_WITHIN_MODEL, (),
            )

        collector = DiagnosticCollector(
            replace(DiagnosticLimits(), max_findings=self.limits.max_findings)
        )

        return collector.collect(
            findings=findings,
            sources=ordered_sources,
            domains=domains,
            resources={
                "ledger": ledger.snapshot(),
                "candidate_file": filename,
                "cores_completed": sum(
                    1 for source in ordered_sources if source.ran
                ),
                "cores_expected": len(CORE_NAMES),
            },
            limitations=(
                *_BASE_LIMITATIONS,
                (
                    "shared_budget_exhausted_analysis_is_truncated"
                    if exhausted else
                    "shared_budget_not_exhausted_within_estimates"
                ),
            ),
            budget_exhausted=exhausted,
            serialization=DiagnosticState.NOT_RUN,
            serialization_reason="serialization_not_attempted",
        )


def _build_graph(migrations):
    """Build one historical dependency graph from the history text."""

    if not migrations:
        return None

    text = "\n".join(source for _, source in migrations)

    try:
        collector = dependency_graph.extract_structured(text, "history.sql")
    except (dependency_graph.ParseError, ValueError):
        return None

    return dependency_graph.DependencyGraph(
        collector.freeze(), declared=collector.registry.known()
    )


__all__ = [
    "MigrationPreflightEngine",
]
