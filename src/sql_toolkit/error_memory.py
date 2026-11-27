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
import re
import sqlite3
import sys
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from .error_engine import classify
from .paths import memory_path
from .project import inspect_project

VERSION = "0.1.0"

MEMORY = memory_path()


def timestamp():
    return datetime.now(UTC).isoformat()


def project_identity(project, migrations=None):

    root = Path(project).expanduser().resolve(strict=True)

    report = inspect_project(root, migrations)

    if report["status"] != "ok":
        raise ValueError("Project inspection incomplete")

    identity = hashlib.sha256(
        str(root).encode("utf-8")
    ).hexdigest()

    return identity, report["fingerprint"]


def connect(path):

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    db = sqlite3.connect(path)

    db.row_factory = sqlite3.Row

    db.execute("""
        CREATE TABLE IF NOT EXISTS investigations (
            id INTEGER PRIMARY KEY,
            project_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            sqlstate TEXT NOT NULL,
            target TEXT NOT NULL,
            diagnosis TEXT NOT NULL,
            resolution TEXT NOT NULL,
            reviewed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            reviewed_at TEXT
        )
    """)

    db.execute("""
        CREATE INDEX IF NOT EXISTS memory_lookup_idx
        ON investigations(
            project_id,
            sqlstate,
            target,
            fingerprint
        )
    """)

    db.commit()

    return db


def validate_target(target):

    target = target.strip().lower()

    if not re.fullmatch(
        r"[a-z0-9_$.]{1,128}", target
    ):
        raise ValueError("Invalid target")

    return target


def validate_note(value):

    value = value.strip()

    if not value or len(value) > 2000:
        raise ValueError("Invalid note length")

    patterns = [
        r"(?i)postgres(?:ql)?://",
        r"(?i)bearer\s+\S+",
        r"(?i)(password|api[_-]?key|secret|token)\s*[:=]",
        r"-----BEGIN .*PRIVATE KEY-----",
        r"eyJ[A-Za-z0-9_-]+\."
    ]

    if any(
        re.search(pattern, value)
        for pattern in patterns
    ):
        raise ValueError("Possible sensitive information")

    return value


