"""Tests for the Security Impact Intelligence Core (Engine 04, Core 07).

Every fixture is real SQL parsed through the same engines used in
production (Motor 03 and Engine 04 Cores 02/03/05/06). Nothing here
connects to a database, executes SQL or mocks the implementation under
test.
"""

import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.preflight_v2 import (
    CompatibilityEngine,
    ImpactEngine,
    IntegrityEngine,
    LockEngine,
    MigrationStateOrchestrator,
    OperationEngine,
    SecurityImpactComparison,
    SecurityImpactDirection,
    SecurityImpactEngine,
    SecurityImpactLimits,
    SecurityImpactV2Error,
)
from sql_toolkit.preflight_v2.security_impact_catalog import (
    CATALOG,
    comparison_rule_id,
    family_for_motor03_rule,
    registered_rules,
)
from sql_toolkit.security_v2.model import EnvironmentProfile
from sql_toolkit.security_v2.supabase_context import SupabaseContext

HISTORY = "0001_init.sql"
CANDIDATE = "0002_candidate.sql"


def analyze(history, candidate, *, limits=None, **kwargs):
    migrations = [(HISTORY, history)] if isinstance(history, str) else history
    return SecurityImpactEngine(limits).analyze(
        migrations, (CANDIDATE, candidate), **kwargs
    )


def rules(report):
    return [finding.rule_id for finding in report.findings]


def findings(report, rule_id):
    return [
        finding for finding in report.findings
        if finding.rule_id == rule_id
    ]


def comparisons(report, category):
    return [
        item for item in report.comparisons
        if item.comparison == SecurityImpactComparison(category)
    ]


RLS_HISTORY = """
CREATE TABLE public.docs (id int, tenant_id uuid, body text);
ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;
CREATE POLICY docs_read ON public.docs FOR SELECT USING (true);
"""


