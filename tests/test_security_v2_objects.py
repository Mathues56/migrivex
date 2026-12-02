"""Object security registry and AST integration tests."""

import unittest

from sql_toolkit.security_v2.limits import (
    ResourceBudget,
    SecurityLimits,
)
from sql_toolkit.security_v2.model import Evidence
from sql_toolkit.security_v2.object_adapter import (
    ObjectSecurityAstAdapter,
)
from sql_toolkit.security_v2.object_rules import (
    ObjectSecurityValidator,
)
from sql_toolkit.security_v2.object_security import (
    ObjectKey,
    ObjectSecurityRegistry,
    SearchPathMode,
)
from sql_toolkit.security_v2.state import (
    SecurityStateRegistry,
    StateStatus,
)

FUNCTION = (
    "CREATE FUNCTION public.example() "
    "RETURNS integer LANGUAGE sql AS 'SELECT 1';"
)

DEFINER = (
    "CREATE FUNCTION public.example() "
    "RETURNS integer LANGUAGE sql "
    "SECURITY DEFINER AS 'SELECT 1';"
)

VIEW = (
    "CREATE VIEW public.example_view "
    "AS SELECT 1 AS id;"
)

MATERIALIZED = (
    "CREATE MATERIALIZED VIEW public.example_mv "
    "AS SELECT 1 AS id;"
)

FUNCTION_KEY = ObjectKey(
    "function", "public", "example", ()
)

VIEW_KEY = ObjectKey(
    "view", "public", "example_view"
)

MV_KEY = ObjectKey(
    "materialized_view", "public", "example_mv"
)


class ObjectRegistryTests(unittest.TestCase):

    def setUp(self):
        self.registry = ObjectSecurityRegistry()

        self.evidence = Evidence(
            "fixture.sql", 1, 1, 0, "CreateFunctionStmt"
        )

    def create(self, key=FUNCTION_KEY, **attributes):
        return self.registry.create(
            key, self.evidence, **attributes
        )

    def test_create(self):
        self.assertEqual(
            self.create(),
            StateStatus.APPLIED,
        )

        self.assertEqual(self.registry.active_count, 1)

    def test_duplicate_conflict(self):
        self.create()

        self.assertEqual(
            self.create(),
            StateStatus.CONFLICT,
        )

    def test_unknown_object(self):
        self.assertIsNone(
            self.registry.lookup(FUNCTION_KEY)
        )

    def test_drop(self):
        self.create()

        self.assertEqual(
            self.registry.drop(
                FUNCTION_KEY, self.evidence
            ),
            StateStatus.APPLIED,
        )

        self.assertEqual(self.registry.active_count, 0)

    def test_generation_isolation(self):
        self.create()

        first = self.registry.lookup(
            FUNCTION_KEY
        ).identity

        self.registry.drop(
            FUNCTION_KEY, self.evidence
        )

        self.create()

        second = self.registry.lookup(
            FUNCTION_KEY
        ).identity

        self.assertNotEqual(first, second)
        self.assertEqual(second.generation, 2)

    def test_historical_transitions(self):
        self.create()

        self.registry.alter(
            FUNCTION_KEY,
            self.evidence,
            security_definer=True,
        )

        self.assertEqual(self.registry.history_count, 2)

        history = self.registry.history()

        self.assertIsNone(
            history[0].after.security_definer
        )

        self.assertTrue(
            history[1].after.security_definer
        )

    def test_invalid_security_flag(self):
        with self.assertRaises(ValueError):
            self.create(security_definer="true")

    def test_invalid_function_identity(self):
        with self.assertRaises(ValueError):
            ObjectKey("function", "public", "example")

    def test_role_owner_declaration(self):
        self.create()

        self.registry.alter(
            FUNCTION_KEY,
            self.evidence,
            owner="example_owner",
        )

        self.assertEqual(
            self.registry.lookup(FUNCTION_KEY).owner,
            "example_owner",
        )

    def test_object_budget(self):
        self.registry = ObjectSecurityRegistry(
            ResourceBudget(
                SecurityLimits(max_objects=0)
            )
        )

        self.assertEqual(
            self.create(),
            StateStatus.LIMIT_REACHED,
        )

        self.assertEqual(self.registry.active_count, 0)

    def test_evidence_budget_is_atomic(self):
        budget = ResourceBudget(
            SecurityLimits(max_evidence=0)
        )

        self.registry = ObjectSecurityRegistry(budget)

        self.assertEqual(
            self.create(),
            StateStatus.LIMIT_REACHED,
        )

        self.assertEqual(budget.used["objects"], 0)
        self.assertEqual(self.registry.history_count, 0)

    def test_alter_budget_preserves_state(self):
        self.registry = ObjectSecurityRegistry(
            ResourceBudget(
                SecurityLimits(max_declarations=1)
            )
        )

        self.create(security_definer=False)

        result = self.registry.alter(
            FUNCTION_KEY,
            self.evidence,
            security_definer=True,
        )

        self.assertEqual(
            result,
            StateStatus.LIMIT_REACHED,
        )

        self.assertFalse(
            self.registry.lookup(
                FUNCTION_KEY
            ).security_definer
        )


