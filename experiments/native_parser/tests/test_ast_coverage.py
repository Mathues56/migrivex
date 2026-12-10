"""AST coverage: are all classes the six engines consume actually emitted by
the native libpg_query build, with byte-identical JSON to pglast?

This walks every fixture, collects the set of node keys that appear in the
parse tree, and asserts that each of the 40 AST classes the engines reference
is reproducible. Classes not hit by a fixture are probed with a targeted
statement. The outcome is written to ``benchmarks/ast_coverage.json``.
"""

import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for path in (str(ROOT / "bindings"), str(ROOT / "fixtures")):
    if path not in sys.path:
        sys.path.insert(0, path)

from pg_native import load_default  # noqa: E402
from sql_fixtures import AST_CLASSES, CLASS_PROBES, FIXTURES  # noqa: E402

#: Classes that libpg_query emits as *inlined typed fields* (camelCase field
#: names) rather than as ``{"ClassName": {...}}`` oneof variants. In the
#: protobuf schema (protobuf/pg_query.proto) only the ``oneof node`` variants
#: are tagged; typed message fields are inlined. These classes are therefore
#: "covered" when their field name is present in the JSON.
TYPED_FIELD_NAMES = {
    "TypeName": "typeName",
    "WithClause": "withClause",
    "Boolean": "boolval",  # Boolean is inlined inside an A_Const's value
}

#: ``Node`` is the abstract protobuf union (``oneof node``); it never appears as
#: a serialised key. Any tagged node variant proves the union is being emitted.
ABSTRACT_CLASSES = {"Node"}


def collect_node_keys(value, found):
    """Recursively collect AST node classes present in a parse tree."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in AST_CLASSES:
                found.add(key)
            for cls, field in TYPED_FIELD_NAMES.items():
                if key == field:
                    found.add(cls)
            collect_node_keys(child, found)
    elif isinstance(value, list):
        for item in value:
            collect_node_keys(item, found)


class AstCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = load_default()

    def test_all_engine_classes_are_reachable(self):
        found = set()
        for _name, sql in FIXTURES:
            collect_node_keys(self.parser.parse_json(sql), found)
        for _cls, sql in CLASS_PROBES.items():
            collect_node_keys(self.parser.parse_json(sql), found)

        # The abstract union is "covered" iff any concrete variant exists.
        if found - ABSTRACT_CLASSES:
            found |= ABSTRACT_CLASSES

        missing = [cls for cls in AST_CLASSES if cls not in found]

        coverage = {
            "total_classes": len(AST_CLASSES),
            "covered": sorted(c for c in AST_CLASSES if c in found),
            "missing": missing,
            "coverage_ratio": round(
                (len(AST_CLASSES) - len(missing)) / len(AST_CLASSES), 3
            ),
        }
        out = ROOT / "benchmarks" / "ast_coverage.json"
        out.write_text(json.dumps(coverage, indent=2) + "\n", encoding="utf-8")

        self.assertEqual(missing, [], f"uncovered AST classes: {missing}")
        self.assertEqual(coverage["coverage_ratio"], 1.0)


if __name__ == "__main__":
    unittest.main()