class RlsDirectionTests(unittest.TestCase):

    def test_enable_rls_is_potential_strengthening(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;",
        )
        found = findings(report, "SECIMPACT-RLS-101")
        self.assertEqual(len(found), 1)
        self.assertEqual(
            found[0].direction,
            SecurityImpactDirection.POTENTIAL_STRENGTHENING,
        )
        self.assertIsNone(found[0].comparison)

    def test_disable_rls_is_potential_weakening_with_motor03_rule(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        found = findings(report, "SECIMPACT-RLS-102")
        self.assertEqual(len(found), 1)
        self.assertEqual(
            found[0].direction,
            SecurityImpactDirection.POTENTIAL_WEAKENING,
        )
        self.assertEqual(found[0].motor03_rule, "SEC-CHANGE-001")
        self.assertEqual(found[0].motor03_severity, "high")
        self.assertEqual(found[0].knowledge.value, "known")

    def test_rls_enable_is_not_tenant_isolation(self):
        report = analyze(
            "CREATE TABLE public.docs (id int, tenant_id uuid);",
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;",
        )
        for finding in report.findings:
            self.assertNotIn(
                "tenant_isolation_verified", finding.conditions
            )
            self.assertIn(
                "tenant_isolation_not_verified", finding.limitations
            )

    def test_force_and_no_force_rls(self):
        forced = analyze(
            "CREATE TABLE public.docs (id int);",
            "ALTER TABLE public.docs FORCE ROW LEVEL SECURITY;",
        )
        self.assertEqual(rules(forced).count("SECIMPACT-RLS-103"), 1)
        self.assertEqual(
            findings(forced, "SECIMPACT-RLS-103")[0].direction,
            SecurityImpactDirection.POTENTIAL_STRENGTHENING,
        )

        removed = analyze(
            """
CREATE TABLE public.docs (id int);
ALTER TABLE public.docs FORCE ROW LEVEL SECURITY;
""",
            "ALTER TABLE public.docs NO FORCE ROW LEVEL SECURITY;",
        )
        self.assertEqual(rules(removed).count("SECIMPACT-RLS-104"), 1)
        self.assertEqual(
            findings(removed, "SECIMPACT-RLS-104")[0].motor03_rule,
            "SEC-CHANGE-003",
        )


class PolicyTests(unittest.TestCase):

    def test_policy_lifecycle_create_alter_drop(self):
        created = analyze(
            "CREATE TABLE public.docs (id int, tenant_id uuid);",
            (
                "CREATE POLICY docs_read ON public.docs "
                "FOR SELECT USING (tenant_id = '1');"
            ),
        )
        self.assertEqual(rules(created).count("SECIMPACT-POLICY-101"), 1)

        altered = analyze(
            "CREATE TABLE public.docs (id int, tenant_id uuid);\n"
            "CREATE POLICY docs_read ON public.docs "
            "FOR SELECT USING (tenant_id = '1');",
            (
                "ALTER POLICY docs_read ON public.docs "
                "USING (tenant_id = '2');"
            ),
        )
        self.assertEqual(rules(altered).count("SECIMPACT-POLICY-102"), 1)

        dropped = analyze(
            "CREATE TABLE public.docs (id int, tenant_id uuid);\n"
            "CREATE POLICY docs_read ON public.docs "
            "FOR SELECT USING (tenant_id = '1');",
            "DROP POLICY docs_read ON public.docs;",
        )
        self.assertEqual(rules(dropped).count("SECIMPACT-POLICY-104"), 1)

    def test_restrictive_policy_removal_is_weakening(self):
        history = (
            "CREATE TABLE public.docs (id int, tenant_id uuid);\n"
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;\n"
            "CREATE POLICY strict ON public.docs AS RESTRICTIVE "
            "FOR UPDATE USING (tenant_id = '1');\n"
            "CREATE POLICY loose ON public.docs FOR SELECT USING (true);\n"
        )
        report = analyze(history, "DROP POLICY strict ON public.docs;")
        found = findings(report, "SECIMPACT-POLICY-103")
        self.assertEqual(len(found), 1)
        self.assertEqual(
            found[0].direction,
            SecurityImpactDirection.POTENTIAL_WEAKENING,
        )
        self.assertEqual(found[0].motor03_rule, "SEC-CHANGE-004")

    def test_permissive_policy_removal_requires_review(self):
        report = analyze(
            RLS_HISTORY, "DROP POLICY docs_read ON public.docs;"
        )
        found = findings(report, "SECIMPACT-POLICY-104")
        self.assertEqual(len(found), 1)
        self.assertEqual(
            found[0].direction,
            SecurityImpactDirection.REVIEW_REQUIRED,
        )
        self.assertEqual(found[0].motor03_rule, "SEC-CHANGE-005")

    def test_using_and_with_check_change_recorded(self):
        history = (
            "CREATE TABLE public.docs (id int, tenant_id uuid);\n"
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;\n"
            "CREATE POLICY docs_write ON public.docs FOR INSERT "
            "WITH CHECK (tenant_id = '1');\n"
        )
        report = analyze(
            history,
            "ALTER POLICY docs_write ON public.docs "
            "WITH CHECK (tenant_id = '2');",
        )
        self.assertEqual(rules(report).count("SECIMPACT-POLICY-102"), 1)
        self.assertTrue(report.findings)

    def test_policy_declaration_presence_is_not_effective_protection(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            "CREATE POLICY p ON public.docs FOR SELECT USING (true);",
        )
        for finding in report.findings:
            self.assertIn(
                "policy_effectiveness_not_verified",
                finding.limitations,
            )


class AuthorizationTests(unittest.TestCase):

    def test_grant_to_public_is_weakening(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);\n"
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;",
            "GRANT SELECT ON public.docs TO PUBLIC;",
        )
        found = findings(report, "SECIMPACT-AUTH-101")
        self.assertEqual(len(found), 1)
        self.assertEqual(
            found[0].direction,
            SecurityImpactDirection.POTENTIAL_WEAKENING,
        )
        self.assertEqual(found[0].motor03_rule, "SEC-CHANGE-015")

    def test_revoke_recorded_without_eliminating_all_paths(self):
        history = (
            "CREATE TABLE public.docs (id int);\n"
            "CREATE ROLE app;\n"
            "GRANT SELECT ON public.docs TO app;\n"
        )
        report = analyze(
            history, "REVOKE SELECT ON public.docs FROM app;"
        )
        found = findings(report, "SECIMPACT-AUTH-103")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].motor03_rule, "SEC-CHANGE-014")
        self.assertIn(
            "effective_permissions_not_verified",
            found[0].limitations,
        )

    def test_role_membership_change_recorded(self):
        report = analyze(
            "CREATE ROLE app;\nCREATE ROLE member;",
            "GRANT app TO member;",
        )
        found = findings(report, "SECIMPACT-AUTH-104")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].motor03_rule, "SEC-CHANGE-013")

    def test_unknown_role_is_inconclusive_not_assumed(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            "GRANT SELECT ON public.docs TO not_created;",
        )
        found = findings(report, "SECIMPACT-AUTH-102")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].knowledge.value, "inconclusive")
        self.assertIn("motor03_change_absent", found[0].conditions)

    def test_bypassrls_role_is_not_assumed_effective(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            "CREATE ROLE app BYPASSRLS;",
        )
        for finding in report.findings:
            self.assertIn(
                "effective_permissions_not_verified",
                finding.limitations,
            )

    def test_bypassrls_elevation_is_weakening(self):
        report = analyze(
            "CREATE ROLE app;",
            "ALTER ROLE app BYPASSRLS;",
        )
        found = findings(report, "SECIMPACT-AUTH-105")
        self.assertEqual(len(found), 1)
        self.assertEqual(
            found[0].direction,
            SecurityImpactDirection.POTENTIAL_WEAKENING,
        )
        self.assertEqual(found[0].motor03_rule, "SEC-CHANGE-010")

    def test_superuser_elevation_is_weakening(self):
        report = analyze(
            "CREATE ROLE app;",
            "ALTER ROLE app SUPERUSER;",
        )
        found = findings(report, "SECIMPACT-AUTH-105")
        self.assertEqual(len(found), 1)
        self.assertEqual(
            found[0].direction,
            SecurityImpactDirection.POTENTIAL_WEAKENING,
        )
        self.assertEqual(found[0].motor03_rule, "SEC-CHANGE-011")

    def test_privilege_grant_is_not_effective_permission(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);\nCREATE ROLE app;",
            "GRANT SELECT ON public.docs TO app;",
        )
        found = findings(report, "SECIMPACT-AUTH-102")
        self.assertEqual(len(found), 1)
        self.assertIn(
            "effective_permissions_not_verified", found[0].limitations
        )


