"""AST type coverage for the Native Parser production mechanism (V3.2.2).

The engines rely on 52 ``ast.*`` types in ``isinstance`` checks. This proves
the production ``native_parser.ast_schema`` mechanism (not the experimental
``ast_adapter``) supplies every one of them with the right name, ``Node``
inheritance, and — where real SQL produces the node — usable attributes.

Skipped when the native library is unavailable.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "tests")):
    if path not in sys.path:
        sys.path.insert(0, path)

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")

ENGINE_AST_TYPES = [
    "A_Const", "AccessPriv", "AlterFunctionStmt", "AlterObjectSchemaStmt",
    "AlterOwnerStmt", "AlterPolicyStmt", "AlterRoleStmt", "AlterSeqStmt",
    "AlterTableStmt", "Boolean", "ColumnDef", "ColumnRef", "CommonTableExpr",
    "Constraint", "CreateEnumStmt", "CreateExtensionStmt", "CreateFunctionStmt",
    "CreatePolicyStmt", "CreateRoleStmt", "CreateSchemaStmt", "CreateSeqStmt",
    "CreateStmt", "CreateTableAsStmt", "CreateTrigStmt", "DeleteStmt", "DoStmt",
    "DropRoleStmt", "DropStmt", "FuncCall", "GrantRoleStmt", "GrantStmt",
    "IndexStmt", "InsertStmt", "LockStmt", "Node", "ObjectWithArgs", "RangeVar",
    "RefreshMatViewStmt", "ReindexStmt", "RenameStmt", "RoleSpec", "SelectStmt",
    "String", "TransactionStmt", "TruncateStmt", "TypeCast", "TypeName",
    "UpdateStmt", "VacuumStmt", "VariableSetStmt", "ViewStmt", "WithClause",
]

#: SQL that yields each of the 12 types absent from the experimental adapter.
SQL_FOR_TYPE = {
    "A_Const": "SELECT 1;",
    "ColumnRef": "SELECT a FROM t;",
    "FuncCall": "SELECT f(a) FROM t;",
    "CommonTableExpr": "WITH c AS (SELECT 1) SELECT * FROM c;",
    "AlterFunctionStmt": "ALTER FUNCTION f() SET search_path = x;",
    "AlterObjectSchemaStmt": "ALTER TABLE t SET SCHEMA s;",
    "AlterOwnerStmt": "ALTER FUNCTION f() OWNER TO r;",
    "AlterRoleStmt": "ALTER ROLE r LOGIN;",
    "AlterSeqStmt": "ALTER SEQUENCE s RESTART;",
    "CreateRoleStmt": "CREATE ROLE r;",
    "DropRoleStmt": "DROP ROLE r;",
    "DoStmt": "DO $$ BEGIN END $$;",
}

PREVIOUSLY_MISSING = sorted(SQL_FOR_TYPE)


class _Collector:
    def __init__(self):
        self.seen = {}

    def walk(self, node):
        from sql_toolkit.native_parser import ast_nodes as an

        if isinstance(node, an.Node):
            self.seen[type(node).__name__] = self.seen.get(
                type(node).__name__, 0) + 1
            for _k, v in node.field_items():
                self.walk(v)
        elif isinstance(node, (tuple, list)):
            for item in node:
                self.walk(item)


class SchemaTypeCoverageTests(unittest.TestCase):
    """The production ast_schema mechanism must supply all 52 types."""

    def test_all_52_types_available_with_node_inheritance(self):
        from sql_toolkit.native_parser import ast_nodes, ast_schema

        for name in ENGINE_AST_TYPES:
            with self.subTest(type=name):
                cls = ast_schema.get_class(name)
                self.assertEqual(cls.__name__, name)
                self.assertTrue(issubclass(cls, ast_nodes.Node))

    def test_class_identity_is_stable(self):
        from sql_toolkit.native_parser import ast_schema

        for name in ENGINE_AST_TYPES:
            self.assertIs(ast_schema.get_class(name), ast_schema.get_class(name))


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set or file missing")
class NativeConstructionTests(unittest.TestCase):
    """Each previously-missing type is produced by real SQL and usable."""

    @classmethod
    def setUpClass(cls):
        from sql_toolkit.native_parser import open_parser

        cls.parser = open_parser()

    def test_twelve_previously_missing_types_are_constructed(self):
        collector = _Collector()
        for name, sql in SQL_FOR_TYPE.items():
            with self.subTest(type=name):
                for stmt in self.parser.parse_sql(sql):
                    collector.walk(stmt)
                self.assertIn(
                    name, collector.seen,
                    f"{name} was not produced by {sql!r}",
                )

    def test_constructed_nodes_have_engine_attributes(self):
        # Spot-check attributes the engines read on these node types.
        sel = self.parser.parse_sql("SELECT f(a), 1, b FROM t;")[0].stmt
        func, const, colref = [t.val for t in sel.targetList]
        self.assertEqual(type(func).__name__, "FuncCall")
        self.assertEqual(type(colref).__name__, "ColumnRef")
        self.assertEqual(type(const).__name__, "A_Const")
        # Attribute access the engines rely on:
        self.assertEqual(colref.fields[0].sval, "b")
        self.assertIsNotNone(const.val)
        self.assertTrue(hasattr(func, "funcname"))


if __name__ == "__main__":
    unittest.main()
