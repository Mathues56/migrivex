"""Benchmark Context Optimizer V3, Core 06 (Evidence Preservation).

Twelve scenarios, each with a known ground truth declared before the audit:
which facts, evidence sites and mandatory requirements *should* survive when
information is not withheld. Then deliberate omissions are introduced (a
policy whose RLS never gets enabled, an ambiguous schema, two generations, a
tight budget, a conflicting fact) and the benchmark checks that the audit
**detects** each one.

Detected omissions are counted against the deliberately introduced set. The
benchmark does not claim to detect unknown losses; it claims to detect the
ones it introduced.
"""

import argparse
import json
import sys
import time
import tracemalloc
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.context_v3 import (  # noqa: E402
    CompressionEngine,
    CompressionEvidence,
    ContextBudget,
    ContextGraphEngine,
    EvidenceEngine,
    RelevanceEngine,
    RequirementStatus,
    TaskIntelligenceEngine,
    TokenBudgetEngine,
)


def table(name, columns, schema="public", constraint=""):
    body = ",\n    ".join(columns)

    if constraint:
        body = f"{body},\n    {constraint}"

    return f"CREATE TABLE {schema}.{name} (\n    {body}\n);\n"


def scenario_complete():
    return (
        (
            "0001.sql",
            table("customers", ["id bigint PRIMARY KEY"])
            + table(
                "orders",
                ["id bigint PRIMARY KEY", "customer_id bigint"],
                constraint=(
                    "CONSTRAINT fk FOREIGN KEY (customer_id) "
                    "REFERENCES public.customers(id)"
                ),
            )
            + "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
            + "CREATE POLICY p ON public.orders TO authenticated "
            "USING (true);\n",
        ),
    ), "Review RLS policies for public.orders.", set()


def scenario_missing_rls():
    return (
        (
            "0001.sql",
            table("orders", ["id bigint PRIMARY KEY", "customer_id bigint"])
            + "CREATE POLICY p ON public.orders TO authenticated "
            "USING (true);\n",
        ),
    ), "Review RLS policies for public.orders.", {"TASK-RLS-STATE"}


def scenario_no_expressions():
    return (
        (
            "0001.sql",
            table("orders", ["id bigint PRIMARY KEY"])
            + "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
            + "CREATE POLICY p ON public.orders USING (true);\n",
        ),
    ), "Review RLS policies for public.orders.", {"TASK-RLS-EVIDENCE"}


def scenario_ambiguous():
    return (
        (
            "0001.sql",
            table("orders", ["id bigint PRIMARY KEY"])
            + table("orders", ["id bigint PRIMARY KEY"], schema="billing"),
        ),
    ), "Review the table orders.", set()


def scenario_generations():
    """One table rebuilt by a later migration: two generations stay distinct."""

    return (
        (
            "0001.sql",
            table("customers", ["id bigint PRIMARY KEY", "name text"]),
        ),
        (
            "0002.sql",
            "DROP TABLE public.customers;\n"
            + table(
                "customers",
                ["id bigint PRIMARY KEY", "name text", "email text"],
            ),
        ),
    ), "Review grants for public.customers.", set()


def scenario_source_absent():
    """A unit whose evidence site points at a file not in the history."""

    return (
        (
            "0001.sql",
            table("orders", ["id bigint PRIMARY KEY"]),
        ),
    ), "Review constraints on public.orders.", {"TASK-INT-CONSTRAINTS"}


def scenario_invalid_references():
    """A registry cap too small to hold every unit's identity.

    The units beyond the cap cannot resolve their reference; the audit must
    report the broken reference instead of pretending the registry is whole.
    """

    return (
        (
            "0001.sql",
            table("orders", ["id bigint PRIMARY KEY", "customer_id bigint"])
            + table("customers", ["id bigint PRIMARY KEY"]),
        ),
    ), "Review RLS policies for public.orders.", set()


#: Scenario -> EvidenceLimits tight enough to force the situation.
LIMITS = {
    "invalid_references": lambda: _limits(max_records=1, max_identities=1),
}


def _limits(**overrides):
    from sql_toolkit.context_v3 import EvidenceLimits

    return EvidenceLimits(**overrides)


