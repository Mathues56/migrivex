"""Capabilities and contract tests (Phase 02).

These lock the *stated* support level so a future change cannot silently claim
production readiness. They also assert the honest negative claims (memory safety
and concurrency are not proven).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sql_toolkit.native_parser import PRODUCTION_SAFE
from sql_toolkit.native_parser.capabilities import (
    EXPERIMENTAL,
    SUPPORTED,
    UNSUPPORTED,
    Capabilities,
)
from sql_toolkit.native_parser.parser_contract import (
    CONTRACT,
    unmet_requirements,
)


class CapabilityTests(unittest.TestCase):
    def test_default_is_not_production_safe(self):
        self.assertFalse(PRODUCTION_SAFE.production_safe)

    def test_unsupported_features(self):
        for feature in ("deparse", "comments", "plpgsql", "visitor"):
            self.assertEqual(PRODUCTION_SAFE.level(feature), UNSUPPORTED)

    def test_implemented_features_experimental(self):
        for feature in ("parse_sql", "scan", "split", "fingerprint"):
            self.assertEqual(PRODUCTION_SAFE.level(feature), EXPERIMENTAL)

    def test_supports_vs_is_supported(self):
        self.assertTrue(PRODUCTION_SAFE.supports("parse_sql"))
        self.assertFalse(PRODUCTION_SAFE.is_supported("parse_sql"))

    def test_all_supported_is_production_safe(self):
        caps = Capabilities(features={"x": SUPPORTED})
        self.assertTrue(caps.production_safe)


class ContractTests(unittest.TestCase):
    def test_unmet_requirements_include_safety(self):
        unmet = unmet_requirements()
        self.assertIn("memory_safe_proven", unmet)
        self.assertIn("concurrent_safe_proven", unmet)

    def test_contract_not_production_ready(self):
        self.assertFalse(CONTRACT.production_ready)

    def test_enum_integers_not_claimed(self):
        self.assertFalse(CONTRACT.enum_integer_values_match_pglast)

    def test_verified_claims(self):
        self.assertTrue(CONTRACT.json_byte_identical)
        self.assertTrue(CONTRACT.oneof_collapses)


if __name__ == "__main__":
    unittest.main()
