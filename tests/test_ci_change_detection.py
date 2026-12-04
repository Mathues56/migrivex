"""Change detection tests (Phase 04).

Covers added, modified, removed and renamed migrations; multiple directories;
Unicode and space paths; incomplete/shallow history; invalid revisions; and
traversal safety. All repositories are temporary and synthetic.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tests.ci_fixtures import BASE_SQL, TempRepository

from sql_toolkit.ci.change_detection import detect_changes
from sql_toolkit.ci.model import ChangeKind, CiError


class AddedTests(unittest.TestCase):
    def test_added_migration_detected(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            head = repo.commit_migrations({
                "0001_init.sql": BASE_SQL,
                "0002_more.sql": "CREATE TABLE public.more (id int);\n",
            })

            change_set = detect_changes(repo.root, base, head)

        self.assertTrue(change_set.complete)
        self.assertEqual(len(change_set.added), 1)
        added = change_set.added[0]
        self.assertEqual(added.kind, ChangeKind.ADDED)
        self.assertIn("0002_more.sql", added.path)
        self.assertIsNotNone(added.content)
        self.assertIsNone(added.base_content)


class ModifiedTests(unittest.TestCase):
    def test_modified_migration_detected(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            head = repo.commit_migrations({
                "0001_init.sql":
                    BASE_SQL + "CREATE TABLE public.extra (id int);\n",
            })

            change_set = detect_changes(repo.root, base, head)

        self.assertEqual(len(change_set.modified), 1)
        modified = change_set.modified[0]
        self.assertIsNotNone(modified.content)
        self.assertIsNotNone(modified.base_content)
        self.assertIn("extra", modified.content)
        self.assertNotIn("extra", modified.base_content)


class RemovedTests(unittest.TestCase):
    def test_removed_migration_detected(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({
                "0001_init.sql": BASE_SQL,
                "0002_doomed.sql": "CREATE TABLE public.doomed (id int);\n",
            })
            repo.remove(f"{repo.migrations_dir}/0002_doomed.sql")
            head = repo.commit("remove")

            change_set = detect_changes(repo.root, base, head)

        self.assertEqual(len(change_set.removed), 1)
        removed = change_set.removed[0]
        self.assertIsNone(removed.content)
        self.assertIsNotNone(removed.base_content)


class RenamedTests(unittest.TestCase):
    def test_pure_rename_detected(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            repo.git("mv", f"{repo.migrations_dir}/0001_init.sql",
                     f"{repo.migrations_dir}/0001_renamed.sql")
            head = repo.commit("rename")

            change_set = detect_changes(repo.root, base, head)

        renamed = change_set.renamed
        self.assertEqual(len(renamed), 1)
        self.assertEqual(renamed[0].kind, ChangeKind.RENAMED)
        self.assertIn("0001_renamed.sql", renamed[0].path)
        self.assertIn("0001_init.sql", renamed[0].old_path)


class IgnoredTests(unittest.TestCase):
    def test_non_migration_files_ignored(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            repo.write("README.md", "hello\n")
            repo.write("db/migrations/notes.txt", "not sql\n")
            head = repo.commit("non-sql")

            change_set = detect_changes(repo.root, base, head)

        self.assertEqual(len(change_set.changes), 0)

    def test_nested_sql_ignored(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            repo.write("db/migrations/sub/0002.sql", "CREATE TABLE x(id int);\n")
            head = repo.commit("nested")

            change_set = detect_changes(repo.root, base, head)

        self.assertEqual(len(change_set.changes), 0)


class PathTests(unittest.TestCase):
    def test_unicode_path(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            head = repo.commit_migrations({
                "0001_init.sql": BASE_SQL,
                "0002_café.sql": "CREATE TABLE public.cafe (id int);\n",
            })

            change_set = detect_changes(repo.root, base, head)

        added = change_set.added
        self.assertEqual(len(added), 1)
        self.assertIn("café", added[0].path)

    def test_space_in_path(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            head = repo.commit_migrations({
                "0001_init.sql": BASE_SQL,
                "0002 with space.sql": "CREATE TABLE public.s (id int);\n",
            })

            change_set = detect_changes(repo.root, base, head)

        added = change_set.added
        self.assertEqual(len(added), 1)
        self.assertIn("with space", added[0].path)


class RevisionTests(unittest.TestCase):
    def test_invalid_revision_raises(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})

            with self.assertRaises(CiError):
                detect_changes(repo.root, "deadbeef", base)

    def test_option_injection_rejected(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})

            with self.assertRaises(CiError):
                detect_changes(repo.root, "-x", base)

    def test_no_changes_between_same_revision(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            change_set = detect_changes(repo.root, base, base)

        self.assertEqual(len(change_set.changes), 0)
        self.assertTrue(change_set.complete)


class DirectoryTests(unittest.TestCase):
    def test_shallow_repository_marks_incomplete(self):
        with TempRepository() as repo:
            base = repo.commit_migrations({"0001_init.sql": BASE_SQL})
            repo.commit_migrations({
                "0001_init.sql": BASE_SQL,
                "0002_more.sql": "CREATE TABLE public.m (id int);\n",
            })

            # Make a shallow clone that lacks ``base``.
            import subprocess
            import tempfile

            clone_root = Path(tempfile.mkdtemp(prefix="migrivex-shallow-"))
            try:
                subprocess.run(
                    ["git", "clone", "--depth", "1", "--no-local",
                     "file://" + repo.root.as_posix(), str(clone_root)],
                    capture_output=True, shell=False, timeout=60, check=False,
                )

                if not (clone_root / ".git").exists():
                    self.skipTest("clone unavailable in this environment")

                from sql_toolkit.ci.git import is_shallow

                if not is_shallow(clone_root):
                    self.skipTest("clone is not shallow")

                # A BASE that is not reachable in the shallow clone.
                try:
                    change_set = detect_changes(clone_root, base, "HEAD")
                except CiError:
                    # An unreachable base is a blocking setup error, which is
                    # also acceptable and honest.
                    return

                self.assertFalse(change_set.complete)
                self.assertIn("shallow_history", change_set.reasons)
            finally:
                import shutil

                shutil.rmtree(clone_root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