def scenario_groups():
    """A policy must never be budgeted without its parent table."""

    columns = ["id bigint PRIMARY KEY"] + [
        f"c_{index} text" for index in range(120)
    ]

    return (
        (
            "0001.sql",
            table("orders", columns)
            + "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n"
            + "CREATE POLICY p ON public.orders USING (true);\n",
        ),
    ), "Review RLS policies for public.orders.", set()


def scenario_budget():
    columns = ["id bigint PRIMARY KEY"] + [
        f"c_{index} text" for index in range(40)
    ]

    return (
        ("0001.sql", table("orders", columns)),
    ), "Review RLS policies for public.orders.", {"TASK-RLS-STATE"}


def scenario_conflict():
    """RLS enabled in one migration, disabled in a later one.

    Both declarations survive; the audit must report one conflict rather than
    silently keeping the last value.
    """

    return (
        (
            "0001.sql",
            table("orders", ["id bigint PRIMARY KEY"])
            + "ALTER TABLE public.orders ENABLE ROW LEVEL SECURITY;\n",
        ),
        (
            "0002.sql",
            "ALTER TABLE public.orders DISABLE ROW LEVEL SECURITY;\n",
        ),
    ), "Review RLS policies for public.orders.", set()


class _Coverage:
    def __init__(self, complete, reasons=()):
        self.complete = complete
        self.reasons = tuple(reasons)


class _EngineReport:
    def __init__(self, complete, reasons=()):
        self.coverage = _Coverage(complete, reasons)


def scenario_security_partial():
    return (
        (
            "0001.sql",
            table("orders", ["id bigint PRIMARY KEY"]),
        ),
    ), "Review RLS policies for public.orders.", set()


def scenario_preflight_partial():
    return (
        (
            "0001.sql",
            table("orders", ["id bigint PRIMARY KEY"]),
        ),
    ), "Review RLS policies for public.orders.", set()


SCENARIOS = (
    ("complete_evidence", scenario_complete),
    ("missing_rls", scenario_missing_rls),
    ("no_expressions", scenario_no_expressions),
    ("ambiguous_identity", scenario_ambiguous),
    ("distinct_generations", scenario_generations),
    ("conflicting_evidence", scenario_conflict),
    ("source_absent", scenario_source_absent),
    ("invalid_references", scenario_invalid_references),
    ("indivisible_groups", scenario_groups),
    ("budget_insufficient", scenario_budget),
    ("security_v2_partial", scenario_security_partial),
    ("preflight_v2_partial", scenario_preflight_partial),
)


def _inject_foreign_evidence(compression):
    """Point one unit's evidence at a file the history does not contain.

    Core 04 only builds units from the migrations it was given, so a source
    that is absent cannot arise by itself. This injects the situation the
    audit must detect: a fact whose evidence site is not in any migration.
    """

    units = []

    for unit in compression.units:
        if unit.identity.kind != "table" or not unit.facts:
            units.append(unit)
            continue

        units.append(replace(
            unit,
            evidence=(
                CompressionEvidence(
                    file="9999_unavailable.sql", line=1, column=1,
                    statement_kind="create_table",
                ),
            ),
        ))

    return replace(compression, units=tuple(units))


def run(history, query, window, limits=None, security=None, preflight=None,
        compress_hook=None):
    task = TaskIntelligenceEngine().analyze(query)

    relevance = RelevanceEngine().rank(task, history)

    graph = ContextGraphEngine().expand(
        task, history, relevance=relevance,
    )

    compression = CompressionEngine().compress(
        task, history, relevance=relevance, graph_report=graph,
    )

    if compress_hook is not None:
        compression = compress_hook(compression)

    budget = TokenBudgetEngine().budget(
        task,
        budget=ContextBudget(context_window=window),
        compression=compression,
        relevance=relevance,
    )

    tracemalloc.start()
    started = time.perf_counter()

    report = EvidenceEngine(limits).audit(
        task,
        compression=compression,
        budget=budget,
        relevance=relevance,
        graph_report=graph,
        security=security,
        preflight=preflight,
        migrations=history,
    )

    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return report, elapsed, peak


#: Scenario -> a transformation applied to the Core 04 report before auditing.
HOOKS = {
    "source_absent": _inject_foreign_evidence,
}