class NoFindingsTests(unittest.TestCase):

    def test_absence_of_findings_is_not_proof_of_security(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            "INSERT INTO public.docs VALUES (1);",
        )
        self.assertEqual(report.findings, ())
        for finding in report.comparisons:
            self.assertIn(
                "tenant_isolation_not_verified", finding.limitations
            )
        self.assertFalse(
            report.to_payload()["tenant_isolation_verified"]
        )

    def test_empty_candidate_still_reports_coverage(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            "",
        )
        self.assertIsNotNone(report.coverage)
        self.assertIsNotNone(report.historical)
        self.assertIsNotNone(report.proposed)


class FunctionAndViewTests(unittest.TestCase):

    def test_security_definer_without_search_path(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            (
                "CREATE FUNCTION public.f() RETURNS int LANGUAGE sql "
                "AS 'select 1' SECURITY DEFINER;"
            ),
        )
        self.assertEqual(rules(report).count("SECIMPACT-FUNCTION-101"), 1)
        self.assertEqual(rules(report).count("SECIMPACT-FUNCTION-102"), 1)

    def test_security_definer_with_explicit_search_path_still_reviewed(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            (
                "CREATE FUNCTION public.f() RETURNS int LANGUAGE sql "
                "AS 'select 1' SECURITY DEFINER SET search_path = public;"
            ),
        )
        self.assertEqual(rules(report).count("SECIMPACT-FUNCTION-101"), 1)
        self.assertEqual(rules(report).count("SECIMPACT-FUNCTION-104"), 1)
        self.assertEqual(rules(report).count("SECIMPACT-FUNCTION-102"), 0)

    def test_function_body_is_never_claimed(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            (
                "CREATE FUNCTION public.f() RETURNS int LANGUAGE sql "
                "AS 'select 1' SECURITY DEFINER;"
            ),
        )
        payload = report.to_payload()
        self.assertNotIn("select 1", str(payload))

    def test_view_and_materialized_view(self):
        view = analyze(
            "CREATE TABLE public.docs (id int);",
            "CREATE VIEW public.v AS SELECT id FROM public.docs;",
        )
        self.assertEqual(rules(view).count("SECIMPACT-VIEW-101"), 1)

        matview = analyze(
            "CREATE TABLE public.docs (id int);",
            "CREATE MATERIALIZED VIEW public.m AS "
            "SELECT id FROM public.docs;",
        )
        self.assertEqual(rules(matview).count("SECIMPACT-VIEW-101"), 1)

    def test_dropped_security_function_independent_of_parse_support(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);\n"
            "CREATE FUNCTION public.f() RETURNS int LANGUAGE sql "
            "AS 'select 1' SECURITY DEFINER;",
            "DROP FUNCTION public.f();",
        )
        self.assertEqual(rules(report).count("SECIMPACT-FUNCTION-103"), 1)


