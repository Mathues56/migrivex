"""Tests for the PostgreSQL AST Engine V2.

Covers source-location intelligence, structural coverage, evidence
shape, cache invalidation and compatibility with the dependent engines.

Run with:
    python -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit import (
    context_optimizer,
    dependency_graph,
    incremental_cache,
    migration_preflight,
    postgres_ast,
    security_engine,
    source_location,
)

COMPLEX = """-- migration header comment
/* block comment
   spanning lines */

CREATE TABLE "Quoted Schema"."Order Items" (
    "Id" bigint PRIMARY KEY,
    order_id bigint NOT NULL REFERENCES public.orders(id),
    qty integer CHECK (qty > 0),
    code text UNIQUE
);

CREATE MATERIALIZED VIEW public.order_totals AS
    SELECT order_id, sum(qty) FROM public.orders GROUP BY order_id;

CREATE SEQUENCE public.order_seq;

CREATE TYPE public.status AS ENUM ('new', 'paid', 'cancelled');

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA analytics;

CREATE FUNCTION public.total() RETURNS bigint AS $$
    SELECT 1;  -- semicolon inside dollar-quoted body
$$ LANGUAGE sql;

CREATE PROCEDURE public.cleanup() LANGUAGE sql AS $$ SELECT 1 $$;

CREATE TRIGGER trg AFTER INSERT ON public.orders
    FOR EACH ROW EXECUTE FUNCTION public.total();

CREATE POLICY p ON public.orders USING (true);

