"""Benchmarks for the native parser (Phase 02).

Measures each stage separately so no stage hides another:

- native parse (C call + free, no Python JSON decode)
- JSON decode into a Python dict
- typed AST construction from JSON
- scan (decode tokens)
- fingerprint
- cold vs warm latency
- Python-side memory (tracemalloc) for the typed tree

Writes docs/native-parser/BENCHMARK_RESULTS.json. No claim of superiority is
made without an equivalent measurement of pglast; where pglast has no equivalent
(typed build, scan-decode) only the native number is reported.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

CORPUS = [
    "CREATE TABLE public.a (id int primary key);",
    (
        "CREATE TABLE app.orders (id bigint primary key, user_id bigint "
        "references app.users(id), total numeric(12,2), created_at timestamptz "
        "default now());"
    ),
    "SELECT * FROM app.orders WHERE id = 1;",
    "WITH recent AS (SELECT * FROM app.orders LIMIT 10) SELECT * FROM recent;",
    "GRANT SELECT ON app.orders TO reader;",
    "CREATE POLICY p ON app.orders USING (user_id = 1);",
    "ALTER TABLE app.orders ADD COLUMN note text;",
    "INSERT INTO app.orders (id, total) VALUES (1, 2.0), (2, 3.0);",
]


def _timeit(func, iterations):
    samples = []
    for _ in range(iterations):
        start = time.perf_counter()
        func()
        samples.append((time.perf_counter() - start) * 1000.0)
    return samples


def _summary(name, samples):
    ordered = sorted(samples)
    return {
        "name": name,
        "iterations": len(samples),
        "median_ms": round(statistics.median(samples), 3),
        "p95_ms": round(ordered[int(len(samples) * 0.95)], 3),
        "min_ms": round(ordered[0], 3),
        "max_ms": round(ordered[-1], 3),
    }


def _stages(parser, iterations=200):
    def native():
        for sql in CORPUS:
            parser._library.parse_raw(sql.encode("utf-8"))

    def json_decode():
        for sql in CORPUS:
            parser.parse_sql_json_document(sql)

    def typed():
        for sql in CORPUS:
            parser.parse_sql(sql)

    def scan():
        for sql in CORPUS:
            parser.scan(sql)

    def fingerprint():
        for sql in CORPUS:
            parser.fingerprint(sql)

    for func in (native, json_decode, typed, scan, fingerprint):
        func()  # warm up

    return {
        "native_parse": _summary("native_parse", _timeit(native, iterations)),
        "json_decode": _summary("json_decode", _timeit(json_decode, iterations)),
        "typed_ast": _summary("typed_ast", _timeit(typed, iterations)),
        "scan": _summary("scan", _timeit(scan, iterations)),
        "fingerprint": _summary("fingerprint", _timeit(fingerprint, iterations)),
    }


def _pglast(iterations=200):
    try:
        import pglast
        from pglast.parser import parse_sql_json
    except Exception:
        return None

    def parse_object():
        for sql in CORPUS:
            pglast.parse_sql(sql)

    def parse_json():
        for sql in CORPUS:
            parse_sql_json(sql)

    parse_object()
    parse_json()
    return {
        "pglast_parse_object": _summary(
            "pglast_parse_object", _timeit(parse_object, iterations)
        ),
        "pglast_parse_json": _summary(
            "pglast_parse_json", _timeit(parse_json, iterations)
        ),
    }


def _cold_warm(parser):
    sql = "CREATE TABLE t (a int, b text, c numeric(10,2));"
    cold_start = time.perf_counter()
    parser.parse_sql(sql)
    cold_ms = (time.perf_counter() - cold_start) * 1000.0
    warm = _summary("warm", _timeit(lambda: parser.parse_sql(sql), 500))
    return {"cold_first_call_ms": round(cold_ms, 3), "warm": warm}


def _python_memory(parser):
    sql = "CREATE TABLE t (a int, b text, c numeric(10,2), d timestamptz);"
    tracemalloc.start()
    trees = [parser.parse_sql(sql) for _ in range(500)]
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    # Keep trees alive until measurement done, then release.
    del trees
    return {
        "traced_current_bytes": current,
        "traced_peak_bytes": peak,
        "per_tree_estimate_bytes": current // 500 if current else 0,
    }


def _isolation(parser, iterations=150):
    """Phase 03: in-process vs isolated worker, cold start, warm."""

    from sql_toolkit.native_parser.execution_model import (
        InProcessExecutor,
        IsolatedExecutor,
    )

    SQL = "CREATE TABLE t (a int, b text, c numeric(10,2));"
    inproc = InProcessExecutor(parser)
    inproc_warm = _summary(
        "inproc_warm", _timeit(lambda: inproc.request("parse_json", SQL), iterations)
    )

    import time

    cold_start = time.perf_counter()
    isolated = IsolatedExecutor()
    isolated.start()
    isolated.request("parse_json", SQL)
    cold_ms = (time.perf_counter() - cold_start) * 1000.0
    iso_warm = _summary(
        "isolated_warm",
        _timeit(lambda: isolated.request("parse_json", SQL), iterations),
    )
    isolated.shutdown()

    return {
        "in_process_warm": inproc_warm,
        "isolated_warm": iso_warm,
        "isolated_cold_start_ms": round(cold_ms, 3),
        "overhead_ratio": round(
            iso_warm["median_ms"] / inproc_warm["median_ms"], 2
        )
        if inproc_warm["median_ms"]
        else None,
    }


def _scanner_stages(parser):
    """Phase 03: raw native scan vs full decode, and the achieved speedup."""

    from sql_toolkit.native_parser import ast_schema
    from sql_toolkit.native_parser import scanner as sc

    sql = CORPUS[1]
    payload, _ = parser._library.scan_raw(sql.encode("utf-8"))
    N = 300

    raw = _summary("raw_scan", _timeit(
        lambda: parser._library.scan_raw(sql.encode("utf-8")), N))

    parser.scan("SELECT 1;")  # warm caches
    readable = _summary(
        "decode_cached", _timeit(lambda: sc.decode_scan_result(payload, sql), N)
    )

    # True Phase 02 emulation: rebuild the enum map on *every token lookup*. The
    # earlier once-per-decode clear understated the gain (~1.07x) because a
    # 30-token statement only did two lookups between clears.
    tokens = sc.decode_scan_result(payload, sql)
    lookups = 2 * len(tokens)  # token enum + keyword enum per token

    def uncached():
        for _ in range(lookups):
            ast_schema.raw_enum_values("Token")

    unc = _summary("decode_uncached_phase02_emulation", _timeit(uncached, N))

    # Precise per-lookup cost that the cache eliminated.
    def old_lookup():
        raw = ast_schema.raw_enum_values("Token")
        raw.get(3, "x")

    def new_lookup():
        sc._enum_name_by_number("Token", 3)

    def med_us(fn, n=2000):
        import statistics as st
        samples = []
        for _ in range(n):
            start = time.perf_counter()
            fn()
            samples.append((time.perf_counter() - start) * 1e6)
        return st.median(samples)

    old_us = med_us(old_lookup)
    new_us = med_us(new_lookup)

    return {
        "raw_native_scan": raw,
        "decode_cached": readable,
        "decode_uncached_phase02_emulation": unc,
        "speedup_ratio": round(
            unc["median_ms"] / readable["median_ms"], 2
        ) if readable["median_ms"] else None,
        "enum_lookup_old_us": round(old_us, 1),
        "enum_lookup_new_us": round(new_us, 1),
        "enum_lookup_speedup": round(old_us / new_us, 0) if new_us else None,
    }


def main():
    from sql_toolkit.native_parser import open_parser

    parser = open_parser()
    report = {
        "library": parser.info.libpg_query_version,
        "pg_version_num": parser.info.pg_version_num,
        "corpus_size": len(CORPUS),
        "stages": _stages(parser),
        "cold_warm": _cold_warm(parser),
        "python_memory": _python_memory(parser),
        "isolation": _isolation(parser),
        "scanner": _scanner_stages(parser),
        "environment": {
            "python": sys.version.split()[0],
            "platform": __import__("platform").platform(),
            "machine": __import__("platform").machine(),
        },
    }
    reference = _pglast()
    if reference:
        report["reference"] = reference
    else:
        report["reference"] = "pglast not installed"

    out = ROOT / "docs" / "native-parser" / "BENCHMARK_RESULTS.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
