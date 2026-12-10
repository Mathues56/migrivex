if __name__ == "__main__" and not __package__:
    _sys = __import__("sys")
    _pathlib = __import__("pathlib")
    _runpy = __import__("runpy")
    _root = str(_pathlib.Path(__file__).resolve().parents[1])
    if _root not in _sys.path:
        _sys.path.insert(0, _root)
    _runpy.run_module(
        "sql_toolkit." + _pathlib.Path(__file__).stem,
        run_name="__main__",
        alter_sys=True,
    )
    raise SystemExit(0)

import argparse
import json
import re
import sys


from .incremental_cache import cached_extract, engine_signature, project_key
from .project import MAX_FILE_SIZE, resolve_project
from .parser_backend import ParseError

VERSION = "0.2.0"


def compact(value):
    return json.dumps(
        value,
        ensure_ascii=True,
        separators=(",", ":")
    )


def deduplicate(items):
    unique = {}

    for item in items:
        key = json.dumps(
            item,
            sort_keys=True,
            ensure_ascii=True
        )

        unique[key] = item

    return list(unique.values())


def rank(name, query):

    name = str(name or "").lower()

    if name == query:
        return 300

    if name.split(".")[-1] == query:
        return 200

    if query in name:
        return 100

    return 0


def optimize(project, query, budget, migrations=None):

    query = query.strip().lower()

    if not re.fullmatch(
        r"[a-z0-9_$. -]{1,128}", query
    ):
        raise ValueError("Invalid query")

    if not 1500 <= budget <= 24000:
        raise ValueError("Invalid budget")

    root, directory, files, kind, skipped = (
        resolve_project(project, migrations)
    )

    objects = []
    edges = []
    errors = []
    source_bytes = 0
    clean = 0
    indexed = 0
    reused = 0
    identity = project_key(root, directory)
    signature = engine_signature()

    for file in files:

        try:

            if not file.resolve().is_relative_to(directory):
                raise ValueError("Invalid path")

            with file.open("rb") as handle:
                raw = handle.read(MAX_FILE_SIZE + 1)

            if len(raw) > MAX_FILE_SIZE:
                raise ValueError("File too large")

            source_bytes += len(raw)

            payload, hit = cached_extract(
                raw,
                file.name,
                identity,
                signature
            )

            if hit:
                reused += 1
            else:
                indexed += 1

            objects.extend(payload["objects"])
            edges.extend(payload["relationships"])

            clean += 1

        except (ParseError, OSError, ValueError):

            errors.append(file.name)

    matches = [
        edge for edge in edges
        if rank(edge["source"], query)
        or rank(edge["target"], query)
    ]

    related = {
        name
        for edge in matches
        for name in (
            edge["source"],
            edge["target"]
        )
    }

    selected = []

    for obj in objects:

        name = obj.get("name")

        score = max(
            rank(name, query),
            rank(obj.get("table"), query)
        )

        if not score and name in related:
            score = 50

        if score:

            selected.append({
                **obj,
                "relevance": score
            })

    selected.sort(
        key=lambda obj: (
            -obj["relevance"],
            0 if obj["kind"] == "table" else 1,
            obj["file"],
            obj["line"]
        )
    )

    matches.sort(
        key=lambda edge: (
            -max(
                rank(edge["source"], query),
                rank(edge["target"], query)
            ),
            edge["file"],
            edge["statement_start_line"]
        )
    )

    selected = deduplicate(selected)
    matches = deduplicate(matches)

    report = {
        "tool": "sql-toolkit-context",
        "version": VERSION,
        "status": (
            "partial" if errors or skipped else
            "empty" if not files else
            "ok" if selected or matches else
            "not_found"
        ),
        "query": query,
        "project_type": kind,
        "scope": "historical_migrations",
        "files_scanned": clean,
        "files_with_errors": len(errors),
        "skipped_files": skipped,
        "source_bytes": source_bytes,
        "cache": {
            "indexed": indexed,
            "reused": reused
        },
        "budget_characters": budget,
        "total_objects": len(selected),
        "total_relationships": len(matches),
        "objects": [],
        "relationships": [],
        "truncated": True,
        "output_characters": 0,
        "live_database_verified": False,
        "semantic_validation": False,
        "sql_executed": False,
        "database_modified": False
    }

    groups = {
        "objects": selected,
        "relationships": matches
    }

    if len(compact(report)) + 32 > budget:
        raise ValueError("Budget too small")

    maximum = max(
        len(selected),
        len(matches)
    )

    for index in range(maximum):

        for key, items in groups.items():

            if index >= len(items):
                continue

            report[key].append(items[index])

            if len(compact(report)) + 32 > budget:

                report[key].pop()

    report["truncated"] = any(
        len(report[key]) < len(items)
        for key, items in groups.items()
    )

    for _ in range(5):

        report["output_characters"] = len(
            compact(report)
        )

    if len(compact(report)) > budget:
        raise RuntimeError("Budget exceeded")

    return report


def selftest():

    from pathlib import Path
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as directory:

        root = Path(directory)

        migrations = root / "migrations"
        migrations.mkdir()

        source = """
        CREATE TABLE public.customers (
            id bigint PRIMARY KEY
        );

        CREATE TABLE public.orders (
            id bigint PRIMARY KEY,
            customer_id bigint
                REFERENCES public.customers(id)
        );
        """

        (migrations / "0001.sql").write_text(
            source,
            encoding="utf-8"
        )

        normal = optimize(root, "orders", 4000)
        limited = optimize(root, "orders", 1500)
        unknown = optimize(root, "unknown_object", 4000)

        tests = {
            "query_found": normal["status"] == "ok",
            "direct_object": any(
                item["name"] == "public.orders"
                for item in normal["objects"]
            ),
            "related_object": any(
                item["name"] == "public.customers"
                for item in normal["objects"]
            ),
            "relationship_found": (
                normal["total_relationships"] == 1
            ),
            "budget_respected": (
                len(compact(limited)) <= 1500
            ),
            "unknown_query": (
                unknown["status"] == "not_found"
            ),
            "length_verified": (
                normal["output_characters"]
                == len(compact(normal))
            ),
            "no_sql_execution": (
                normal["sql_executed"] is False
            )
        }

        return {
            "status": (
                "ok" if all(tests.values())
                else "failed"
            ),
            "tests": tests
        }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=["selftest", "inspect"]
    )

    parser.add_argument("query", nargs="?")
    parser.add_argument("--project")
    parser.add_argument("--migrations")
    parser.add_argument(
        "--budget",
        type=int,
        default=4000
    )

    args = parser.parse_args()

    if args.command == "selftest":

        report = selftest()

    else:

        if not args.project or not args.query:
            parser.error("Project and query required")

        report = optimize(
            args.project,
            args.query,
            args.budget,
            args.migrations
        )

    print(compact(report))

    return {
        "ok": 0,
        "not_found": 0,
        "partial": 2,
        "empty": 2,
        "failed": 1
    }.get(report["status"], 1)


if __name__ == "__main__":

    try:

        sys.exit(main())

    except (OSError, ValueError, RuntimeError):

        print(compact({
            "status": "blocked",
            "reason": "context_analysis_failed"
        }))

        sys.exit(1)