class SupabaseContextTests(unittest.TestCase):

    def test_no_supabase_context_makes_no_claim(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        self.assertEqual(rules(report).count("SECIMPACT-SUPABASE-101"), 0)

    def test_known_exposed_schema(self):
        context = SupabaseContext(
            profile=EnvironmentProfile.SUPABASE_MANAGED,
            api_enabled=True,
            exposed_schemas=("public",),
        )
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
            supabase_context=context,
        )
        found = findings(report, "SECIMPACT-SUPABASE-101")
        self.assertEqual(len(found), 1)
        self.assertIn("schema_exposed", found[0].conditions)

    def test_unknown_exposure_is_inconclusive(self):
        context = SupabaseContext(
            profile=EnvironmentProfile.SUPABASE_MANAGED,
            api_enabled=None,
        )
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
            supabase_context=context,
        )
        found = findings(report, "SECIMPACT-SUPABASE-101")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].knowledge.value, "inconclusive")
        self.assertIn("exposure_unknown", found[0].conditions)


class StructuralCorrelationTests(unittest.TestCase):

    def test_dropped_table_with_security_declarations(self):
        report = analyze(RLS_HISTORY, "DROP TABLE public.docs;")
        found = findings(report, "SECIMPACT-STRUCTURAL-001")
        self.assertEqual(len(found), 1)
        self.assertIn("SEC-RLS-004", found[0].dependencies)

    def test_column_drop_is_table_level_without_column_evidence(self):
        report = analyze(
            RLS_HISTORY, "ALTER TABLE public.docs DROP COLUMN body;"
        )
        found = findings(report, "SECIMPACT-STRUCTURAL-002")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].knowledge.value, "inconclusive")
        self.assertIn(
            "column_level_evidence_insufficient", found[0].conditions
        )

    def test_type_change_on_policy_relation(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs ALTER COLUMN body TYPE varchar(40);",
        )
        self.assertEqual(rules(report).count("SECIMPACT-STRUCTURAL-003"), 1)

    def test_rename_on_policy_relation(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs RENAME COLUMN body TO content;",
        )
        self.assertEqual(rules(report).count("SECIMPACT-STRUCTURAL-004"), 1)

    def test_dropped_recreated_table_does_not_infer_policy_breakage(self):
        report = analyze(
            RLS_HISTORY,
            "DROP TABLE public.docs;\n"
            "CREATE TABLE public.docs (id int);",
        )
        self.assertEqual(rules(report).count("SECIMPACT-STRUCTURAL-001"), 1)
        for finding in report.findings:
            self.assertNotIn(
                "policy_broken", " ".join(finding.conditions)
            )

    def test_dropped_and_recreated_view_is_a_new_declaration(self):
        history = (
            "CREATE TABLE public.docs (id int);\n"
            "CREATE VIEW public.v AS SELECT id FROM public.docs;"
        )
        candidate = (
            "DROP VIEW public.v;\n"
            "CREATE VIEW public.w AS SELECT id FROM public.docs;"
        )
        report = analyze(history, candidate)
        self.assertTrue(find_rule(report, "SECIMPACT-VIEW-102"))
        self.assertTrue(find_rule(report, "SECIMPACT-VIEW-101"))

    def test_multiple_generations_are_not_conflated(self):
        # A view dropped and re-created carries generation 2; a comparison
        # must keep it distinct from the generation-1 declaration instead of
        # merging the two into one object.
        history = (
            "CREATE TABLE public.docs (id int);\n"
            "CREATE VIEW public.v AS SELECT id FROM public.docs;\n"
            "DROP VIEW public.v;\n"
            "CREATE VIEW public.v AS SELECT id FROM public.docs;"
        )
        report = analyze(
            history,
            "CREATE VIEW public.w AS SELECT id FROM public.docs;",
        )
        generations = {
            item.generation
            for comparison in report.comparisons
            for item in comparison.evidence
        }
        self.assertIn(2, generations)

    def test_mixed_generations_never_merge_into_one_finding(self):
        history = (
            "CREATE TABLE public.docs (id int);\n"
            "CREATE VIEW public.v AS SELECT id FROM public.docs;\n"
            "DROP VIEW public.v;\n"
            "CREATE VIEW public.v AS SELECT id FROM public.docs;"
        )
        report = analyze(
            history,
            "CREATE VIEW public.w AS SELECT id FROM public.docs;",
        )
        subjects = {
            item.subject
            for item in report.comparisons
            if item.subject.startswith("view:public.v")
        }
        self.assertEqual(subjects, {"view:public.v"})


