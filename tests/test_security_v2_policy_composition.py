"""Conditional RLS policy composition tests."""

import unittest

from sql_toolkit.security_v2.policy_adapter import PolicyAstAdapter
from sql_toolkit.security_v2.policy_composition import (
    PolicyCompositionEngine,
    PolicyPhase,
    PredicateResult,
)
from sql_toolkit.security_v2.rls import PolicyCommand

BASE = (
    "CREATE TABLE public.example (id bigint);"
    "ALTER TABLE public.example ENABLE ROW LEVEL SECURITY;"
)


class PolicyCompositionTests(unittest.TestCase):

    def setUp(self):
        self.adapter = PolicyAstAdapter()
        self.engine = PolicyCompositionEngine(self.adapter)

    def ingest(self, source):
        return self.adapter.ingest(
            source,
            "composition.sql",
        )

    def compose(
        self,
        command=PolicyCommand.SELECT,
        phase=PolicyPhase.USING,
        **options,
    ):
        return self.engine.compose(
            "public",
            "example",
            command,
            phase,
            **options,
        )

    def test_no_policy_defaults_to_fail(self):
        self.ingest(BASE)

        self.assertEqual(
            self.compose().result,
            PredicateResult.FAIL,
        )

    def test_public_true_predicate(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "FOR SELECT USING (true);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.PASS,
        )

    def test_public_false_predicate(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "FOR SELECT USING (false);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.FAIL,
        )

    def test_null_predicate(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "FOR SELECT USING (NULL);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.FAIL,
        )

    def test_permissive_or(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "USING (false);"
            "CREATE POLICY b ON public.example "
            "USING (true);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.PASS,
        )

    def test_restrictive_and(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "USING (true);"
            "CREATE POLICY b ON public.example "
            "AS RESTRICTIVE USING (false);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.FAIL,
        )

    def test_restrictive_only(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "AS RESTRICTIVE USING (true);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.FAIL,
        )

    def test_restrictive_null(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "USING (true);"
            "CREATE POLICY b ON public.example "
            "AS RESTRICTIVE USING (NULL);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.FAIL,
        )

    def test_unclassified_expression(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "USING (id = 10);"
        )

        result = self.compose()

        self.assertEqual(
            result.result,
            PredicateResult.UNKNOWN,
        )

        self.assertFalse(result.complete)

    def test_unknown_restrictive_predicate(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "USING (true);"
            "CREATE POLICY b ON public.example "
            "AS RESTRICTIVE USING (id = 10);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.UNKNOWN,
        )

    def test_named_role_applicability_unknown(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "TO reader USING (true);"
        )

        result = self.compose()

        self.assertEqual(
            result.result,
            PredicateResult.UNKNOWN,
        )

        self.assertIn(
            "role_applicability_unknown",
            result.reasons,
        )

    def test_named_restrictive_applicability_unknown(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "USING (true);"
            "CREATE POLICY b ON public.example "
            "AS RESTRICTIVE TO reader USING (false);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.UNKNOWN,
        )

    def test_unknown_cannot_override_known_false(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "USING (id = 10);"
            "CREATE POLICY b ON public.example "
            "AS RESTRICTIVE USING (false);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.FAIL,
        )

    def test_command_filter(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "FOR DELETE USING (true);"
        )

        result = self.compose()

        self.assertEqual(result.matched, 0)

        self.assertEqual(
            result.result,
            PredicateResult.FAIL,
        )

    def test_all_policy_matches_select(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "FOR ALL USING (true);"
        )

        self.assertEqual(
            self.compose().matched,
            1,
        )

    def test_insert_with_check(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "FOR INSERT WITH CHECK (false);"
        )

        result = self.compose(
            PolicyCommand.INSERT,
            PolicyPhase.WITH_CHECK,
        )

        self.assertEqual(
            result.result,
            PredicateResult.FAIL,
        )

    def test_update_phases_are_independent(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "FOR UPDATE USING (true) "
            "WITH CHECK (false);"
        )

        using = self.compose(
            PolicyCommand.UPDATE,
            PolicyPhase.USING,
        )

        check = self.compose(
            PolicyCommand.UPDATE,
            PolicyPhase.WITH_CHECK,
        )

        self.assertEqual(
            using.result,
            PredicateResult.PASS,
        )

        self.assertEqual(
            check.result,
            PredicateResult.FAIL,
        )

    def test_update_implicit_check(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "FOR UPDATE USING (false);"
        )

        result = self.compose(
            PolicyCommand.UPDATE,
            PolicyPhase.WITH_CHECK,
        )

        self.assertEqual(
            result.result,
            PredicateResult.FAIL,
        )

    def test_all_implicit_check(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "FOR ALL USING (false);"
        )

        result = self.compose(
            PolicyCommand.INSERT,
            PolicyPhase.WITH_CHECK,
        )

        self.assertEqual(
            result.result,
            PredicateResult.FAIL,
        )

    def test_rls_disabled(self):
        self.ingest(
            "CREATE TABLE public.example (id bigint);"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.NOT_ENFORCED,
        )

    def test_missing_relation(self):
        result = self.compose()

        self.assertEqual(
            result.result,
            PredicateResult.UNKNOWN,
        )

        self.assertFalse(result.complete)

    def test_incomplete_stream(self):
        self.ingest(
            BASE
            + "ALTER TABLE public.example "
            "RENAME TO archive;"
        )

        result = self.compose()

        self.assertEqual(
            result.result,
            PredicateResult.UNKNOWN,
        )

        self.assertIn(
            "historical_stream_incomplete",
            result.reasons,
        )

    def test_dropped_policy_excluded(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "USING (true);"
            "DROP POLICY a ON public.example;"
        )

        self.assertEqual(
            self.compose().result,
            PredicateResult.FAIL,
        )

    def test_old_table_generation_excluded(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "USING (true);"
            "DROP TABLE public.example;"
            + BASE
        )

        result = self.compose()

        self.assertEqual(result.matched, 0)

        self.assertEqual(
            result.result,
            PredicateResult.FAIL,
        )

    def test_examination_limit(self):
        self.ingest(
            BASE
            + "CREATE POLICY a ON public.example "
            "USING (true);"
        )

        result = self.compose(max_examined=0)

        self.assertEqual(result.examined, 0)

        self.assertEqual(
            result.result,
            PredicateResult.UNKNOWN,
        )

        self.assertIn(
            "examination_limit",
            result.reasons,
        )

    def test_invalid_phase(self):
        with self.assertRaises(ValueError):
            self.compose(
                PolicyCommand.SELECT,
                PolicyPhase.WITH_CHECK,
            )

    def test_invalid_limit(self):
        with self.assertRaises(ValueError):
            self.compose(max_examined=-1)

    def test_no_effective_security_claim(self):
        self.ingest(BASE)

        result = self.compose()

        self.assertFalse(
            result.effective_permissions_verified
        )

        self.assertFalse(
            result.tenant_isolation_verified
        )


if __name__ == "__main__":
    unittest.main()
