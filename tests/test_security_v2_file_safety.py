"""Defensive file safety and resource accounting tests."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sql_toolkit.security_v2.file_safety import (
    FileSafetyError,
    fingerprint,
    read_bounded,
    validate_directory_chain,
)
from sql_toolkit.security_v2.limits import SecurityLimits
from sql_toolkit.security_v2.project_loader import (
    load_migrations,
)


class FileSafetyTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name).resolve()
        self.path = self.root / "001.sql"

        self.data = b"CREATE TABLE public.sample (id int);"
        self.path.write_bytes(self.data)

    def test_regular_file(self):
        snapshot = read_bounded(
            self.path,
            self.root,
            len(self.data),
        )

        self.assertEqual(snapshot.data, self.data)

        self.assertEqual(
            snapshot.bytes_read,
            len(self.data),
        )

    def test_exact_byte_boundary(self):
        snapshot = read_bounded(
            self.path,
            self.root,
            len(self.data),
        )

        self.assertEqual(
            snapshot.bytes_read,
            len(self.data),
        )

    def test_insufficient_budget(self):
        with self.assertRaisesRegex(
            FileSafetyError,
            "migration_byte_limit",
        ):
            read_bounded(
                self.path,
                self.root,
                len(self.data) - 1,
            )

    def test_zero_budget(self):
        with self.assertRaises(FileSafetyError):
            read_bounded(
                self.path,
                self.root,
                0,
            )

    def test_empty_file_zero_budget(self):
        self.path.write_bytes(b"")

        snapshot = read_bounded(
            self.path,
            self.root,
            0,
        )

        self.assertEqual(snapshot.bytes_read, 0)
        self.assertEqual(snapshot.data, b"")

    def test_invalid_budget(self):
        for value in (-1, True, "10", 1.5):
            with (
                self.subTest(value=value),
                self.assertRaises(ValueError),
            ):
                read_bounded(
                    self.path,
                    self.root,
                    value,
                )

    def test_outside_root_rejected(self):
        other = self.root / "unused"
        other.mkdir()

        with self.assertRaisesRegex(
            FileSafetyError,
            "migration_path_outside_directory",
        ):
            read_bounded(
                self.path,
                other,
                len(self.data),
            )

    def test_directory_validation(self):
        self.assertEqual(
            validate_directory_chain(self.root),
            self.root,
        )

    def test_fingerprint_stable(self):
        self.assertEqual(
            fingerprint(self.path.stat()),
            fingerprint(self.path.stat()),
        )

    def test_file_symlink(self):
        link = self.root / "linked.sql"

        try:
            link.symlink_to(self.path)
        except OSError:
            self.skipTest("Symlinks unavailable")

        with self.assertRaisesRegex(
            FileSafetyError,
            "migration_symlink_rejected",
        ):
            read_bounded(
                link,
                self.root,
                len(self.data),
            )

    def test_directory_symlink(self):
        target = self.root / "actual"
        target.mkdir()

        link = self.root / "linked"

        try:
            link.symlink_to(
                target,
                target_is_directory=True,
            )
        except OSError:
            self.skipTest("Symlinks unavailable")

        with self.assertRaisesRegex(
            FileSafetyError,
            "migration_directory_redirected",
        ):
            validate_directory_chain(link)

    def test_no_extra_byte_read(self):
        real_read = os.read
        requested = []

        def observed_read(descriptor, amount):
            requested.append(amount)
            return real_read(descriptor, amount)

        with patch(
            "sql_toolkit.security_v2.file_safety.os.read",
            side_effect=observed_read,
        ):
            read_bounded(
                self.path,
                self.root,
                len(self.data),
            )

        self.assertEqual(
            sum(requested),
            len(self.data),
        )

    def test_unexpected_eof(self):
        with (
            patch(
                "sql_toolkit.security_v2.file_safety.os.read",
                return_value=b"",
            ),
            self.assertRaisesRegex(
                FileSafetyError,
                "migration_changed_during_read",
            ),
        ):
            read_bounded(
                self.path,
                self.root,
                len(self.data),
            )

    def test_descriptor_closed_on_failure(self):
        real_close = os.close

        with (
            patch(
                "sql_toolkit.security_v2.file_safety.os.read",
                return_value=b"",
            ),
            patch(
                "sql_toolkit.security_v2.file_safety.os.close",
                wraps=real_close,
            ) as close,
            self.assertRaises(FileSafetyError),
        ):
            read_bounded(
                self.path,
                self.root,
                len(self.data),
            )

        close.assert_called_once()

    def test_loader_exact_budget(self):
        report = load_migrations(
            self.root,
            SecurityLimits(
                max_bytes=len(self.data)
            ),
        )

        self.assertTrue(report.complete)

        self.assertEqual(
            report.bytes_read,
            len(self.data),
        )

    def test_loader_cumulative_budget(self):
        second = self.root / "002.sql"
        second.write_bytes(self.data)

        report = load_migrations(
            self.root,
            SecurityLimits(
                max_bytes=len(self.data)
            ),
        )

        self.assertFalse(report.complete)

        self.assertEqual(
            report.bytes_read,
            len(self.data),
        )

        self.assertEqual(report.files_loaded, 1)

    def test_loader_never_exceeds_budget(self):
        for size in (0, 1, len(self.data), 1000):
            with self.subTest(size=size):
                report = load_migrations(
                    self.root,
                    SecurityLimits(
                        max_bytes=size
                    ),
                )

                self.assertLessEqual(
                    report.bytes_read,
                    size,
                )

    def test_loader_strips_leading_bom(self):
        # pglast rejects a leading U+FEFF as a syntax error. The loader must
        # strip it so a BOM-prefixed migration does not become a parse
        # failure during security analysis.
        bom_path = self.root / "003.sql"
        bom_path.write_bytes(
            "﻿CREATE TABLE public.bom (id int);".encode()
        )

        report = load_migrations(self.root)

        self.assertTrue(report.complete)

        sources = {
            m.filename: m.source for m in report.migrations
        }

        self.assertFalse(
            sources["003.sql"].startswith("﻿")
        )
        self.assertTrue(
            sources["003.sql"].startswith("CREATE TABLE")
        )


if __name__ == "__main__":
    unittest.main()