class IntegrityCorrelationTests(unittest.TestCase):

    def test_foreign_key_removal_is_not_authorization_boundary(self):
        history = (
            "CREATE TABLE public.tenants (id uuid PRIMARY KEY);\n"
            "CREATE TABLE public.docs (\n"
            "  id int PRIMARY KEY, tenant_id uuid NOT NULL,\n"
            "  CONSTRAINT docs_fk FOREIGN KEY (tenant_id)\n"
            "    REFERENCES public.tenants (id)\n"
            ");\n"
        )
        candidate = "ALTER TABLE public.docs DROP CONSTRAINT docs_fk;"

        operations = OperationEngine().analyze(
            [(HISTORY, history), (CANDIDATE, candidate)]
        )
        integrity = IntegrityEngine().analyze(
            [(HISTORY, history), (CANDIDATE, candidate)],
            operations.operations,
        )

        report = analyze(history, candidate, integrity=integrity)

        found = findings(report, "SECIMPACT-INTEGRITY-001")
        self.assertEqual(len(found), 1)
        self.assertIn(
            "foreign_key_not_an_authorization_boundary",
            found[0].limitations,
        )

    def test_unique_removal_is_not_tenant_isolation(self):
        history = (
            "CREATE TABLE public.docs (\n"
            "  id int PRIMARY KEY, tenant_id uuid,\n"
            "  CONSTRAINT docs_uq UNIQUE (tenant_id)\n"
            ");\n"
        )
        candidate = "ALTER TABLE public.docs DROP CONSTRAINT docs_uq;"

        operations = OperationEngine().analyze(
            [(HISTORY, history), (CANDIDATE, candidate)]
        )
        integrity = IntegrityEngine().analyze(
            [(HISTORY, history), (CANDIDATE, candidate)],
            operations.operations,
        )

        report = analyze(history, candidate, integrity=integrity)

        found = findings(report, "SECIMPACT-INTEGRITY-002")
        self.assertEqual(len(found), 1)
        self.assertIn(
            "uniqueness_not_tenant_isolation", found[0].limitations
        )

    def test_drop_not_null_recorded(self):
        report = analyze(
            "CREATE TABLE public.docs (id int, body text);",
            "ALTER TABLE public.docs ALTER COLUMN body DROP NOT NULL;",
        )
        self.assertEqual(rules(report).count("SECIMPACT-INTEGRITY-003"), 1)