def remember(
    db,
    identity,
    fingerprint,
    sqlstate,
    target,
    diagnosis,
    resolution
):

    code = classify(sqlstate)["sqlstate"]

    target = validate_target(target)
    diagnosis = validate_note(diagnosis)
    resolution = validate_note(resolution)

    cursor = db.execute("""
        INSERT INTO investigations (
            project_id,
            fingerprint,
            sqlstate,
            target,
            diagnosis,
            resolution,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        identity,
        fingerprint,
        code,
        target,
        diagnosis,
        resolution,
        timestamp()
    ))

    db.commit()

    return {
        "status": "saved",
        "id": cursor.lastrowid,
        "reviewed": False,
        "automatic_fix": False
    }


def review(db, identity, fingerprint, record_id):

    cursor = db.execute("""
        UPDATE investigations
        SET reviewed = 1,
            reviewed_at = ?
        WHERE id = ?
          AND project_id = ?
          AND fingerprint = ?
    """, (
        timestamp(),
        record_id,
        identity,
        fingerprint
    ))

    db.commit()

    return {
        "status": (
            "reviewed"
            if cursor.rowcount == 1
            else "not_found"
        ),
        "id": record_id,
        "automatic_fix": False
    }


def lookup(
    db,
    identity,
    fingerprint,
    sqlstate,
    target,
    limit=5
):

    code = classify(sqlstate)["sqlstate"]
    target = validate_target(target)

    limit = max(1, min(limit, 20))

    rows = db.execute("""
        SELECT
            id,
            fingerprint,
            sqlstate,
            target,
            diagnosis,
            resolution,
            reviewed,
            created_at
        FROM investigations
        WHERE project_id = ?
          AND sqlstate = ?
          AND target = ?
        ORDER BY
            (fingerprint = ?) DESC,
            reviewed DESC,
            id DESC
        LIMIT ?
    """, (
        identity,
        code,
        target,
        fingerprint,
        limit
    )).fetchall()

    results = []

    for row in rows:

        item = dict(row)

        current = (
            item.pop("fingerprint")
            == fingerprint
        )

        item["reviewed"] = bool(
            item["reviewed"]
        )

        item["schema_changed"] = not current

        item["reuse_eligible"] = (
            current and item["reviewed"]
        )

        if not item["reuse_eligible"]:

            item["resolution"] = None

        results.append(item)

    return {
        "status": (
            "ok" if results else "not_found"
        ),
        "sqlstate": code,
        "target": target,
        "results": results,
        "automatic_fix": False,
        "root_cause_verified": False
    }


def selftest():

    with TemporaryDirectory() as directory:

        root = Path(directory)
        path = root / "test.sqlite3"

        identity = "fixture-project"
        fingerprint = "fixture-version-1"

        with closing(connect(path)) as db:

            empty = lookup(
                db, identity, fingerprint,
                "42P01", "orders"
            )

            saved = remember(
                db,
                identity,
                fingerprint,
                "42P01",
                "orders",
                "Table missing in test fixture.",
                "Review migration ordering."
            )

            pending = lookup(
                db, identity, fingerprint,
                "42P01", "orders"
            )

            approval = review(
                db,
                identity,
                fingerprint,
                saved["id"]
            )

            current = lookup(
                db, identity, fingerprint,
                "42P01", "orders"
            )

            stale = lookup(
                db, identity, "new-version",
                "42P01", "orders"
            )

            isolated = lookup(
                db, "another-project", fingerprint,
                "42P01", "orders"
            )

        with closing(connect(path)) as db:

            persisted = lookup(
                db, identity, fingerprint,
                "42P01", "orders"
            )

        tests = {
            "empty_memory": (
                empty["status"] == "not_found"
            ),
            "record_created": (
                saved["status"] == "saved"
            ),
            "review_required": (
                pending["results"][0]["resolution"]
                is None
            ),
            "manual_review": (
                approval["status"] == "reviewed"
            ),
            "reviewed_solution": (
                current["results"][0]["reuse_eligible"]
                is True
            ),
            "stale_solution_blocked": (
                stale["results"][0]["reuse_eligible"]
                is False
            ),
            "stale_solution_hidden": (
                stale["results"][0]["resolution"]
                is None
            ),
            "project_isolation": (
                isolated["status"] == "not_found"
            ),
            "persistent_storage": (
                persisted["status"] == "ok"
            ),
            "no_automatic_fix": (
                current["automatic_fix"] is False
            )
        }

        try:

            validate_note(
                "password=example"
            )

            tests["secret_pattern_rejected"] = False

        except ValueError:

            tests["secret_pattern_rejected"] = True

        return {
            "status": (
                "ok"
                if all(tests.values())
                else "failed"
            ),
            "tests": tests,
            "test_storage": "temporary",
            "postgresql_sql_executed": False,
            "postgresql_modified": False
        }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "command",
        choices=[
            "selftest",
            "init",
            "remember",
            "find",
            "review"
        ]
    )

    parser.add_argument("--project")
    parser.add_argument("--migrations")
    parser.add_argument("--sqlstate")
    parser.add_argument("--target")
    parser.add_argument("--diagnosis")
    parser.add_argument("--resolution")
    parser.add_argument("--id", type=int)

    parser.add_argument(
        "--limit", type=int, default=5
    )

    args = parser.parse_args()

    if args.command == "selftest":

        report = selftest()

    else:

        if not args.project:
            parser.error("--project is required")

        if (
            args.command in ("remember", "find")
            and (not args.sqlstate or not args.target)
        ):
            parser.error(
                "SQLSTATE and target required"
            )

        if (
            args.command == "remember"
            and (not args.diagnosis or not args.resolution)
        ):
            parser.error(
                "Diagnosis and resolution required"
            )

        if (
            args.command == "review"
            and (not args.id or args.id < 1)
        ):
            parser.error("Valid record ID required")

        identity, fingerprint = project_identity(
            args.project,
            args.migrations
        )

        with closing(connect(MEMORY)) as db:

            if args.command == "init":

                count = db.execute("""
                    SELECT COUNT(*)
                    FROM investigations
                    WHERE project_id = ?
                """, (identity,)).fetchone()[0]

                report = {
                    "status": "ok",
                    "records": count
                }

            elif args.command == "remember":

                report = remember(
                    db,
                    identity,
                    fingerprint,
                    args.sqlstate,
                    args.target,
                    args.diagnosis,
                    args.resolution
                )

            elif args.command == "find":

                report = lookup(
                    db,
                    identity,
                    fingerprint,
                    args.sqlstate,
                    args.target,
                    args.limit
                )

            elif args.command == "review":

                report = review(
                    db,
                    identity,
                    fingerprint,
                    args.id
                )

        report.update({
            "tool": "sql-toolkit-error-memory",
            "version": VERSION,
            "postgresql_sql_executed": False,
            "postgresql_modified": False
        })

    print(json.dumps(
        report,
        ensure_ascii=True,
        separators=(",", ":")
    ))

    return (
        1 if report["status"] == "failed"
        else 0
    )


if __name__ == "__main__":

    try:

        sys.exit(main())

    except (
        OSError,
        ValueError,
        RuntimeError,
        sqlite3.Error
    ):

        print(json.dumps({
            "status": "blocked",
            "reason": "memory_operation_failed",
            "postgresql_modified": False
        }))

        sys.exit(1)