DROP TABLE public.legacy;
"""


def objects_of(source):
    return postgres_ast.extract(source, "fixture.sql")["objects"]


class LocationTests(unittest.TestCase):
    """V2: statement lines/columns reflect the real statement start."""

    def test_create_table_at_file_start(self):

        obj = objects_of("CREATE TABLE public.t (id int);\n")[0]

        self.assertEqual((obj["line"], obj["column"]), (1, 1))
        self.assertEqual(obj["offset"], 0)
        self.assertEqual(obj["evidence"]["location_source"], "lexer_token")

    def test_location_after_line_comments_and_blank_lines(self):

        source = "-- one\n-- two\n\n\nCREATE TABLE public.t (id int);\n"

        obj = objects_of(source)[0]

        self.assertEqual(obj["line"], 5)
        self.assertEqual(obj["column"], 1)
        self.assertEqual(obj["offset"], source.index("CREATE"))

    def test_location_after_block_comment(self):

        source = "/* a\nb\nc */\n  CREATE TABLE public.t (id int);\n"

        obj = objects_of(source)[0]

        self.assertEqual((obj["line"], obj["column"]), (4, 3))

    def test_location_after_nested_block_comment(self):

        source = (
            "/* outer /* inner */ tail */\n"
            "CREATE TABLE public.t (id int);\n"
        )

        obj = objects_of(source)[0]

        self.assertEqual(obj["line"], 2)

    def test_location_with_unicode_before_statement(self):

        source = "-- café ☃ ünïcode\nCREATE TABLE public.t (id int);\n"

        obj = objects_of(source)[0]

        # Offsets are character-based, so the multibyte comment is skipped
        # exactly and the table lands on line 2.
        self.assertEqual(obj["line"], 2)
        self.assertEqual(obj["offset"], source.index("CREATE"))

    def test_location_with_bom_prefixed_content(self):

        # Engines decode with utf-8-sig, so the BOM never reaches the parser.
        source = "﻿CREATE TABLE public.t (id int);\n".encode()

        decoded = source.decode("utf-8-sig")

        obj = postgres_ast.extract(decoded, "fixture.sql")["objects"][0]

        self.assertEqual(obj["line"], 1)
        self.assertEqual(obj["column"], 1)

    def test_location_with_crlf(self):

        source = (
            "-- header\r\n\r\nCREATE TABLE public.a (id int);\r\n"
            "CREATE TABLE public.b (id int);\r\n"
        )

        objects = objects_of(source)

        self.assertEqual(objects[0]["line"], 3)
        self.assertEqual(objects[1]["line"], 4)
        self.assertEqual(objects[1]["column"], 1)

    def test_multiple_statements_on_one_line(self):

        source = "CREATE TABLE public.a (id int); CREATE TABLE public.b (id int);"

        objects = objects_of(source)

        self.assertEqual(objects[0]["column"], 1)
        self.assertGreater(objects[1]["column"], 1)
        self.assertEqual(objects[0]["line"], objects[1]["line"])

    def test_semicolon_inside_string_does_not_split(self):

        source = "SELECT ';' AS x;\nCREATE TABLE public.t (id int);\n"

        obj = next(
            item for item in objects_of(source)
            if item["kind"] == "table"
        )

        self.assertEqual(obj["line"], 2)

    def test_dollar_quoted_body_semicolons_do_not_split(self):

        source = (
            "CREATE FUNCTION public.f() RETURNS int AS $$ SELECT 1; $$ "
            "LANGUAGE sql;\n"
            "CREATE TABLE public.t (id int);\n"
        )

        objects = objects_of(source)

        self.assertEqual(objects[0]["kind"], "function")
        self.assertEqual(objects[0]["line"], 1)
        self.assertEqual(objects[1]["line"], 2)

    def test_locator_reports_explicit_fallback_source(self):

        from pglast import parse_sql

        raw = parse_sql("CREATE TABLE t (id int);")[0]

        locator = source_location.SourceLocator("")  # no tokens

        located = locator.for_statement(raw)

        self.assertEqual(located["location_source"], "stmt_location")
        self.assertEqual(located["offset"], 0)


class StructuralCoverageTests(unittest.TestCase):
    """V2: broadened, explicit structural extraction."""

    def setUp(self):

        self.objects = objects_of(COMPLEX)

    def find(self, kind):
        return [
            item for item in self.objects if item["kind"] == kind
        ]

    def test_quoted_and_qualified_table_name(self):

        table = self.find("table")[0]

        self.assertEqual(table["name"], "Quoted Schema.Order Items")
        self.assertEqual(
            table["columns"], ["Id", "order_id", "qty", "code"]
        )

    def test_constraints_are_structured(self):

        table = self.find("table")[0]
        by_type = {
            con["type"]: con for con in table["constraints"]
        }

        self.assertEqual(
            by_type["CONSTR_PRIMARY"]["columns"], ["Id"]
        )
        self.assertEqual(
            by_type["CONSTR_UNIQUE"]["columns"], ["code"]
        )
        self.assertTrue(
            by_type["CONSTR_CHECK"]["expression_present"]
        )
        self.assertEqual(
            by_type["CONSTR_FOREIGN"]["references"], "public.orders"
        )
        self.assertEqual(
            by_type["CONSTR_FOREIGN"]["references_columns"], ["id"]
        )

    def test_materialized_view_and_procedure(self):

        self.assertTrue(self.find("materialized_view"))
        self.assertTrue(self.find("procedure"))
        self.assertTrue(self.find("function"))

    def test_sequence_enum_extension_schema(self):

        self.assertEqual(self.find("sequence")[0]["name"], "public.order_seq")

        enum = self.find("enum")[0]
        self.assertEqual(enum["name"], "public.status")
        self.assertEqual(enum["labels"], ["new", "paid", "cancelled"])

        self.assertEqual(self.find("extension")[0]["name"], "pgcrypto")
        self.assertEqual(self.find("schema")[0]["name"], "analytics")

    def test_drop_statement_does_not_assert_existence(self):

        drop = self.find("drop")[0]

        self.assertEqual(drop["removes"], "OBJECT_TABLE")
        self.assertIsNone(drop["name"])

    def test_drop_flags_are_distinct_and_verified(self):

        cascade = objects_of("DROP TABLE public.t CASCADE;")[0]
        plain = objects_of("DROP TABLE public.t;")[0]
        safe = objects_of("DROP TABLE IF EXISTS public.t;")[0]

        self.assertTrue(cascade["cascade"])
        self.assertFalse(cascade["if_exists"])

        self.assertFalse(plain["cascade"])
        self.assertFalse(plain["if_exists"])

        self.assertTrue(safe["if_exists"])
        self.assertFalse(safe["cascade"])

    def test_index_columns_and_expression_detection(self):

        plain = objects_of("CREATE UNIQUE INDEX i ON t(a, b);")[0]

        self.assertEqual(plain["columns"], ["a", "b"])
        self.assertTrue(plain["unique"])
        self.assertFalse(plain["expression_index"])

        expression = objects_of("CREATE INDEX i ON t(lower(a));")[0]

        self.assertEqual(expression["columns"], [])
        self.assertTrue(expression["expression_index"])

    def test_inherited_and_partitioned_tables_are_flagged(self):

        regular = objects_of("CREATE TABLE public.t (id int);")[0]

        self.assertFalse(regular["inheritance_present"])
        self.assertFalse(regular["partition_present"])

        inherited = objects_of(
            "CREATE TABLE public.c () INHERITS (public.p);"
        )[0]

        self.assertTrue(inherited["inheritance_present"])

        partitioned = objects_of(
            "CREATE TABLE public.p (id int) PARTITION BY RANGE (id);"
        )[0]

        self.assertTrue(partitioned["partition_present"])

    def test_every_object_carries_evidence_fields(self):

        for obj in self.objects:

            self.assertIn("line", obj)
            self.assertIn("column", obj)
            self.assertIn("offset", obj)
            self.assertEqual(obj["file"], "fixture.sql")
            self.assertIn("origin", obj["evidence"])
            self.assertEqual(obj["evidence"]["origin"], "postgresql_ast")

    def test_unknown_construct_marked_limited(self):

        objects = objects_of("CREATE RULE r AS ON INSERT TO t DO NOTHING;")

        rule = next(
            item for item in objects if item["kind"] == "other"
        )

        self.assertEqual(rule["coverage"], "limited")
        self.assertEqual(rule["statement_type"], "RuleStmt")

    def test_coverage_declaration_present(self):

        result = postgres_ast.extract(COMPLEX, "fixture.sql")

        self.assertIn("table", result["supported_constructs"])
        self.assertIn("rule", result["limited_constructs"])
        self.assertTrue(
            set(result["coverage"]["full"]).issuperset(
                {"table", "sequence", "enum", "extension"}
            )
        )


class EvidenceIntegrityTests(unittest.TestCase):
    """V2: no invented precision, historical-only existence."""

    def test_reported_offset_is_preserved(self):

        obj = objects_of("-- c\nCREATE TABLE t (id int);")[0]

        self.assertEqual(obj["evidence"]["reported_offset"], 0)
        self.assertGreater(obj["offset"], 0)

    def test_analyze_marks_historical_existence(self):

        with tempfile.TemporaryDirectory() as directory:

            root = Path(directory)
            (root / "migrations").mkdir()
            (root / "migrations" / "0001.sql").write_text(
                "CREATE TABLE public.t (id int);\n",
                encoding="utf-8"
            )

            report = postgres_ast.analyze(root)

            self.assertEqual(
                report["existence"], "historical_declaration_only"
            )
            self.assertFalse(report["database_connected"])
            self.assertFalse(report["sql_executed"])
            self.assertFalse(report["semantic_validation"])


class CacheInvalidationTests(unittest.TestCase):
    """V2: schema bump invalidates incompatible records."""

    def test_schema_version_constant(self):

        self.assertGreaterEqual(incremental_cache.SCHEMA_VERSION, 2)

    def test_stale_record_is_a_miss(self):

        with tempfile.TemporaryDirectory() as directory:

            cache_dir = Path(directory)
            key = "k"
            path = cache_dir / "record.json"

            path.write_text(json.dumps({
                "key": key,
                "payload": {
                    "objects": [],
                    "relationships": [],
                    "statements": 0
                }
            }), encoding="utf-8")

            self.assertIsNone(
                incremental_cache.read_cache(path, key)
            )

    def test_current_record_is_a_hit(self):

        with tempfile.TemporaryDirectory() as directory:

            cache_dir = Path(directory)
            key = "k"
            path = cache_dir / "record.json"

            path.write_text(json.dumps({
                "key": key,
                "schema_version": incremental_cache.SCHEMA_VERSION,
                "payload": {
                    "schema_version": incremental_cache.SCHEMA_VERSION,
                    "objects": [],
                    "relationships": [],
                    "statements": 0
                }
            }), encoding="utf-8")

            self.assertIsNotNone(
                incremental_cache.read_cache(path, key)
            )


class CompactnessTests(unittest.TestCase):
    """V2: richer objects stay budget-friendly for MCP context."""

    def test_context_budget_still_respected(self):

        with tempfile.TemporaryDirectory() as directory:

            root = Path(directory)
            (root / "migrations").mkdir()
            (root / "migrations" / "0001.sql").write_text(
                COMPLEX, encoding="utf-8"
            )

            report = context_optimizer.optimize(
                root, "orders", 4000
            )

            encoded = json.dumps(
                report, ensure_ascii=True, separators=(",", ":")
            )

            self.assertLessEqual(len(encoded), 4000)
            self.assertEqual(report["output_characters"], len(encoded))


class DependentEngineCompatibilityTests(unittest.TestCase):
    """V2: dependent engines keep working with the new objects."""

    def test_dependency_graph_uses_resolved_lines(self):

        edges = dependency_graph.extract_relationships(
            COMPLEX, "fixture.sql"
        )

        fk = [
            edge for edge in edges if edge["relation"] == "foreign_key"
        ]

        self.assertTrue(fk)
        self.assertEqual(fk[0]["statement_start_line"], 5)
        self.assertIn("statement_start_column", fk[0])
        self.assertIn("statement_offset", fk[0])

    def test_security_engine_emits_new_location_fields(self):

        events = security_engine.extract_security(
            COMPLEX, "fixture.sql"
        )

        policy = next(
            event for event in events
            if event["kind"] == "policy_created"
        )

        self.assertIn("column", policy)
        self.assertIn("offset", policy)
        self.assertIn("location_source", policy)

    def test_preflight_findings_carry_location(self):

        report = migration_preflight.inspect_sql(
            "CREATE TABLE t (id int);\nDROP TABLE t;\n"
        )

        finding = report["findings"][0]

        self.assertEqual(finding["statement"], 2)
        self.assertEqual(finding["line"], 2)
        self.assertEqual(finding["column"], 1)


if __name__ == "__main__":
    unittest.main()
