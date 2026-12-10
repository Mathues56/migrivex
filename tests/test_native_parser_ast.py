"""Typed AST contract tests (Phase 02).

Asserts the behaviours the six engines rely on, without pglast where possible:
field naming, oneof collapse, repeated/None, enum members, absent defaults,
unknown nodes, depth/node limits. A few parity checks use pglast as the oracle
and skip if it is absent.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sql_toolkit.native_parser import ast_enums, ast_schema
from sql_toolkit.native_parser.limits import Limits
from sql_toolkit.native_parser.native_errors import (
    NativeDepthLimitError,
    NativeNodeLimitError,
)

HAVE_LIBRARY = os.path.isfile(os.environ.get("MIGRIVEX_PG_QUERY_LIBRARY") or "")


class SchemaTests(unittest.TestCase):
    def test_schema_loads(self):
        ast_schema.load()
        self.assertGreater(len(ast_schema.known_messages()), 200)
        self.assertGreater(len(ast_schema.known_enums()), 60)

    def test_all_engine_classes_present(self):
        ast_schema.load()
        engine_classes = [
            "A_Const", "AccessPriv", "AlterDefaultPrivilegesStmt",
            "AlterFunctionStmt", "AlterObjectSchemaStmt", "AlterOwnerStmt",
            "AlterPolicyStmt", "AlterRoleStmt", "AlterSeqStmt", "AlterTableStmt",
            "Boolean", "ColumnDef", "ColumnRef", "CommonTableExpr", "Constraint",
            "CreateEnumStmt", "CreateExtensionStmt", "CreateFunctionStmt",
            "CreatePolicyStmt", "CreateRoleStmt", "CreateSchemaStmt",
            "CreateSeqStmt", "CreateStmt", "CreateTableAsStmt", "CreateTrigStmt",
            "DeleteStmt", "DoStmt", "DropRoleStmt", "DropStmt", "FuncCall",
            "FunctionParameter", "GrantRoleStmt", "GrantStmt", "IndexStmt",
            "InsertStmt", "LockStmt", "ObjectWithArgs", "RangeVar",
            "RefreshMatViewStmt", "ReindexStmt", "RenameStmt", "RoleSpec",
            "SelectStmt", "String", "TransactionStmt", "TruncateStmt", "TypeCast",
            "TypeName", "UpdateStmt", "VacuumStmt", "VariableSetStmt", "ViewStmt",
            "WithClause", "Node",
        ]
        known = set(ast_schema.known_messages())
        missing = [c for c in engine_classes if c not in known]
        self.assertEqual(missing, [])

    def test_keyword_field_renamed(self):
        spec = ast_schema.field_spec("AlterTableCmd", "def")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.python_name, "def_")

    def test_char_fields_annotated(self):
        spec = ast_schema.field_spec("ColumnDef", "storage")
        self.assertTrue(spec.char)
        spec = ast_schema.field_spec("RangeVar", "relname")
        self.assertFalse(spec.char)


class EnumTests(unittest.TestCase):
    def test_enum_member_names(self):
        ast_schema.load()

        member = ast_enums.enum_lookup("OBJECT_TABLE")
        self.assertEqual(member.name, "OBJECT_TABLE")

    def test_undefined_sentinel_dropped(self):
        ast_schema.load()
        member = ast_enums.enum_lookup("ONCOMMIT_NOOP")
        self.assertEqual(int(member), 0)

    def test_unknown_value_marked(self):
        member = ast_enums.enum_lookup("TOTALLY_MADE_UP_VALUE")
        self.assertEqual(member.name, "UNKNOWN")


@unittest.skipUnless(HAVE_LIBRARY, "MIGRIVEX_PG_QUERY_LIBRARY not set")
class NodeBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sql_toolkit.native_parser import open_parser

        cls.parser = open_parser()

    def test_isinstance_and_attributes(self):
        from sql_toolkit.native_parser import ast_nodes

        tree = self.parser.parse_sql("CREATE TABLE public.a (id int primary key);")
        self.assertIsInstance(tree, tuple)
        self.assertEqual(len(tree), 1)
        stmt = tree[0].stmt
        self.assertIsInstance(stmt, ast_nodes.Node)
        self.assertEqual(type(stmt).__name__, "CreateStmt")
        self.assertEqual(stmt.relation.relname, "a")
        self.assertEqual(stmt.relation.schemaname, "public")

    def test_absent_scalar_defaults(self):
        stmt = self.parser.parse_sql("CREATE TABLE t (id int);")[0].stmt
        self.assertFalse(stmt.if_not_exists)  # bool default
        self.assertIsNone(stmt.accessMethod)  # absent string -> None
        self.assertIsNone(stmt.constraints)  # absent repeated -> None
        self.assertEqual(stmt.oncommit.name, "ONCOMMIT_NOOP")  # enum zero

    def test_absent_uint_raises(self):
        col = self.parser.parse_sql("CREATE TABLE t (id int);")[0].stmt.tableElts[0]
        with self.assertRaises(AttributeError):
            _ = col.collOid  # uint Oid not surfaced

    def test_char_default(self):
        col = self.parser.parse_sql("CREATE TABLE t (id int);")[0].stmt.tableElts[0]
        self.assertEqual(col.storage, "\x00")

    def test_oneof_collapses(self):
        q = self.parser.parse_sql("CREATE POLICY p ON t USING (true);")[0].stmt.qual
        self.assertEqual(type(q).__name__, "A_Const")
        self.assertEqual(type(q.val).__name__, "Boolean")
        self.assertTrue(q.val.boolval)
        with self.assertRaises(AttributeError):
            _ = q.boolval  # branch name hidden

    def test_keyword_attribute(self):
        cmd = self.parser.parse_sql("ALTER TABLE t ADD COLUMN c int;")[0].stmt.cmds[0]
        self.assertEqual(type(cmd.def_).__name__, "ColumnDef")
        with self.assertRaises(AttributeError):
            getattr(cmd, "def")

    def test_list_unwrapped(self):
        cmd = self.parser.parse_sql("ALTER TABLE t SET (fillfactor=90);")[0].stmt.cmds[0]
        self.assertIsInstance(cmd.def_, tuple)

    def test_unknown_field_raises(self):
        stmt = self.parser.parse_sql("CREATE TABLE t (id int);")[0].stmt
        with self.assertRaises(AttributeError):
            _ = stmt.this_field_does_not_exist

    def test_depth_limit(self):
        from sql_toolkit.native_parser import NativeParser
        from sql_toolkit.native_parser.native_loader import discover_library

        parser = NativeParser(discover_library(), limits=Limits(max_depth=2))
        sql = "SELECT " + "(" * 50 + "1" + ")" * 50 + ";"
        with self.assertRaises(NativeDepthLimitError):
            parser.parse_sql(sql)

    def test_node_limit(self):
        from sql_toolkit.native_parser import NativeParser
        from sql_toolkit.native_parser.native_loader import discover_library

        parser = NativeParser(discover_library(), limits=Limits(max_nodes=2))
        with self.assertRaises(NativeNodeLimitError):
            parser.parse_sql("SELECT 1, 2, 3 FROM t;")


if __name__ == "__main__":
    unittest.main()