class ObjectAdapterTests(unittest.TestCase):

    def setUp(self):
        self.adapter = ObjectSecurityAstAdapter()

    def ingest(self, source):
        return self.adapter.ingest(
            source, "objects.sql"
        )

    def function(self):
        return self.adapter.objects.lookup(FUNCTION_KEY)

    def test_default_function_invoker(self):
        report = self.ingest(FUNCTION)

        self.assertTrue(report.coverage_complete)
        self.assertFalse(self.function().security_definer)

    def test_security_definer(self):
        report = self.ingest(DEFINER)

        self.assertTrue(report.coverage_complete)
        self.assertTrue(self.function().security_definer)

    def test_absent_search_path(self):
        self.ingest(DEFINER)

        self.assertEqual(
            self.function().search_path_mode,
            SearchPathMode.ABSENT,
        )

    def test_explicit_search_path(self):
        report = self.ingest(
            "CREATE FUNCTION public.example() "
            "RETURNS integer LANGUAGE sql SECURITY DEFINER "
            "SET search_path TO pg_catalog, pg_temp "
            "AS 'SELECT 1';"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.function().search_path,
            ("pg_catalog", "pg_temp"),
        )

    def test_explicit_empty_search_path(self):
        report = self.ingest(
            "CREATE FUNCTION public.example() "
            "RETURNS integer LANGUAGE sql "
            "SET search_path TO '' "
            "AS 'SELECT 1';"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.function().search_path_mode,
            SearchPathMode.EXPLICIT,
        )

    def test_overloaded_functions(self):
        report = self.ingest(
            "CREATE FUNCTION public.example(integer) "
            "RETURNS integer LANGUAGE sql AS 'SELECT 1';"
            "CREATE FUNCTION public.example(bigint) "
            "RETURNS integer LANGUAGE sql AS 'SELECT 1';"
        )

        self.assertTrue(report.coverage_complete)

        objects = tuple(
            self.adapter.objects.iter_active()
        )

        self.assertEqual(len(objects), 2)

        self.assertNotEqual(
            objects[0].identity.signature,
            objects[1].identity.signature,
        )

    def test_alter_function_security(self):
        report = self.ingest(
            DEFINER
            + "ALTER FUNCTION public.example() "
            "SECURITY INVOKER;"
        )

        self.assertTrue(report.coverage_complete)
        self.assertFalse(self.function().security_definer)

    def test_alter_function_search_path(self):
        report = self.ingest(
            DEFINER
            + "ALTER FUNCTION public.example() "
            "SET search_path TO pg_catalog, pg_temp;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.function().search_path_mode,
            SearchPathMode.EXPLICIT,
        )

    def test_reset_function_search_path(self):
        report = self.ingest(
            DEFINER
            + "ALTER FUNCTION public.example() "
            "SET search_path TO pg_catalog;"
            "ALTER FUNCTION public.example() "
            "RESET search_path;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.function().search_path_mode,
            SearchPathMode.ABSENT,
        )

    def test_function_owner_declaration(self):
        report = self.ingest(
            FUNCTION
            + "ALTER FUNCTION public.example() "
            "OWNER TO example_owner;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.function().owner,
            "example_owner",
        )

    def test_function_drop(self):
        report = self.ingest(
            FUNCTION
            + "DROP FUNCTION public.example();"
        )

        self.assertTrue(report.coverage_complete)
        self.assertIsNone(self.function())

    def test_function_recreation(self):
        report = self.ingest(
            FUNCTION
            + "DROP FUNCTION public.example();"
            + FUNCTION
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.function().identity.generation,
            2,
        )

    def test_replace_is_not_assumed(self):
        report = self.ingest(
            FUNCTION
            + FUNCTION.replace(
                "CREATE FUNCTION",
                "CREATE OR REPLACE FUNCTION",
                1,
            )
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(
            self.adapter.objects.active_count,
            1,
        )

    def test_unqualified_function_is_unknown(self):
        report = self.ingest(
            FUNCTION.replace("public.example", "example")
        )

        self.assertFalse(report.coverage_complete)

        self.assertEqual(
            self.adapter.objects.active_count, 0
        )

    def test_unsupported_signature(self):
        report = self.ingest(
            "CREATE FUNCTION public.example(custom_type) "
            "RETURNS integer LANGUAGE sql AS 'SELECT 1';"
        )

        self.assertFalse(report.coverage_complete)
        self.assertEqual(
            self.adapter.objects.active_count, 0
        )

    def test_view_default_security(self):
        report = self.ingest(VIEW)

        self.assertTrue(report.coverage_complete)

        view = self.adapter.objects.lookup(VIEW_KEY)

        self.assertFalse(view.security_invoker)
        self.assertFalse(view.security_barrier)

    def test_security_invoker_view(self):
        report = self.ingest(
            "CREATE VIEW public.example_view "
            "WITH (security_invoker=true) "
            "AS SELECT 1 AS id;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertTrue(
            self.adapter.objects.lookup(
                VIEW_KEY
            ).security_invoker
        )

    def test_security_barrier_view(self):
        report = self.ingest(
            "CREATE VIEW public.example_view "
            "WITH (security_barrier=true) "
            "AS SELECT 1 AS id;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertTrue(
            self.adapter.objects.lookup(
                VIEW_KEY
            ).security_barrier
        )

    def test_view_owner(self):
        report = self.ingest(
            VIEW
            + "ALTER VIEW public.example_view "
            "OWNER TO example_owner;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.adapter.objects.lookup(VIEW_KEY).owner,
            "example_owner",
        )

    def test_view_drop(self):
        report = self.ingest(
            VIEW
            + "DROP VIEW public.example_view;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertIsNone(
            self.adapter.objects.lookup(VIEW_KEY)
        )

    def test_materialized_view(self):
        report = self.ingest(MATERIALIZED)

        self.assertTrue(report.coverage_complete)

        self.assertIsNotNone(
            self.adapter.objects.lookup(MV_KEY)
        )

    def test_materialized_view_drop(self):
        report = self.ingest(
            MATERIALIZED
            + "DROP MATERIALIZED VIEW public.example_mv;"
        )

        self.assertTrue(report.coverage_complete)

        self.assertIsNone(
            self.adapter.objects.lookup(MV_KEY)
        )

    def test_view_table_namespace_conflict(self):
        report = self.ingest(
            VIEW
            + "CREATE TABLE public.example_view "
            "(id bigint);"
        )

        self.assertFalse(report.coverage_complete)

        self.assertEqual(
            self.adapter.registry.active_count, 0
        )

    def test_table_view_namespace_conflict(self):
        report = self.ingest(
            "CREATE TABLE public.example_view "
            "(id bigint);"
            + VIEW
        )

        self.assertFalse(report.coverage_complete)

        self.assertEqual(
            self.adapter.objects.active_count, 0
        )

    def test_transaction_blocks_mutation(self):
        report = self.ingest(
            "BEGIN;" + FUNCTION + "ROLLBACK;"
        )

        self.assertFalse(report.coverage_complete)

        self.assertEqual(
            self.adapter.objects.active_count, 0
        )

    def test_shared_object_budget(self):
        budget = ResourceBudget(
            SecurityLimits(max_objects=1)
        )

        self.adapter = ObjectSecurityAstAdapter(
            SecurityStateRegistry(budget)
        )

        report = self.ingest(
            "CREATE TABLE public.example (id bigint);"
            + FUNCTION
        )

        self.assertFalse(report.coverage_complete)

        self.assertEqual(
            self.adapter.objects.active_count, 0
        )

        self.assertEqual(budget.used["objects"], 1)

    def test_previous_policy_features(self):
        report = self.ingest(
            "CREATE TABLE public.example (id bigint);"
            "ALTER TABLE public.example "
            "ENABLE ROW LEVEL SECURITY;"
            "CREATE POLICY example_read "
            "ON public.example USING (false);"
            + FUNCTION
        )

        self.assertTrue(report.coverage_complete)

        self.assertEqual(
            self.adapter.policies.active_count, 1
        )

        self.assertEqual(
            self.adapter.objects.active_count, 1
        )

    def test_function_body_not_retained(self):
        self.ingest(
            "CREATE FUNCTION public.example() "
            "RETURNS text LANGUAGE sql "
            "AS $$SELECT 'synthetic-private-value'$$;"
        )

        self.assertNotIn(
            "synthetic-private-value",
            repr(self.adapter.objects.history()),
        )

    def test_source_evidence(self):
        self.ingest("-- Comment\n" + FUNCTION)

        self.assertEqual(
            self.function().evidence.line, 2
        )

        self.assertEqual(
            self.function().evidence.file,
            "objects.sql",
        )

    def test_accounting_limitations(self):
        self.ingest(FUNCTION)

        report = self.adapter.accounting()

        for key in (
            "object_dependencies_verified",
            "object_ownership_verified",
            "function_body_analyzed",
            "live_database_verified",
            "sql_executed",
            "database_modified",
        ):
            self.assertFalse(report[key])


class ObjectRuleTests(unittest.TestCase):

    def setUp(self):
        self.adapter = ObjectSecurityAstAdapter()

        self.validator = ObjectSecurityValidator(
            self.adapter
        )

    def ingest(self, source):
        return self.adapter.ingest(
            source, "rules.sql"
        )

    @staticmethod
    def rules(report):
        return {
            finding.rule_id
            for finding in report.findings
        }

    def test_definer_diagnostics(self):
        self.ingest(DEFINER)

        self.assertEqual(
            self.rules(self.validator.validate()),
            {"SEC-FUNC-001", "SEC-FUNC-002"},
        )

    def test_invoker_without_definer_warning(self):
        self.ingest(FUNCTION)

        self.assertEqual(
            self.validator.validate().findings, ()
        )

    def test_explicit_path_review(self):
        self.ingest(
            "CREATE FUNCTION public.example() "
            "RETURNS integer LANGUAGE sql SECURITY DEFINER "
            "SET search_path TO pg_catalog, pg_temp "
            "AS 'SELECT 1';"
        )

        self.assertEqual(
            self.rules(self.validator.validate()),
            {"SEC-FUNC-001", "SEC-FUNC-003"},
        )

    def test_view_diagnostic(self):
        self.ingest(VIEW)

        self.assertIn(
            "SEC-VIEW-001",
            self.rules(self.validator.validate()),
        )

    def test_security_invoker_view(self):
        self.ingest(
            "CREATE VIEW public.example_view "
            "WITH (security_invoker=true) "
            "AS SELECT 1 AS id;"
        )

        self.assertNotIn(
            "SEC-VIEW-001",
            self.rules(self.validator.validate()),
        )

    def test_materialized_view_diagnostic(self):
        self.ingest(MATERIALIZED)

        self.assertIn(
            "SEC-VIEW-002",
            self.rules(self.validator.validate()),
        )

    def test_dropped_object_excluded(self):
        self.ingest(
            DEFINER
            + "DROP FUNCTION public.example();"
        )

        self.assertEqual(
            self.validator.validate().findings, ()
        )

    def test_incomplete_stream(self):
        self.ingest(
            DEFINER
            + "ALTER TABLE public.unknown "
            "RENAME TO other;"
        )

        report = self.validator.validate()

        self.assertFalse(report.complete)
        self.assertEqual(report.findings, ())

    def test_examination_limit(self):
        self.ingest(DEFINER)

        report = self.validator.validate(
            max_examined=0
        )

        self.assertFalse(report.complete)
        self.assertEqual(report.examined, 0)

    def test_finding_limit(self):
        self.ingest(DEFINER)

        report = self.validator.validate(
            max_findings=1
        )

        self.assertFalse(report.complete)
        self.assertEqual(len(report.findings), 1)

    def test_findings_preserve_evidence(self):
        self.ingest(DEFINER)

        finding = self.validator.validate().findings[0]

        self.assertEqual(
            finding.evidence[0].file, "rules.sql"
        )

    def test_no_effective_security_claim(self):
        self.ingest(FUNCTION)

        report = self.validator.validate()

        self.assertFalse(
            report.effective_permissions_verified
        )

        self.assertFalse(report.live_database_verified)
        self.assertFalse(report.sql_executed)
        self.assertFalse(report.database_modified)

    def test_findings_include_limitations(self):
        self.ingest(DEFINER)

        finding = self.validator.validate().findings[0]

        self.assertIn(
            "schema_trust_not_verified",
            finding.limitations,
        )


if __name__ == "__main__":
    unittest.main()
