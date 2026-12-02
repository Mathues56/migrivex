"""Evidence provenance regression tests."""

import unittest

from sql_toolkit.security_v2.model import Evidence
from sql_toolkit.security_v2.object_rules import object_findings
from sql_toolkit.security_v2.object_security import (
    ObjectKey,
    ObjectSecurityRegistry,
    SearchPathMode,
)
from sql_toolkit.security_v2.state import StateStatus


class EvidenceProvenanceTests(unittest.TestCase):

    def setUp(self):
        self.registry = ObjectSecurityRegistry()

        self.created = Evidence(
            file="001.sql",
            line=1,
            column=1,
            offset=0,
            statement_type="CreateFunctionStmt",
        )

        self.altered = Evidence(
            file="002.sql",
            line=1,
            column=1,
            offset=0,
            statement_type="AlterFunctionStmt",
        )

        self.key = ObjectKey(
            "function",
            "public",
            "example",
            (),
        )

    def create_function(self):
        status = self.registry.create(
            self.key,
            self.created,
            security_definer=True,
        )

        self.assertEqual(
            status,
            StateStatus.APPLIED,
        )

    def findings(self):
        state = self.registry.lookup(self.key)

        return {
            finding.rule_id: finding
            for finding in object_findings(state)
        }

    def test_creation_evidence(self):
        self.create_function()

        state = self.registry.lookup(self.key)

        self.assertEqual(
            state.creation_evidence,
            self.created,
        )

    def test_owner_change_preserves_definer_evidence(self):
        self.create_function()

        self.registry.alter(
            self.key,
            self.altered,
            owner="review_owner",
        )

        finding = self.findings()["SEC-FUNC-001"]

        self.assertEqual(
            finding.evidence,
            (self.created,),
        )

    def test_general_evidence_remains_latest(self):
        self.create_function()

        self.registry.alter(
            self.key,
            self.altered,
            owner="review_owner",
        )

        state = self.registry.lookup(self.key)

        self.assertEqual(
            state.evidence,
            self.altered,
        )

    def test_search_path_change_preserves_definer_origin(self):
        self.create_function()

        self.registry.alter(
            self.key,
            self.altered,
            search_path_mode=SearchPathMode.EXPLICIT,
            search_path=("pg_catalog",),
        )

        findings = self.findings()

        self.assertEqual(
            findings["SEC-FUNC-001"].evidence,
            (self.created,),
        )

        self.assertEqual(
            findings["SEC-FUNC-003"].evidence,
            (self.created, self.altered),
        )

    def test_definer_change_updates_provenance(self):
        self.registry.create(
            self.key,
            self.created,
            security_definer=False,
        )

        self.registry.alter(
            self.key,
            self.altered,
            security_definer=True,
        )

        self.assertEqual(
            self.findings()["SEC-FUNC-001"].evidence,
            (self.altered,),
        )

    def test_invoker_change_removes_definer_finding(self):
        self.create_function()

        self.registry.alter(
            self.key,
            self.altered,
            security_definer=False,
        )

        self.assertNotIn(
            "SEC-FUNC-001",
            self.findings(),
        )

    def test_duplicate_evidence_removed(self):
        self.create_function()

        self.assertEqual(
            self.findings()["SEC-FUNC-002"].evidence,
            (self.created,),
        )

    def test_history_preserves_original_state(self):
        self.create_function()

        self.registry.alter(
            self.key,
            self.altered,
            owner="review_owner",
        )

        history = self.registry.history()

        self.assertEqual(
            history[0].after.evidence,
            self.created,
        )

        self.assertEqual(
            history[1].evidence,
            self.altered,
        )

    def test_view_evidence_survives_owner_change(self):
        self.key = ObjectKey(
            "view",
            "public",
            "example",
        )

        self.registry.create(
            self.key,
            self.created,
            security_invoker=False,
        )

        self.registry.alter(
            self.key,
            self.altered,
            owner="review_owner",
        )

        self.assertEqual(
            self.findings()["SEC-VIEW-001"].evidence,
            (self.created,),
        )

    def test_materialized_view_creation_evidence(self):
        self.key = ObjectKey(
            "materialized_view",
            "public",
            "example",
        )

        self.registry.create(
            self.key,
            self.created,
        )

        self.registry.alter(
            self.key,
            self.altered,
            owner="review_owner",
        )

        self.assertEqual(
            self.findings()["SEC-VIEW-002"].evidence,
            (self.created,),
        )


if __name__ == "__main__":
    unittest.main()