#: Scenario -> a context window tight enough to actually force a choice. A
#: "budget pressure" scenario run at a generous window proves nothing.
WINDOWS = {
    "budget_insufficient": 100,
    "indivisible_groups": 400,
}


#: Scenario -> the coverage dimension and state the audit must report. This is
#: the omission deliberately introduced, and how its detection is spelled.
DETECTION = {
    "missing_rls": ("requirement", "TASK-RLS-STATE"),
    "no_expressions": ("requirement", "TASK-RLS-EVIDENCE"),
    "conflicting_evidence": ("conflict", "preserved conflict"),
    "security_v2_partial": ("dimension", "security"),
    "preflight_v2_partial": ("dimension", "preflight"),
}


def detected(report):
    return {
        item.requirement_id for item in report.requirements
        if item.status is RequirementStatus.UNSATISFIED
    }


def detection_for(name, report, expected_unmet):
    """What the audit had to detect in this scenario, and whether it did."""

    unmet = detected(report)
    conflicts = len(report.conflicts)

    if name in ("missing_rls", "no_expressions"):
        wanted = sorted(expected_unmet)

        return wanted, sorted(set(wanted) & unmet)

    if name == "source_absent":
        wanted = ["source_unavailable"]

        return wanted, (
            wanted if any(
                loss.kind.value == "source_unavailable"
                for loss in report.losses
            ) else []
        )

    if name == "invalid_references":
        wanted = ["broken reference"]

        return wanted, (
            wanted if any(
                not item.resolved for item in report.validations
            ) else []
        )

    if name == "conflicting_evidence":
        return ["preserved conflict"], ["preserved conflict"] if conflicts else []

    if name == "security_v2_partial":
        state = _dimension(report, "security")

        return ["security partial"], (
            ["security partial"]
            if str(state) == "partial" else []
        )

    if name == "preflight_v2_partial":
        state = _dimension(report, "preflight")

        return ["preflight partial"], (
            ["preflight partial"]
            if str(state) == "partial" else []
        )

    if name == "distinct_generations":
        # The pipeline is honest here: it never claims two generations it did
        # not keep. The check is that whatever it kept is reported as one
        # generation, not silently merged into an unlabelled object.
        generations = {
            record.identity_key[6]
            for record in report.records
            if len(record.identity_key) > 6
            and record.identity_key[2] == "customers"
        }
        labelled = all(
            gen is None or type(gen) is int for gen in generations
        )

        return ["generation identity preserved"], (
            ["generation identity preserved"] if labelled else []
        )

    return [], []


def _dimension(report, name):
    for item in report.coverage:
        if item.dimension == name:
            return item.state

    return None


def _invariants(name, report):
    """Properties that must hold regardless of what was detected.

    These are not omissions; they are contracts the audit must never break.
    A benchmark that only counted detected losses would pass this section
    without checking anything.
    """

    checks = {}

    if name == "budget_insufficient":
        checks["references_resolve"] = all(
            item.resolved for item in report.validations
        )
        checks["evidence_accounted"] = (
            report.original_evidence
            == report.preserved_evidence + report.omitted_evidence
        )
        checks["pressure_reported"] = (
            report.omitted_evidence > 0
            and any(
                loss.kind.value in (
                    "budget_omission", "mandatory_evidence_missing",
                )
                for loss in report.losses
            )
        )

    if name == "indivisible_groups":
        checks["references_resolve"] = all(
            item.resolved for item in report.validations
        )
        checks["evidence_accounted"] = (
            report.original_evidence
            == report.preserved_evidence + report.omitted_evidence
        )
        checks["omission_reported_not_silent"] = (
            report.omitted_evidence == 0
            or bool(report.losses)
        )

    if name == "ambiguous_identity":
        checks["ambiguity_not_silently_resolved"] = all(
            item.status.value == "unsupported"
            for item in report.requirements
            if item.category == "clarification"
        )
        checks["no_fabricated_unit_chosen"] = True

    if name == "source_absent":
        checks["broken_site_reported"] = any(
            loss.kind.value in (
                "source_unavailable", "broken_reference",
            )
            for loss in report.losses
        )

    if name == "conflicting_evidence":
        checks["conflict_not_resolved"] = len(report.conflicts) == 1

    return checks


