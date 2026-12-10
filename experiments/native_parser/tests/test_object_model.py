"""Object-model parity: the JSON-based adapter vs pglast's real AST.

This is the test that matters for migration cost. The engines do
``isinstance(node, ast.String)`` and read ``node.sval``; they do not read raw
JSON. So the question is not only "does native emit the same JSON" but "can the
same object protocol be satisfied without pglast". This walks a statement tree
in parallel — pglast's AST, and our adapter over the native JSON — and asserts
the node classes and key attributes agree at each step.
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

from ast_adapter import AST, parse_json_to_ast  # noqa: E402
from pg_native import load_default  # noqa: E402

try:
    import pglast
    from pglast import ast as pg_ast
    HAVE_PGLAST = True
except Exception:  # pragma: no cover
    HAVE_PGLAST = False


@unittest.skipUnless(HAVE_PGLAST, "pglast not installed")
class ObjectModelParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = load_default()

    def _adapter_stmt(self, sql):
        raw = self.parser.parse_json(sql)
        return parse_json_to_ast(json.dumps(raw))[0]

    def _pglast_stmt(self, sql):
        return pglast.parse_sql(sql)[0]

    def test_create_stmt_protocol(self):
        sql = "CREATE TABLE public.a (id int primary key, name text);"
        ref = self._pglast_stmt(sql)
        got = self._adapter_stmt(sql)

        # pglast: ref.stmt is ast.CreateStmt
        self.assertIsInstance(ref.stmt, pg_ast.CreateStmt)
        self.assertIsInstance(got.stmt, AST.CreateStmt)

        # relation: RangeVar with relname/schemaname
        self.assertEqual(ref.stmt.relation.relname, got.stmt.relation.relname)
        self.assertEqual(
            ref.stmt.relation.schemaname, got.stmt.relation.schemaname
        )

        # First column
        ref_col = ref.stmt.tableElts[0]
        got_col = got.stmt.tableElts[0]
        self.assertEqual(ref_col.colname, got_col.colname)
        self.assertIsInstance(ref_col, pg_ast.ColumnDef)
        self.assertIsInstance(got_col, AST.ColumnDef)

        # type names are String nodes with .sval
        for index in range(len(ref_col.typeName.names)):
            ref_name = ref_col.typeName.names[index]
            got_name = got_col.typeName.names[index]
            self.assertIsInstance(ref_name, pg_ast.String)
            self.assertIsInstance(got_name, AST.String)
            self.assertEqual(ref_name.sval, got_name.sval)

    def test_policy_protocol(self):
        sql = "CREATE POLICY p ON t USING (true);"
        ref = self._pglast_stmt(sql)
        got = self._adapter_stmt(sql)
        self.assertIsInstance(ref.stmt, pg_ast.CreatePolicyStmt)
        self.assertIsInstance(got.stmt, AST.CreatePolicyStmt)
        self.assertEqual(ref.stmt.policy_name, got.stmt.policy_name)
        self.assertEqual(ref.stmt.permissive, got.stmt.permissive)

    def test_grant_protocol(self):
        sql = "GRANT SELECT, INSERT ON app.orders TO reader;"
        ref = self._pglast_stmt(sql)
        got = self._adapter_stmt(sql)
        self.assertIsInstance(ref.stmt, pg_ast.GrantStmt)
        self.assertIsInstance(got.stmt, AST.GrantStmt)
        self.assertEqual(ref.stmt.is_grant, got.stmt.is_grant)

    def test_drop_protocol(self):
        sql = "DROP TABLE IF EXISTS app.orders;"
        ref = self._pglast_stmt(sql)
        got = self._adapter_stmt(sql)
        self.assertIsInstance(ref.stmt, pg_ast.DropStmt)
        self.assertIsInstance(got.stmt, AST.DropStmt)
        # Engines read ``.name`` (see enum_name in postgres_ast.py), not the
        # numeric value. pglast's IntEnum uses auto() starting at 1 while the
        # proto enum starts at 0, so the integer differs by one. The member
        # *name* is what the six engines compare against ("OBJECT_TABLE").
        self.assertEqual(ref.stmt.removeType.name, got.stmt.removeType.name)
        self.assertEqual(got.stmt.removeType.name, "OBJECT_TABLE")

    def test_unknown_nodes_still_typed(self):
        """Nodes outside the hard-coded list must still get a class from proto."""
        sql = "SELECT a, b FROM t WHERE x = 1;"
        got = self._adapter_stmt(sql)
        # SelectStmt is in our list; its ResTarget/RangeVar children must exist.
        self.assertIsInstance(got.stmt, AST.SelectStmt)
        target = got.stmt.targetList[0]
        self.assertIsInstance(target, AST.ResTarget)
        self.assertIsInstance(got.stmt.fromClause[0], AST.RangeVar)


if __name__ == "__main__":
    unittest.main()
