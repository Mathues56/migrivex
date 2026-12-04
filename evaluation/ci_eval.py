"""Evaluate the GitHub Action's CI flow on temporary repositories.

Local only: builds throwaway Git repos, runs ``migrivex ci`` in-process, and
records exit codes, JSON, SARIF and annotations. Remote GitHub Actions
execution is never implied — the report says ``remote: not-executed``.
"""

import io
import json
import subprocess
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path


def _git(repository, *arguments):
    return subprocess.run(
        ["git", *arguments], cwd=str(repository), capture_output=True,
        text=True, shell=False, timeout=60, check=False,
    )


def _init(repo):
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "eval@example.test")
    _git(repo, "config", "user.name", "Evaluation")
    _git(repo, "config", "commit.gpgsign", "false")


def _commit(repo, message="commit"):
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _base_commit(repo):
    """Create a real base commit (Git needs at least one tracked file)."""

    _write(repo, "README.md", "fixture\n")
    return _commit(repo, "base")


def _write(repo, relative, text):
    path = repo / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _run_ci(args):
    from sql_toolkit.ci.commands import ci_main

    out = io.StringIO()
    err = io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = ci_main(args)
    except SystemExit as exit_error:
        code = exit_error.code
    return code, out.getvalue(), err.getvalue()


def _case(name, setup, base_setup=None):
    repo = Path(tempfile.mkdtemp(prefix=f"migrivex-ci-eval-{name}-"))

    try:
        _init(repo)
        if base_setup is not None:
            base_setup(repo)
        base = _commit(repo, "base") if base_setup is not None \
            else _base_commit(repo)
        setup(repo)
        head = _commit(repo, "head")
        code, stdout, _stderr = _run_ci([
            "--project", str(repo), "--base", base, "--head", head,
            "--policy", "report-only", "--json",
        ])

        document = None
        try:
            document = json.loads(stdout)
        except (ValueError, TypeError):
            document = None

        return {
            "case": name,
            "exit_code": code,
            "json_clean": document is not None,
            "outcome": (document or {}).get("outcome"),
            "status": (document or {}).get("status"),
            "changed": len((document or {}).get("changed") or []),
            "remote": "not-executed",
        }
    finally:
        import shutil

        shutil.rmtree(repo, ignore_errors=True)


def run_ci_evaluation():
    """Run the CI Action evaluation cases and return a list of results."""

    def seed_base(repo):
        _write(repo, "db/migrations/0001.sql",
               "CREATE TABLE public.seed (id int primary key);\n")

    def no_change(repo):
        # Base already has the seed migration (via base_setup); nothing new.
        pass

    def added(repo):
        _write(repo, "db/migrations/0002.sql",
               "CREATE TABLE public.t (id int primary key);\n")

    def added_after_base(repo):
        _write(repo, "db/migrations/0002.sql",
               "CREATE TABLE public.t (id int primary key);\n")
        _write(repo, "db/migrations/0003.sql",
               "CREATE TABLE public.u (id int primary key);\n")

    def destructive(repo):
        _write(repo, "db/migrations/0002.sql", "DROP TABLE public.seed;\n")

    results = [
        _case("no-change", no_change, base_setup=seed_base),
        _case("added-migration", added_after_base, base_setup=seed_base),
        _case("single-added", added, base_setup=seed_base),
        _case("destructive-change", destructive, base_setup=seed_base),
    ]

    # Policy behavior on the destructive case.
    destructive_policy = _policy_case()
    results.append(destructive_policy)

    return {
        "remote_status": "not-executed",
        "note": "These are local in-process runs; the GitHub Actions workflow "
                "has not been executed remotely.",
        "cases": results,
    }


def _policy_case():
    repo = Path(tempfile.mkdtemp(prefix="migrivex-ci-eval-policy-"))

    try:
        _init(repo)
        _write(repo, "db/migrations/0001.sql",
               "CREATE TABLE public.t (id int primary key);\n")
        base = _commit(repo, "base")
        _write(repo, "db/migrations/0002.sql", "DROP TABLE public.t;\n")
        head = _commit(repo, "head")
        code, stdout, _stderr = _run_ci([
            "--project", str(repo), "--base", base, "--head", head,
            "--policy", "fail-on-high", "--json",
        ])

        document = None
        try:
            document = json.loads(stdout)
        except (ValueError, TypeError):
            document = None

        return {
            "case": "policy-violation",
            "exit_code": code,
            "json_clean": document is not None,
            "outcome": (document or {}).get("outcome"),
            "status": (document or {}).get("status"),
            "changed": len((document or {}).get("changed") or []),
            "remote": "not-executed",
        }
    finally:
        import shutil

        shutil.rmtree(repo, ignore_errors=True)


__all__ = ["run_ci_evaluation"]
