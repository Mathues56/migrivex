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
import hashlib
import json
import os
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory


from .dependency_graph import extract_relationships
from .paths import cache_directory
from .postgres_ast import extract
from .project import MAX_FILE_SIZE, resolve_project
from .parser_backend import ParseError

VERSION = "0.2.0"

# Bumped whenever the stored payload schema changes so previously written
# cache records are treated as misses instead of being reinterpreted.
SCHEMA_VERSION = 2

ROOT = Path(__file__).resolve().parents[2]
CACHE = cache_directory()

MAX_CACHE_SIZE = 64 * 1024 * 1024


def digest(content):
    return hashlib.sha256(content).hexdigest()


def engine_signature():

    directory = Path(__file__).resolve().parent

    payload = [
        VERSION,
        str(SCHEMA_VERSION),
        version("pglast")
    ]

    for name in (
        "source_location.py",
        "postgres_ast.py",
        "dependency_graph.py",
        "dependency_graph_v2.py",
        "project.py",
        "incremental_cache.py"
    ):

        payload.append(
            digest((directory / name).read_bytes())
        )

    return digest(
        "|".join(payload).encode("utf-8")
    )


def atomic_write(path, data):

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary = None

    try:

        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            delete=False
        ) as handle:

            temporary = Path(handle.name)

            json.dump(
                data,
                handle,
                ensure_ascii=True,
                separators=(",", ":")
            )

        os.replace(temporary, path)

    finally:

        if temporary and temporary.exists():
            temporary.unlink()


def read_cache(path, expected_key):

    try:

        if path.stat().st_size > MAX_CACHE_SIZE:
            return None

        with path.open(
            encoding="utf-8"
        ) as handle:

            record = json.load(handle)

        if not isinstance(record, dict):
            return None

        if record.get("key") != expected_key:
            return None

        if record.get("schema_version") != SCHEMA_VERSION:
            return None

        payload = record.get("payload")

        if not isinstance(payload, dict):
            return None

        if payload.get("schema_version") != SCHEMA_VERSION:
            return None

        for field in (
            "objects",
            "relationships"
        ):

            items = payload.get(field)

            if not isinstance(items, list):
                return None

            if not all(
                isinstance(item, dict)
                for item in items
            ):
                return None

        if not isinstance(
            payload.get("statements"), int
        ):
            return None

        return payload

    except (
        OSError,
        ValueError,
        TypeError
    ):

        return None


def cached_extract(
    raw,
    filename,
    project_key,
    signature,
    cache_dir=CACHE
):

    if len(raw) > MAX_FILE_SIZE:
        raise ValueError("File too large")

    key = digest(
        json.dumps([
            signature,
            project_key,
            filename,
            digest(raw)
        ]).encode("utf-8")
    )

    filename_key = digest(
        filename.encode("utf-8")
    )

    path = (
        Path(cache_dir)
        / project_key
        / (filename_key + ".json")
    )

    payload = read_cache(path, key)

    if payload is not None:

        return payload, True

    source = raw.decode("utf-8-sig")

    analysis = extract(
        source,
        filename
    )

    relationships = extract_relationships(
        source,
        filename
    )

    payload = {
        "schema_version": SCHEMA_VERSION,
        "statements": analysis["statements"],
        "objects": analysis["objects"],
        "relationships": relationships
    }

    atomic_write(path, {
        "key": key,
        "schema_version": SCHEMA_VERSION,
        "payload": payload
    })

    return payload, False


def project_key(root, directory):

    return digest(
        json.dumps([
            str(root),
            str(directory)
        ]).encode("utf-8")
    )


