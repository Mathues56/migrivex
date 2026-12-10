"""Differential tests: native parser vs pglast 7.24 over the Phase 02 corpus.

Requires the native library (``MIGRIVEX_PG_QUERY_LIBRARY``) and pglast (reference
oracle). When either is missing the tests skip rather than pass silently.

Run::

    MIGRIVEX_PG_QUERY_LIBRARY=/path/to/pg_query.dll \
    python -m unittest tests.test_native_parser_differential -v
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "tests")):
    if path not in sys.path:
        sys.path.insert(0, path)

from native_parser_corpus import CORPUS
from native_parser_differential import (
    ADAPTER_DEFECT,
    EXPECTED_DIFFERENCE,
    UNKNOWN,
    compare_nodes,
)

try:
    import pglast
    from pglast.parser import parse_sql_json as pglast_parse_json
    HAVE_PGLAST = True
except Exception:  # pragma: no cover
    HAVE_PGLAST = False

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")


def _native_parser():
    from sql_toolkit.native_parser import open_parser

    return open_parser()


@unittest.skipUnless(HAVE_PGLAST, "pglast not installed (reference oracle)")
@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class DifferentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = _native_parser()
        cls.valid_cases = []
        cls.invalid_cases = []
        for case_id, category, sql in CORPUS:
            try:
                pglast.parse_sql(sql)
            except Exception:
                cls.invalid_cases.append((case_id, category, sql))
            else:
                cls.valid_cases.append((case_id, category, sql))
        cls.summary = {
            "corpus": len(CORPUS),
            "valid": len(cls.valid_cases),
            "invalid": len(cls.invalid_cases),
            "json_matched": 0,
            "struct_matched": 0,
            "expected": 0,
            "unresolved": 0,
        }

    # -- layer 1: JSON byte equality -------------------------------------
    def test_json_is_byte_identical(self):
        failures = []
        for case_id, _category, sql in self.valid_cases:
            try:
                ours = self.parser.parse_sql_json(sql)
                ref = pglast_parse_json(sql)
            except Exception as error:
                failures.append(f"{case_id}: raised {type(error).__name__}: {error}")
                continue
            if ours != ref:
                failures.append(f"{case_id}: JSON differs")
            else:
                self.summary["json_matched"] += 1
        self.assertEqual(failures, [], f"{len(failures)} JSON mismatches: {failures[:5]}")

    # -- layer 2: typed structure ----------------------------------------
    def test_typed_structure_matches(self):
        unresolved = []
        expected = []
        for case_id, _category, sql in self.valid_cases:
            ours = self.parser.parse_sql(sql)
            reference = pglast.parse_sql(sql)
            divergences = []
            self.assertEqual(len(ours), len(reference), case_id)
            for ours_stmt, ref_stmt in zip(ours, reference, strict=False):
                compare_nodes(
                    ours_stmt.stmt, ref_stmt.stmt,
                    type(ref_stmt.stmt).__name__, "stmt", case_id, divergences,
                )
            hard = [d for d in divergences if d.category in (ADAPTER_DEFECT, UNKNOWN)]
            soft = [d for d in divergences if d.category == EXPECTED_DIFFERENCE]
            if hard:
                unresolved.extend(hard)
            else:
                self.summary["struct_matched"] += 1
            expected.extend(soft)

        self.summary["expected"] = len(expected)
        self.summary["unresolved"] = len(unresolved)
        # Write the classification for the report.
        report = ROOT / "docs" / "native-parser" / "DIFFERENTIAL_RESULTS.json"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(
            json.dumps(
                {
                    **self.summary,
                    "unresolved_sample": [
                        {"case": d.case, "category": d.category, "detail": d.detail}
                        for d in unresolved[:50]
                    ],
                    "expected_sample": [
                        {"case": d.case, "category": d.category, "detail": d.detail}
                        for d in expected[:50]
                    ],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        self.assertEqual(
            [f"{d.case}: {d.detail}" for d in unresolved[:10]], [],
            f"{len(unresolved)} unresolved structural divergences",
        )

    # -- layer 3: error parity -------------------------------------------
    def test_invalid_sql_both_reject(self):
        from pglast.parser import ParseError

        from sql_toolkit.native_parser import NativeParseError

        for case_id, _category, sql in self.invalid_cases:
            with self.subTest(case=case_id):
                with self.assertRaises(ParseError):
                    pglast.parse_sql(sql)
                with self.assertRaises(NativeParseError):
                    self.parser.parse_sql(sql)

    def test_cursorpos_matches(self):
        import re

        from pglast.parser import ParseError

        from sql_toolkit.native_parser import NativeParseError

        for case_id, _category, sql in self.invalid_cases:
            with self.subTest(case=case_id):
                try:
                    pglast.parse_sql(sql)
                except ParseError as reference:
                    match = re.search(r"at index (\d+)", str(reference))
                try:
                    self.parser.parse_sql(sql)
                except NativeParseError as native:
                    if match is not None:
                        self.assertEqual(native.cursorpos, int(match.group(1)) + 1)


if __name__ == "__main__":
    unittest.main()