class TransactionCorrelationTests(unittest.TestCase):

    def test_inside_transaction_block(self):
        report = analyze(
            RLS_HISTORY,
            "BEGIN;\n"
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;\n"
            "COMMIT;",
        )
        found = findings(report, "SECIMPACT-TRANSACTION-001")
        self.assertEqual(len(found), 1)
        self.assertIn(
            "exposure_window_not_asserted", found[0].limitations
        )

    def test_unknown_transaction_is_explicit(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        found = findings(report, "SECIMPACT-TRANSACTION-003")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].knowledge.value, "unknown")

    def test_lock_correlation_from_core_06(self):
        candidate = "DROP TABLE public.docs;"

        operations = OperationEngine().analyze(
            [(HISTORY, RLS_HISTORY), (CANDIDATE, candidate)]
        )
        lock = LockEngine().analyze(operations.operations)

        report = analyze(RLS_HISTORY, candidate, lock=lock)

        found = findings(report, "SECIMPACT-TRANSACTION-002")
        self.assertEqual(len(found), 1)
        self.assertIn("lock_not_observed", found[0].limitations)

    def test_lock_without_core_06_report_makes_no_claim(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        self.assertEqual(rules(report).count("SECIMPACT-TRANSACTION-002"), 0)


class ComparisonTests(unittest.TestCase):

    def test_new_potential_risk(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        new = comparisons(report, "NEW_POTENTIAL_RISK")
        self.assertTrue(new)
        self.assertTrue(
            any(item.motor03_rule == "SEC-RLS-001" for item in new)
        )

    def test_existing_potential_risk(self):
        report = analyze(
            RLS_HISTORY,
            "CREATE POLICY docs_write ON public.docs "
            "FOR UPDATE USING (true);",
        )
        existing = comparisons(report, "EXISTING_POTENTIAL_RISK")
        self.assertTrue(existing)
        self.assertTrue(
            all(
                item.knowledge.value == "known"
                for item in existing
            )
        )

    def test_changed_finding(self):
        history = (
            "CREATE TABLE public.docs (id int, tenant_id uuid);\n"
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;\n"
            "CREATE POLICY docs_read ON public.docs "
            "FOR SELECT USING (tenant_id = '1');\n"
        )
        report = analyze(
            history,
            "ALTER POLICY docs_read ON public.docs "
            "USING (tenant_id = '2');",
        )
        changed = comparisons(report, "CHANGED_FINDING")
        self.assertTrue(changed)

    def test_no_longer_observed_is_not_proof_of_fix(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;\n"
            "DROP POLICY docs_read ON public.docs;",
        )
        gone = comparisons(report, "NO_LONGER_OBSERVED")
        self.assertTrue(gone)
        for item in gone:
            self.assertIn("not proof", item.message)
            self.assertIn("not proof", item.message)

    def test_incomplete_snapshot_forces_inconclusive_comparison(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);\n"
            "BEGIN;",
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        self.assertFalse(report.coverage.complete)
        self.assertTrue(
            comparisons(report, "INCONCLUSIVE_COMPARISON")
            or not report.comparisons
        )

    def test_comparison_preserves_motor03_origin(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        for item in report.comparisons:
            self.assertIsNotNone(item.motor03_rule)
            self.assertRegex(
                item.motor03_rule, r"^SEC-[A-Z]+-\d{3}$"
            )


class CoverageAndLimitTests(unittest.TestCase):

    def test_snapshot_instances_are_never_shared(self):
        history = "CREATE TABLE public.docs (id int);"
        first = analyze(
            history,
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;",
        )
        second = analyze(
            history,
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;",
        )
        self.assertEqual(
            [item.rule_id for item in first.findings],
            [item.rule_id for item in second.findings],
        )
        self.assertEqual(first.historical, second.historical)

    def test_history_is_never_mutated_by_candidate(self):
        history = (
            "CREATE TABLE public.docs (id int);\n"
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;\n"
            "CREATE POLICY docs_read ON public.docs FOR SELECT USING (true);"
        )
        report = analyze(
            history, "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;"
        )
        self.assertEqual(report.historical.files_analyzed, 1)
        self.assertEqual(report.historical.files_received, 1)
        self.assertEqual(report.proposed.files_analyzed, 2)
        self.assertEqual(report.proposed.files_received, 2)
        # The historical snapshot never sees the disabling statement, so the
        # proposed snapshot must have applied strictly more statements.
        self.assertLess(
            report.historical.statements_applied,
            report.proposed.statements_applied,
        )

    def test_snapshot_isolation_matches_history_only_review(self):
        from sql_toolkit.preflight_v2.limits import build_impact_budget
        from sql_toolkit.preflight_v2.security_impact_adapter import (
            SecurityImpactAdapter,
        )

        adapter = SecurityImpactAdapter(
            SecurityImpactLimits(),
            budget=build_impact_budget(SecurityImpactLimits()),
            reasons=set(),
        )
        standalone = adapter.snapshot(
            "historical", [(HISTORY, RLS_HISTORY)]
        )

        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;\n"
            "GRANT SELECT ON public.docs TO PUBLIC;",
        )

        self.assertEqual(report.historical, standalone.summary)

    def test_sequential_candidate_changes_are_each_correlated(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;\n"
            "DROP POLICY docs_read ON public.docs;\n"
            "GRANT SELECT ON public.docs TO PUBLIC;",
        )
        indices = {
            finding.statement_index for finding in report.findings
        }
        self.assertGreaterEqual(len(indices), 3)
        for rule_id in (
            "SECIMPACT-RLS-102",
            "SECIMPACT-POLICY-104",
            "SECIMPACT-AUTH-101",
        ):
            self.assertTrue(find_rule(report, rule_id), rule_id)

    def test_incomplete_history_is_reported(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);\nBEGIN;",
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;",
        )
        self.assertFalse(report.coverage.complete)
        self.assertFalse(report.historical.complete)
        self.assertTrue(
            any(
                reason.startswith("historical:")
                for reason in report.coverage.reasons
            )
        )

    def test_incomplete_candidate_is_reported(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            "BEGIN;\nALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;",
        )
        self.assertFalse(report.coverage.complete)
        self.assertFalse(report.proposed.complete)
        self.assertIn("proposed_snapshot_incomplete", report.coverage.reasons)

    def test_unsupported_candidate_marks_coverage(self):
        report = analyze(
            "CREATE TABLE public.docs (id int);",
            "CREATE DEFAULT PRIVILEGES IN SCHEMA public "
            "GRANT SELECT ON TABLES TO app;",
        )
        self.assertFalse(report.coverage.complete)

    def test_shared_budget_truncates_without_claiming_coverage(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
            limits=SecurityImpactLimits(max_work=0),
        )
        self.assertFalse(report.coverage.complete)
        self.assertTrue(report.truncated)
        self.assertIn("work_limit", report.coverage.reasons)
        self.assertEqual(report.findings, ())
        self.assertEqual(
            report.resources["used"]["work"], 0
        )
        self.assertEqual(
            report.resources["limits"]["work"], 0
        )

    def test_findings_budget_truncation_preserves_results(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
            limits=SecurityImpactLimits(max_findings=0),
        )
        self.assertFalse(report.coverage.complete)
        self.assertEqual(report.findings, ())
        self.assertIsNotNone(report.historical)
        self.assertIsNotNone(report.proposed)

    def test_snapshot_budget(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
            limits=SecurityImpactLimits(max_snapshots=1),
        )
        self.assertFalse(report.coverage.complete)
        self.assertIn("snapshots_limit", report.coverage.reasons)
        self.assertIsNone(report.proposed)
        self.assertIsNone(report.historical)
        self.assertEqual(report.coverage.snapshots_attempted, 0)


def find_rule(report, rule_id):
    return bool(findings(report, rule_id))


class DeterminismAndEvidenceTests(unittest.TestCase):

    def test_determinism(self):
        history = RLS_HISTORY
        candidate = (
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;\n"
            "DROP POLICY docs_read ON public.docs;\n"
            "GRANT SELECT ON public.docs TO PUBLIC;"
        )
        first = analyze(history, candidate)
        second = analyze(history, candidate)
        self.assertEqual(
            [item.as_report() for item in first.findings],
            [item.as_report() for item in second.findings],
        )
        self.assertEqual(
            [item.as_report() for item in first.comparisons],
            [item.as_report() for item in second.comparisons],
        )

    def test_evidence_carries_origin_and_motor03_rule(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        found = findings(report, "SECIMPACT-RLS-102")[0]
        origins = {item.origin for item in found.evidence}
        self.assertIn("candidate", origins)
        self.assertIn("historical", origins)
        self.assertTrue(
            any(
                item.motor03_rule == "SEC-CHANGE-001"
                for item in found.evidence
            )
        )

    def test_evidence_has_no_sql_text(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        payload = str(report.to_payload())
        self.assertNotIn("ROW LEVEL SECURITY", payload)
        self.assertNotIn("CREATE TABLE", payload)

    def test_verification_flags_are_false(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        payload = report.to_payload()
        self.assertFalse(payload["sql_executed"])
        self.assertFalse(payload["database_modified"])
        self.assertFalse(payload["live_database_verified"])
        self.assertFalse(payload["effective_permissions_verified"])
        self.assertFalse(payload["tenant_isolation_verified"])
        self.assertEqual(payload["tool"], "sql-toolkit-security-impact")
        self.assertEqual(payload["scope"], "historical_migrations")

    def test_no_consolidated_severity(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        for finding in report.findings:
            self.assertFalse(hasattr(finding, "severity"))
            self.assertIsNone(
                getattr(finding, "severity", None)
            )


class RealIntegrationTests(unittest.TestCase):

    def test_real_motor03_integration(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        self.assertEqual(report.historical.status, "analyzed")
        self.assertEqual(report.proposed.status, "analyzed")
        self.assertTrue(report.historical.findings_observed > 0)
        self.assertTrue(
            any(
                item.motor03_rule == "SEC-RLS-001"
                for item in report.comparisons
            )
        )

    def test_real_integration_with_prior_cores(self):
        from sql_toolkit import dependency_graph_v2 as dg

        history = (
            "CREATE TABLE public.tenants (id uuid PRIMARY KEY);\n"
            "CREATE TABLE public.docs (\n"
            "  id int PRIMARY KEY, tenant_id uuid NOT NULL,\n"
            "  CONSTRAINT docs_fk FOREIGN KEY (tenant_id)\n"
            "    REFERENCES public.tenants (id)\n"
            ");\n"
            "ALTER TABLE public.docs ENABLE ROW LEVEL SECURITY;\n"
            "CREATE POLICY docs_read ON public.docs "
            "FOR SELECT USING (true);\n"
        )
        candidate = (
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;\n"
            "ALTER TABLE public.docs DROP CONSTRAINT docs_fk;\n"
            "DROP TABLE public.tenants;\n"
        )
        migrations = [(HISTORY, history), (CANDIDATE, candidate)]

        state = MigrationStateOrchestrator().reconstruct(
            [(HISTORY, history)]
        )
        operations = OperationEngine().analyze(migrations)

        collector = dg.extract_structured(history, HISTORY)
        graph = dg.DependencyGraph(
            collector.freeze(), declared=collector.registry.known()
        )

        report = SecurityImpactEngine().analyze(
            [(HISTORY, history)],
            (CANDIDATE, candidate),
            impact=ImpactEngine().analyze(graph, operations.operations),
            integrity=IntegrityEngine().analyze(
                migrations, operations.operations
            ),
            lock=LockEngine().analyze(operations.operations),
        )

        self.assertIsNotNone(state.historical_state)
        self.assertTrue(find_rule(report, "SECIMPACT-RLS-102"))
        self.assertTrue(find_rule(report, "SECIMPACT-INTEGRITY-001"))
        self.assertTrue(find_rule(report, "SECIMPACT-STRUCTURAL-001"))
        self.assertTrue(find_rule(report, "SECIMPACT-STRUCTURAL-006"))

    def test_compatibility_core_is_usable_alongside(self):
        operations = OperationEngine().analyze(
            [(HISTORY, RLS_HISTORY)]
        )
        compatibility = CompatibilityEngine().analyze(
            operations.operations
        )
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs ALTER COLUMN body TYPE varchar(40);",
        )
        self.assertIsNotNone(compatibility)
        self.assertTrue(find_rule(report, "SECIMPACT-STRUCTURAL-003"))


class CatalogTests(unittest.TestCase):

    def test_every_registered_rule_is_namespaced(self):
        for rule in registered_rules():
            self.assertTrue(rule.rule_id.startswith("SECIMPACT-"))

    def test_catalog_has_all_required_families(self):
        families = {
            rule.rule_id.split("-")[1]
            for rule in registered_rules()
        }
        self.assertEqual(
            families,
            {
                "RLS", "POLICY", "AUTH", "FUNCTION", "VIEW",
                "SUPABASE", "STRUCTURAL", "INTEGRITY", "TRANSACTION",
                "COVERAGE",
            },
        )

    def test_no_motor03_rule_duplicated(self):
        for rule in registered_rules():
            self.assertNotIn(rule.rule_id, CATALOG.get("SEC", {}))

    def test_comparison_rule_ids_are_stable(self):
        self.assertEqual(
            comparison_rule_id("RLS", "NEW_POTENTIAL_RISK"),
            "SECIMPACT-RLS-001",
        )
        self.assertEqual(
            comparison_rule_id("AUTH", "NO_LONGER_OBSERVED"),
            "SECIMPACT-AUTH-004",
        )
        self.assertIsNone(
            comparison_rule_id("UNKNOWN", "NEW_POTENTIAL_RISK")
        )

    def test_motor03_rule_family_mapping(self):
        self.assertEqual(
            family_for_motor03_rule("SEC-RLS-001"), "RLS"
        )
        self.assertEqual(
            family_for_motor03_rule("SEC-CHANGE-014"), "AUTH"
        )
        self.assertEqual(
            family_for_motor03_rule("SEC-CHANGE-019"), "VIEW"
        )
        self.assertEqual(
            family_for_motor03_rule("SEC-STORAGE-001"), "SUPABASE"
        )
        self.assertIsNone(family_for_motor03_rule("OTHER-001"))

    def test_every_emitted_rule_is_registered(self):
        report = analyze(
            RLS_HISTORY,
            "ALTER TABLE public.docs DISABLE ROW LEVEL SECURITY;",
        )
        for finding in (*report.findings, *report.comparisons):
            self.assertIn(finding.rule_id, CATALOG)


class ValidationTests(unittest.TestCase):

    def test_candidate_filename_collision_rejected(self):
        with self.assertRaises(SecurityImpactV2Error):
            SecurityImpactEngine().analyze(
                [(CANDIDATE, "CREATE TABLE public.t (id int);")],
                (CANDIDATE, "ALTER TABLE public.t ENABLE ROW LEVEL SECURITY;"),
            )

    def test_invalid_migrations_rejected(self):
        with self.assertRaises(SecurityImpactV2Error):
            SecurityImpactEngine().analyze(
                [("no-source",)], (CANDIDATE, "SELECT 1;")
            )

    def test_invalid_candidate_rejected(self):
        with self.assertRaises(SecurityImpactV2Error):
            SecurityImpactEngine().analyze(
                [("0001.sql", "SELECT 1;")], "bad"
            )

    def test_invalid_limits_rejected(self):
        with self.assertRaises(TypeError):
            SecurityImpactEngine({"max_work": 1})


if __name__ == "__main__":
    unittest.main()