def build_index(
    project,
    migrations=None,
    cache_dir=CACHE
):

    root, directory, files, kind, skipped = (
        resolve_project(project, migrations)
    )

    identity = project_key(root, directory)
    signature = engine_signature()

    indexed = 0
    reused = 0
    statements = 0
    objects = 0
    relationships = 0
    errors = []

    for file in files:

        try:

            if not file.resolve().is_relative_to(
                directory
            ):
                raise ValueError("Invalid path")

            with file.open("rb") as handle:

                raw = handle.read(MAX_FILE_SIZE + 1)

            payload, hit = cached_extract(
                raw,
                file.name,
                identity,
                signature,
                cache_dir
            )

            if hit:
                reused += 1
            else:
                indexed += 1

            statements += payload["statements"]
            objects += len(payload["objects"])
            relationships += len(
                payload["relationships"]
            )

        except (
            ParseError,
            OSError,
            ValueError
        ):

            errors.append(file.name)

    return {
        "tool": "sql-toolkit-incremental-cache",
        "version": VERSION,
        "status": (
            "partial" if errors or skipped else
            "empty" if not files else
            "ok"
        ),
        "project_type": kind,
        "files": len(files),
        "indexed": indexed,
        "reused": reused,
        "skipped": skipped,
        "errors": errors,
        "statements": statements,
        "objects": objects,
        "relationships": relationships,
        "sql_executed": False,
        "database_modified": False
    }


def selftest():

    with TemporaryDirectory() as temporary:

        root = Path(temporary)
        migrations = root / "migrations"
        migrations.mkdir()

        cache = root / "test-cache"

        first = migrations / "0001.sql"
        second = migrations / "0002.sql"

        first.write_text(
            "CREATE TABLE public.example (id bigint);",
            encoding="utf-8"
        )

        cold = build_index(
            root,
            cache_dir=cache
        )

        warm = build_index(
            root,
            cache_dir=cache
        )

        second.write_text(
            "CREATE TABLE public.items (id bigint);",
            encoding="utf-8"
        )

        added = build_index(
            root,
            cache_dir=cache
        )

        first.write_text(
            "CREATE TABLE public.example (id integer);",
            encoding="utf-8"
        )

        changed = build_index(
            root,
            cache_dir=cache
        )

        second.unlink()

        removed = build_index(
            root,
            cache_dir=cache
        )

        for record in cache.rglob("*.json"):

            record.write_text(
                "invalid-json",
                encoding="utf-8"
            )

        recovered = build_index(
            root,
            cache_dir=cache
        )

        tests = {
            "cold_index": cold["indexed"] == 1,
            "warm_cache": warm["reused"] == 1,
            "no_reprocessing": warm["indexed"] == 0,
            "new_file": added["indexed"] == 1,
            "unchanged_file": added["reused"] == 1,
            "modified_file": changed["indexed"] == 1,
            "removed_file_excluded": removed["files"] == 1,
            "removed_objects_excluded": removed["objects"] == 1,
            "invalid_cache_recovery": recovered["indexed"] == 1,
            "consistent_results": (
                cold["objects"] == warm["objects"]
            ),
            "no_sql_execution": (
                warm["sql_executed"] is False
            )
        }

        return {
            "status": (
                "ok" if all(tests.values())
                else "failed"
            ),
            "tests": tests,
            "database_modified": False
        }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=["selftest", "index"]
    )

    parser.add_argument("--project")
    parser.add_argument("--migrations")

    args = parser.parse_args()

    if args.command == "selftest":

        report = selftest()

    else:

        if not args.project:
            parser.error("--project required")

        report = build_index(
            args.project,
            args.migrations
        )

    print(json.dumps(
        report,
        ensure_ascii=True,
        separators=(",", ":")
    ))

    return {
        "ok": 0,
        "partial": 2,
        "empty": 2,
        "failed": 1
    }.get(report["status"], 1)


if __name__ == "__main__":

    try:

        sys.exit(main())

    except (
        OSError,
        ValueError,
        RuntimeError
    ):

        print(json.dumps({
            "status": "blocked",
            "reason": "cache_operation_failed"
        }))

        sys.exit(1)
