"""Shared fixtures for the CI test suite (Phase 04).

Builds throwaway Git repositories with synthetic migrations. Everything is
offline and local; no private migration is used. The helper never runs
project code and never touches a database.
"""

import subprocess
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def _git(repository, *arguments):
    completed = subprocess.run(
        ["git", *arguments],
        cwd=str(repository),
        capture_output=True,
        text=True,
        shell=False,
        timeout=60,
        check=False,
    )

    if completed.returncode != 0:
        raise RuntimeError(
            "git failed: " + completed.stderr.strip()
        )

    return completed.stdout


class TempRepository:
    """A temporary Git repository with a migration directory.

    Use as a context manager::

        with TempRepository() as repo:
            repo.commit_migrations({"0001_init.sql": "CREATE TABLE ...;"})
    """

    def __init__(self, migrations_dir="db/migrations"):
        self.migrations_dir = migrations_dir
        self.root = None

    def __enter__(self):
        self.root = Path(tempfile.mkdtemp(prefix="migrivex-ci-")).resolve()
        _git(self.root, "init", "-q")
        _git(self.root, "config", "user.email", "ci@example.test")
        _git(self.root, "config", "user.name", "CI Fixture")
        _git(self.root, "config", "commit.gpgsign", "false")
        (self.root / self.migrations_dir).mkdir(parents=True, exist_ok=True)
        return self

    def __exit__(self, *exc):
        import shutil

        if self.root is not None:
            shutil.rmtree(self.root, ignore_errors=True)

    # -- helpers -----------------------------------------------------------

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def remove(self, relative):
        path = self.root / relative

        if path.exists():
            path.unlink()

    def commit(self, message="commit"):
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", message)
        return _git(self.root, "rev-parse", "HEAD").strip()

    def commit_migrations(self, migrations, message="migrations"):
        for name, text in migrations.items():
            self.write(f"{self.migrations_dir}/{name}", text)
        return self.commit(message)

    def rev(self, reference):
        return _git(self.root, "rev-parse", reference).strip()

    def git(self, *arguments):
        return _git(self.root, *arguments)


BASE_SQL = "CREATE TABLE public.users (id serial primary key);\n"
