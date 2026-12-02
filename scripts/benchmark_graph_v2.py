"""Reproducible benchmarks for Dependency Graph V2 (hardened).

Measures the DISTINCT work each query actually performs, not a single
arbitrary root. Every scenario records the target, direction, nodes/edges
available, visited/examined counts, limits, truncation and latency.

Also measures the real SQL pipeline (file read -> parse -> extract) on
synthetic migrations, in addition to in-memory synthetic graphs.

Only Python-tracked memory (tracemalloc) is reported; process RSS is not,
because it includes interpreter/library overhead.

Run:
    python scripts/benchmark_graph_v2.py
"""

import json
import platform
import statistics
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import dependency_graph_v2 as dg  # noqa: E402

REPEATS = 3


def ident(name):
    return dg.ObjectIdentity(kind="table", schema="public", name=name)


def edge(a, b, line=1):
    return dg.DependencyEdge(
        ident(a), ident(b), "foreign_key",
        (dg.Evidence("f", line, 1, 0, "lexer_token", "X"),), dg.RESOLVED,
    )


def chain(size):
    return [edge(f"n{i}", f"n{i + 1}", i) for i in range(size)]


def branching(size):
    edges = []
    for i in range(size):
        edges.append(edge(f"n{i}", f"n{i + 1}", i))
        if i % 10 == 0:
            edges.append(edge(f"n{i}", "hub", i))
    return edges


def cyclic(size, ring=50):
    edges = chain(size)
    for i in range(0, size, ring):
        edges.append(edge(f"n{min(i + ring - 1, size)}", f"n{i}"))
    return edges


def timed(fn, repeats=REPEATS):
    values = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        values.append(time.perf_counter() - start)
    return round(statistics.median(values) * 1000, 2)


def scenario(name, edges, target, direction, limits):
    """Run one traversal scenario and record what it actually did."""

    graph = dg.DependencyGraph(edges)

    if direction == "reverse":
        impact = dg.impact_analysis(graph, target, **limits)
        visited = (
            len(impact["direct_dependents"]) + len(impact["indirect_dependents"])
        )
        # Only these reasons mean the walk could not explore fully; the
        # remaining reasons (path/direct/indirect limits) truncate the
        # *output*, not the reachable set.
        walk_incomplete = [
            r for r in impact["reasons"]
            if r in ("depth_limit", "node_limit", "edge_limit")
        ]
        truncated = impact["truncated"]
        reasons = impact["reasons"]
        # Report the real edge work performed across every impact phase
        # (R03), not a proxy derived from the node counts.
        searched = impact["examined_edges"]
        latency = timed(
            lambda: dg.impact_analysis(graph, target, **limits)
        )
        status = impact["status"]
    else:
        walk = dg.bounded_walk(graph, target, direction=direction, **limits)
        visited = len(walk["results"])
        truncated = walk["truncated"]
        reasons = walk["reasons"]
        walk_incomplete = [
            r for r in walk["reasons"]
            if r in ("depth_limit", "node_limit", "edge_limit")
        ]
        searched = walk["examined_edges"]
        latency = timed(
            lambda: dg.bounded_walk(graph, target, direction=direction,
                                    **limits)
        )
        status = walk["status"]

    return {
        "target": target.label(),
        "direction": direction,
        "nodes_available": len(graph.nodes),
        "edges_available": len(graph),
        "nodes_visited": visited,
        "edges_examined": searched,
        "limits": limits,
        "reach_complete": not walk_incomplete,
        "output_truncated": truncated,
        "reasons": reasons,
        "status": status,
        "latency_ms": latency,
    }


def pipeline_benchmark(table_count):
    """Real SQL pipeline: write migrations, then read+parse+extract."""

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "migrations").mkdir()

        statements = []
        for i in range(table_count):
            ref = ""
            if i > 0:
                ref = f", parent int REFERENCES public.t{i - 1}(id)"
            statements.append(
                f"CREATE TABLE public.t{i} (id int PRIMARY KEY{ref});"
            )

        (root / "migrations" / "0001.sql").write_text("\n".join(statements))

        tracemalloc.start()
        start = time.perf_counter()
        graph, _registry, context = dg.build_structured_graph(root)
        elapsed = time.perf_counter() - start
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()

        return {
            "tables": table_count,
            "nodes": len(graph.nodes),
            "edges": len(graph),
            "build_ms": round(elapsed * 1000, 2),
            "peak_tracked_mb": round(peak / (1024 * 1024), 2),
            "errors": len(context["errors"]),
        }


def main():

    results = {
        "methodology": {
            "repeats": REPEATS,
            "statistic": "median of repeats",
            "timer": "time.perf_counter",
            "memory": "tracemalloc peak tracked (informational)",
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
        "scenarios": {},
        "sql_pipeline": {},
    }

    full = {"max_depth": 100000, "max_nodes": 100000, "max_edges": 1000000,
            "max_direct": 100000, "max_indirect": 100000}

    for size in (100, 1000, 10000):
        edges = chain(size)

        # Full reverse reach: dependents of the FIRST node are none; the
        # appropriate extreme to observe the whole chain is the tail n{size}.
        results["scenarios"][f"chain_{size}_tail_full"] = scenario(
            "tail_full", edges, ident(f"n{size}"), "reverse", full
        )
        results["scenarios"][f"chain_{size}_head_none"] = scenario(
            "head_none", edges, ident("n0"), "reverse", full
        )
        results["scenarios"][f"chain_{size}_depth_limited"] = scenario(
            "depth_limited", edges, ident(f"n{size}"), "reverse",
            {"max_depth": 5, "max_nodes": 100000, "max_edges": 1000000},
        )

        graph_edges = branching(size)
        results["scenarios"][f"branching_{size}"] = scenario(
            "branching", graph_edges, ident("hub"), "reverse", full
        )

        cycle_edges = cyclic(size)
        results["scenarios"][f"cyclic_{size}"] = scenario(
            "cyclic", cycle_edges, ident(f"n{size}"), "forward",
            {"max_depth": 5, "max_nodes": 100000, "max_edges": 1000000},
        )

    # Parallel-edge scenario.
    parallel = []
    for i in range(1000):
        parallel.append(edge("a", "b", i))
    results["scenarios"]["parallel_1000"] = scenario(
        "parallel", parallel, ident("b"), "reverse", full
    )

    # Truncation scenario.
    results["scenarios"]["truncated_10000"] = scenario(
        "truncated", chain(10000), ident("n10000"), "reverse",
        {"max_depth": 100000, "max_nodes": 100000, "max_edges": 50},
    )

    for size in (100, 1000):
        results["sql_pipeline"][f"tables_{size}"] = pipeline_benchmark(size)

    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
