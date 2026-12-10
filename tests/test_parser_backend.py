"""ParserBackend boundary tests (V3.2 phases A–C).

Proves the backend preserves pglast identity, parsing, scanning and error
semantics exactly, and that selection is immutable and explicit.
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (str(ROOT / "src"), str(ROOT / "tests")):
    if path not in sys.path:
        sys.path.insert(0, path)

import pglast
from pglast import ast as pglast_ast
from pglast import parser as pglast_parser

from sql_toolkit.parser_backend import (
    BackendNotAvailable,
    ParseError,
    ast,
    get_backend,
)

#: The 52 AST type names the engines use in ``isinstance`` checks.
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


class BackendIdentityTests(unittest.TestCase):
    def test_default_backend_is_pglast(self):
        self.assertEqual(get_backend().name, "pglast")

    def test_pg_version(self):
        self.assertEqual(get_backend().pg_version, (17, 7))

    def test_all_engine_types_identical_to_pglast(self):
        for name in ENGINE_AST_TYPES:
            self.assertIs(
                getattr(ast, name), getattr(pglast_ast, name), f"{name}"
            )

    def test_exported_ast_is_backend_ast(self):
        self.assertIs(ast, pglast_ast)
        self.assertIs(get_backend().ast, pglast_ast)

    def test_parse_error_identity(self):
        self.assertIs(ParseError, pglast_parser.ParseError)
        self.assertIs(get_backend().parse_error, pglast_parser.ParseError)


class ParsingTests(unittest.TestCase):
    def test_parse_matches_pglast(self):
        sql = "CREATE TABLE a (id int); SELECT * FROM a;"
        backend = get_backend().parse(sql)
        reference = pglast_parser.parse_sql(sql)
        self.assertIsInstance(backend, tuple)
        self.assertEqual(len(backend), len(reference))
        for b, r in zip(backend, reference):
            self.assertIs(type(b), type(r))
            self.assertEqual(b.stmt_location, r.stmt_location)

    def test_parse_returns_original_objects(self):
        (raw,) = get_backend().parse("SELECT 1;")
        self.assertIsInstance(raw, pglast_ast.RawStmt)
        self.assertIsInstance(raw.stmt, pglast_ast.SelectStmt)


class ScanTests(unittest.TestCase):
    def _tokens(self, sql):
        return list(get_backend().scan(sql))

    def test_scan_matches_pglast(self):
        sql = "SELECT 1;"
        mine = self._tokens(sql)
        ref = list(pglast_parser.scan(sql))
        self.assertEqual([(t.name, t.start) for t in mine],
                         [(t.name, t.start) for t in ref])

    def test_scan_unicode_tabs_crlf(self):
        sql = "-- comment\r\n\tSELECT 'café';\r\nSELECT 2;"
        mine = self._tokens(sql)
        ref = list(pglast_parser.scan(sql))
        self.assertEqual([(t.name, t.start) for t in mine],
                         [(t.name, t.start) for t in ref])

    def test_scan_multiple_statements(self):
        sql = "SELECT 1; SELECT 2; SELECT 3;"
        mine = self._tokens(sql)
        self.assertEqual(sum(1 for t in mine if t.name == "SELECT"), 3)


class SelectionTests(unittest.TestCase):
    def _run(self, value):
        env = dict(os.environ)
        if value is None:
            env.pop("MIGRIVEX_PARSER_BACKEND", None)
        else:
            env["MIGRIVEX_PARSER_BACKEND"] = value
        env["PYTHONPATH"] = str(ROOT / "src")
        code = (
            "from sql_toolkit.parser_backend import get_backend; "
            "b=get_backend(); "
            "assert b is get_backend(); "
            "print(b.name)"
        )
        return subprocess.run(
            [sys.executable, "-c", code], env=env,
            capture_output=True, text=True,
        )

    def test_unset_defaults_to_pglast(self):
        proc = self._run(None)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "pglast")

    def test_explicit_pglast(self):
        proc = self._run("pglast")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "pglast")

    def test_libpg_query_is_not_available(self):
        proc = self._run("libpg_query")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("not available", proc.stderr)

    def test_unknown_backend_is_explicit_error(self):
        proc = self._run("bogus")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("not available", proc.stderr)

    def test_selection_is_stable_within_process(self):
        self.assertIs(get_backend(), get_backend())


if __name__ == "__main__":
    unittest.main()
