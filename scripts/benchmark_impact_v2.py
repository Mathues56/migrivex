"""Benchmark the Impact Analysis Core on synthetic Dependency Graph V2 data.

Scenarios: linear, diamond, cyclic, many direct dependents, and many
operations sharing one budget. Records nodes/edges examined, paths returned,
latency, truncation and determinism. No external project is compared; this
is a local measurement of our own core.
"""

import json
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from sql_toolkit import dependency_graph_v2 as dg
from sql_toolkit.preflight_v2 import (
    ImpactEngine,
    ImpactLimits,
    OperationEngine,
)


def _ident(name, kind="table"):
    return dg.ObjectIdentity(kind=kind, schema="public", name=name)


def _ev():
    return dg.Evidence("bench.sql", 1, 1, 0, "lexer_token", "X")


def _edge(source, target, relation="foreign_key"):
    return dg.DependencyEdge(
        source=_ident(source),
        target=_ident(target),
        relation=relation,
        evidence=(_ev(),),
        resolution_status=dg.RESOLVED,
        category=dg.STRUCTURAL,
    )


def _graph(pairs):
    nodes = set()
    edges = []
    for source, target in pairs:
        nodes.add(_ident(source))
        nodes.add(_ident(target))
        edges.append(_edge(source, target))
    return dg.DependencyGraph(edges, declared=nodes)


def _timed(function):
    start = time.perf_counter()
    result = function()
    return result, (time.perf_counter() - start) * 1000.0


def _run(graph, sql, limits=None):
    operations = OperationEngine().analyze([("c.sql", sql)])
    engine = ImpactEngine(limits)

    (report, first_ms) = _timed(
        lambda: engine.analyze(graph, operations.operations)
    )

    # determinism: second run must match
    second = engine.analyze(graph, operations.operations)
    deterministic = (
        [item.impact_kind for item in report.impacts]
        == [item.impact_kind for item in second.impacts]
        and report.reasons == second.reasons
        and report.coverage.examined_edges
        == second.coverage.examined_edges
    )

    return {
        "latency_ms": round(first_ms, 2),
        "operations": len(report.impacts),
        "nodes_examined": report.coverage.examined_nodes,
        "edges_examined": report.coverage.examined_edges,
        "paths_returned": sum(len(item.paths) for item in report.impacts),
        "truncated": report.truncated,
        "reasons": list(report.reasons),
        "deterministic": deterministic,
    }


def _linear(size):
    return [
        (f"n{i}", f"n{i + 1}") for i in range(size)
    ]


def _diamond(size):
    pairs = []
    for i in range(size):
        pairs.append((f"l{i}", f"top{i}"))
        pairs.append((f"r{i}", f"top{i}"))
        pairs.append((f"bottom{i}", f"l{i}"))
        pairs.append((f"bottom{i}", f"r{i}"))
    return pairs


def _cyclic(size):
    pairs = [(f"c{i}", f"c{(i + 1) % size}") for i in range(size)]
    return pairs


def main():
    results = {
        "methodology": {
            "timer": "time.perf_counter",
            "memory": "tracemalloc peak (informational)",
            "repeats": 2,
            "python": sys.version.split()[0],
            "platform": sys.platform,
        },
        "scenarios": {},
    }

    tracemalloc.start()

    # Linear chain: DROP the tail hits every ancestor transitively.
    graph = _graph(_linear(200))
    results["scenarios"]["linear_200"] = _run(
        graph, "DROP TABLE public.n200;"
    )

    # Diamond: each bottom depends on two mid nodes sharing one top.
    graph = _graph(_diamond(50))
    results["scenarios"]["diamond_50"] = _run(
        graph, "DROP TABLE public.top0;"
    )

    # Cyclic: must terminate.
    graph = _graph(_cyclic(100))
    results["scenarios"]["cyclic_100"] = _run(
        graph, "DROP TABLE public.c1;"
    )

    # Many direct dependents (fan-in).
    pairs = [(f"dep{i}", "hub") for i in range(500)]
    graph = _graph(pairs)
    results["scenarios"]["fan_in_500"] = _run(
        graph, "DROP TABLE public.hub;"
    )

    # Many operations sharing one budget.
    pairs = []
    for i in range(100):
        pairs.append((f"child{i}", f"parent{i}"))
    graph = _graph(pairs)
    sql = " ".join(
        f"DROP TABLE public.parent{i};" for i in range(100)
    )
    results["scenarios"]["many_ops_100"] = _run(
        graph, sql, limits=ImpactLimits(max_operations=1000)
    )

    # Budget pressure: tiny edge budget on a wide fan-in.
    pairs = [(f"dep{i}", "hub") for i in range(500)]
    graph = _graph(pairs)
    results["scenarios"]["budget_pressure"] = _run(
        graph, "DROP TABLE public.hub;", limits=ImpactLimits(max_edges=20)
    )

    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    results["peak_tracked_mb"] = round(peak / (1024 * 1024), 2)

    print(json.dumps(results, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
