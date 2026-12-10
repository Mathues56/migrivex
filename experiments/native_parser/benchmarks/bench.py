"""Benchmark: native libpg_query (via ctypes) vs pglast (Cython binding).

Reports parse throughput and latency. This is a *feasibility* number, not a
production claim: ctypes adds per-call overhead that a C extension or cffi
binding would not. It answers only "is the native path in the same order of
magnitude as pglast", which the migration decision needs.

Writes benchmarks/benchmark.json. No network, no database.
"""

import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bindings"))

from pg_native import load_default  # noqa: E402

CORPUS = [
    "CREATE TABLE public.a (id int primary key);",
    "CREATE TABLE app.orders (id bigint primary key, user_id bigint references app.users(id), total numeric(12,2), created_at timestamptz default now());",
    "SELECT * FROM app.orders WHERE id = 1;",
    "WITH recent AS (SELECT * FROM app.orders LIMIT 10) SELECT * FROM recent;",
    "GRANT SELECT ON app.orders TO reader;",
    "CREATE POLICY p ON app.orders USING (user_id = 1);",
    "ALTER TABLE app.orders ADD COLUMN note text;",
    "INSERT INTO app.orders (id, total) VALUES (1, 2.0), (2, 3.0);",
]


def timeit(func, iterations):
    samples = []
    for _ in range(iterations):
        start = time.perf_counter()
        func()
        samples.append((time.perf_counter() - start) * 1000.0)
    return samples


def bench_native(parser, iterations=200):
    def run():
        for sql in CORPUS:
            parser.parse_json(sql)
    return timeit(run, iterations)


def bench_native_raw(parser, iterations=200):
    """Only the ctypes call + free, returning the raw JSON string.

    This matches pglast's parse_sql_json (which returns JSON text without
    decoding), isolating binding overhead from json.loads.
    """
    lib = parser._lib

    def run():
        for sql in CORPUS:
            result = lib.pg_query_parse(sql.encode("utf-8"))
            lib.pg_query_free_parse_result(result)
    return timeit(run, iterations)


def bench_pglast(iterations=200):
    from pglast import parse_sql

    def run():
        for sql in CORPUS:
            parse_sql(sql)
    return timeit(run, iterations)


def bench_pglast_json(iterations=200):
    """Apples-to-apples with native parse_json: raw JSON, no AST objects."""
    from pglast.parser import parse_sql_json

    def run():
        for sql in CORPUS:
            parse_sql_json(sql)
    return timeit(run, iterations)


def summarize(name, samples):
    return {
        "name": name,
        "iterations": len(samples),
        "median_ms": round(statistics.median(samples), 3),
        "p95_ms": round(sorted(samples)[int(len(samples) * 0.95)], 3),
        "min_ms": round(min(samples), 3),
    }


def main():
    parser = load_default()
    # Warm up both.
    bench_native(parser, 20)
    bench_pglast(20)
    bench_pglast_json(20)

    native = bench_native(parser)
    native_raw = bench_native_raw(parser)
    pglast = bench_pglast()
    pglast_json = bench_pglast_json()

    report = {
        "corpus_size": len(CORPUS),
        "note": (
            "native_raw = ctypes call+free only (no json.loads), the direct "
            "analogue of pglast_json. native_ctypes = reference binding "
            "(call+free+json.loads). pglast_cython = parse to AST objects."
        ),
        "native_raw": summarize("native_raw", native_raw),
        "native_ctypes": summarize("native_ctypes", native),
        "pglast_cython": summarize("pglast_cython", pglast),
        "pglast_json": summarize("pglast_json", pglast_json),
    }
    report["ratio_native_raw_over_pglast_json"] = round(
        report["native_raw"]["median_ms"] / report["pglast_json"]["median_ms"], 2
    )

    out = ROOT / "benchmarks" / "benchmark.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