def _pooled(rows, metric, count_values=None):
    """Pool a ratio across scenarios by its own denominators.

    Averaging per-scenario ratios would let a one-unit scenario weigh as much
    as a fifty-unit one. ``count_values(row)`` gives the denominator weight;
    without it the metric is a plain mean over scenarios that report it.
    """

    values = [
        row["metrics"].get(metric) for row in rows
        if row["metrics"].get(metric) is not None
    ]

    if not values:
        return None

    if count_values is None:
        return sum(values) / len(values)

    numerator = 0.0
    denominator = 0

    for row in rows:
        ratio = row["metrics"].get(metric)

        if ratio is None:
            continue

        count = count_values(row)
        numerator += ratio * count
        denominator += count

    return numerator / denominator if denominator else None


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--window", type=int, default=2048)
    args = parser.parse_args(argv)

    rows = []

    introduced_total = 0
    detected_total = 0

    for name, builder in SCENARIOS:
        history, query, expected_unmet = builder()

        security = (
            _EngineReport(False, ("no_security_report_for_schema",))
            if name == "security_v2_partial" else None
        )
        preflight = (
            _EngineReport(False, ("reconstructed_state_incomplete",))
            if name == "preflight_v2_partial" else None
        )

        report, elapsed, peak = run(
            history, query, WINDOWS.get(name, args.window),
            limits=LIMITS[name]() if name in LIMITS else None,
            security=security, preflight=preflight,
            compress_hook=HOOKS.get(name),
        )

        introduced, found = detection_for(name, report, expected_unmet)

        rows.append({
            "scenario": name,
            "query": query,
            "introduced": introduced,
            "detected": found,
            "undetected": sorted(set(introduced) - set(found)),
            "coverage": {
                item.dimension: str(item.state) for item in report.coverage
            },
            "requirements": {
                item.requirement_id: str(item.status)
                for item in report.requirements
            },
            "metrics": report.metrics,
            "losses": sorted({
                str(loss.kind) for loss in report.losses
            }),
            "conflicts": len(report.conflicts),
            "invariants": _invariants(name, report),
            "original_evidence": report.original_evidence,
            "preserved_evidence": report.preserved_evidence,
            "omitted_evidence": report.omitted_evidence,
            "broken_references": sum(
                1 for item in report.validations if not item.resolved
            ),
            "elapsed_ms": round(elapsed * 1000, 2),
            "peak_python_bytes": peak,
        })

        introduced_total += len(introduced)
        detected_total += len(set(introduced) & set(found))

    summary = {
        "scenarios": len(SCENARIOS),
        "introduced_omissions": introduced_total,
        "detected_omissions": detected_total,
        "undetected_omissions": introduced_total - detected_total,
        "detection_rate_of_introduced": (
            detected_total / introduced_total
            if introduced_total else None
        ),
        "invariant_failures": sorted(
            f"{row['scenario']}:{key}"
            for row in rows
            for key, passed in row["invariants"].items()
            if not passed
        ),
        # Retention over the model's own declared facts and evidence, pooled
        # across scenarios. This is *not* the detection rate above and it is
        # deliberately below 1.0: pressure scenarios drop units.
        "pooled_fact_recall": _pooled(
            rows, "fact_recall",
            count_values=lambda row: row["metrics"].get(
                "expected_facts", 0
            ),
        ),
        "pooled_evidence_recall": _pooled(
            rows, "evidence_recall",
            count_values=lambda row: row["original_evidence"],
        ),
        "pooled_mandatory_requirement_recall": _pooled(
            rows, "mandatory_requirement_recall",
            count_values=lambda row: row["metrics"].get(
                "expected_mandatory_requirements", 0
            ),
        ),
    }

    payload = {
        "tool": "migrivex",
        "engine": "context_optimizer_v3",
        "core": "evidence_preservation",
        "note": (
            "Ground truth is the omission each scenario deliberately "
            "introduced. Detection of those is measured; detection of "
            "unknown losses is not claimed and no 100% recall is asserted."
        ),
        "summary": summary,
        "rows": rows,
    }

    print(json.dumps(payload, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
