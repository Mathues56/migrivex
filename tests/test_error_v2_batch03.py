"""Tests for Error Intelligence V2 (Engine 06), Cores 07-08.

Covers diagnostic assembly, the JSON contract, bounded serialization, the
unified orchestrator, the CLI and the MCP adapter. These are integration
tests: the reports they assemble come from the real Cores 01-06, not mocks.
"""

import json
import unittest
from unittest import mock

from sql_toolkit.error_v2 import (
    SCHEMA_VERSION,
    DiagnosticAssembly,
    DiagnosticCoverage,
    DiagnosticEvidence,
    DiagnosticHypothesis,
    DiagnosticIdentity,
    DiagnosticLimits,
    DiagnosticOptions,
    DiagnosticRecommendation,
    DiagnosticRequest,
    DiagnosticResult,
    DiagnosticStatus,
    ErrorIntelligenceV2,
    RootCauseEngine,
)
from sql_toolkit.error_v2.diagnostic_assembly import identity_from_target
from sql_toolkit.error_v2.diagnostic_catalog import (
    NEXT_CHECK,
    STATE_RANK,
    STATUS_RANK,
    hypothesis_key,
    recommendation_key,
)
from sql_toolkit.error_v2.diagnostic_contract import (
    ContractError,
    build_document,
    serialize,
    validate_document,
)
from sql_toolkit.error_v2.error_intelligence_engine import (
    DiagnosticResponseLimitError,
)
from sql_toolkit.error_v2.limits import ErrorV2Error
from sql_toolkit.postgres_ast import extract

UNDEFINED_TABLE = {
    "sqlstate": "42P01",
    "message": 'relation "public.orders" does not exist',
    "table": "orders",
    "schema": "public",
}

MIGRATION = "CREATE TABLE public.orders (id int PRIMARY KEY, email text UNIQUE);"


def ast_report():
    return extract(MIGRATION, "m.sql")


def assemble(request=None, **reports):
    return DiagnosticAssembly().assemble(
        request=request if request is not None else DiagnosticRequest(
            sqlstate="42P01", condition="undefined_table", source="structured",
        ),
        **reports,
    )


# ---------------------------------------------------------------------------
# Diagnostic model
# ---------------------------------------------------------------------------


class DiagnosticModelTests(unittest.TestCase):
    def test_status_values_are_stable_strings(self):
        self.assertEqual(
            str(DiagnosticStatus.COMPLETE_WITHIN_MODEL),
            "complete_within_model",
        )
        self.assertEqual(str(DiagnosticStatus.PARTIAL), "partial")

    def test_identity_requires_text(self):
        with self.assertRaises(ErrorV2Error):
            DiagnosticIdentity(text="")

    def test_identity_rejects_bad_generation(self):
        for generation in (0, -1, "2", 2.0):
            with self.assertRaises(ErrorV2Error):
                DiagnosticIdentity(text="public.orders", generation=generation)

    def test_identity_accepts_valid_generation(self):
        identity = DiagnosticIdentity(text="public.orders", generation=3)
        self.assertEqual(identity.as_report()["generation"], 3)

    def test_evidence_requires_fields(self):
        base = {
            "evidence_id": "ev-1", "kind": "sqlstate", "detail": "d",
            "source": "parser",
        }
        for changes in (
            {"evidence_id": ""},
            {"kind": ""},
            {"detail": ""},
            {"source": ""},
        ):
            values = dict(base)
            values.update(changes)
            with self.assertRaises(ErrorV2Error):
                DiagnosticEvidence(**values)

    def test_evidence_supports_must_be_bool(self):
        with self.assertRaises(ErrorV2Error):
            DiagnosticEvidence(
                evidence_id="ev-1", kind="k", detail="d", source="s",
                supports="yes",
            )

    def test_hypothesis_rank_must_be_int(self):
        with self.assertRaises(ErrorV2Error):
            DiagnosticHypothesis(
                hypothesis_id="h", rule="r", category="c", statement="s",
                state="inferred", rank="1",
            )

    def test_coverage_complete_cannot_carry_reason(self):
        with self.assertRaises(ErrorV2Error):
            DiagnosticCoverage(complete=True, reasons=("x",))

    def test_coverage_incomplete_requires_reason(self):
        with self.assertRaises(ErrorV2Error):
            DiagnosticCoverage(complete=False)

    def test_statistics_reject_negative(self):
        from sql_toolkit.error_v2 import DiagnosticStatistics

        with self.assertRaises(ErrorV2Error):
            DiagnosticStatistics(hypotheses=-1)

    def test_limits_reject_transport_below_diagnostic(self):
        with self.assertRaises(ErrorV2Error):
            DiagnosticLimits(
                max_diagnostic_bytes=200000, max_response_bytes=100000,
            )

    def test_options_reject_tiny_output(self):
        with self.assertRaises(ErrorV2Error):
            DiagnosticOptions(max_output_bytes=100)

    def test_result_requires_tuple_collections(self):
        with self.assertRaises(ErrorV2Error):
            DiagnosticResult(
                status=DiagnosticStatus.PARTIAL,
                request=DiagnosticRequest(),
                hypotheses=[],
            )

    def test_default_result_coverage_is_honest(self):
        result = DiagnosticResult(
            status=DiagnosticStatus.PARTIAL,
            request=DiagnosticRequest(),
        )
        self.assertFalse(result.coverage.complete)
        self.assertTrue(result.coverage.reasons)

    def test_result_payload_flags_are_all_false(self):
        payload = DiagnosticResult(
            status=DiagnosticStatus.PARTIAL,
            request=DiagnosticRequest(sqlstate="42P01"),
        ).to_payload()

        for flag in (
            "root_cause_verified", "sql_executed", "database_modified",
            "live_database_verified", "recommendations_executed",
        ):
            self.assertIs(payload[flag], False, flag)


# ---------------------------------------------------------------------------
# Diagnostic assembly
# ---------------------------------------------------------------------------


class DiagnosticAssemblyTests(unittest.TestCase):
    def test_evidence_ids_link_to_hypotheses(self):
        """Regression: kept_evidence was a set of objects, not ids."""

        root_cause = RootCauseEngine().analyze(
            "42P01",
            message='relation "public.orders" does not exist',
            facts={"public.orders": {
                "declared": True, "dropped": True, "generation": 2,
            }},
        )

        result = assemble(root_cause=root_cause)

        self.assertTrue(result.evidence)
        delivered = {item.evidence_id for item in result.evidence}

        for hypothesis in result.hypotheses:
            self.assertTrue(
                hypothesis.evidence_ids,
                f"{hypothesis.hypothesis_id} lost its evidence",
            )

            for evidence_id in (
                hypothesis.evidence_ids
                + hypothesis.contra_evidence_ids
            ):
                self.assertIn(evidence_id, delivered)

    def test_supported_hypothesis_keeps_its_state(self):
        root_cause = RootCauseEngine().analyze(
            "42P01",
            message='relation "public.orders" does not exist',
            facts={"public.orders": {"declared": True, "dropped": True}},
        )

        result = assemble(root_cause=root_cause)

        supported = [
            item for item in result.hypotheses
            if item.state == "supported_by_static_evidence"
        ]

        self.assertTrue(supported)

        for item in supported:
            self.assertTrue(item.evidence_ids)

    def test_contradicted_hypothesis_is_kept_not_dropped(self):
        root_cause = RootCauseEngine().analyze(
            "42P01",
            message='relation "public.orders" does not exist',
            facts={"public.orders": {"declared": True}},
        )

        result = assemble(root_cause=root_cause)

        contradicted = [
            item for item in result.hypotheses
            if item.state == "contradicted_by_available_evidence"
        ]

        self.assertTrue(contradicted)

        for item in contradicted:
            self.assertTrue(item.contra_evidence_ids)

    def test_evidence_cap_downgrades_support(self):
        root_cause = RootCauseEngine().analyze(
            "42P01",
            message='relation "public.orders" does not exist',
            facts={"public.orders": {"declared": True, "dropped": True}},
        )

        limits = DiagnosticLimits(max_evidence=1)

        result = DiagnosticAssembly().assemble(
            request=DiagnosticRequest(sqlstate="42P01"),
            root_cause=root_cause,
            limits=limits,
        )

        self.assertLessEqual(len(result.evidence), 1)
        self.assertTrue(result.statistics.omitted_evidence > 0)
        self.assertTrue(result.statistics.truncated)

        for hypothesis in result.hypotheses:
            if not hypothesis.evidence_ids:
                self.assertNotEqual(
                    hypothesis.state, "supported_by_static_evidence",
                )

    def test_status_is_resource_limit_when_truncated(self):
        root_cause = RootCauseEngine().analyze(
            "42P01",
            message='relation "public.orders" does not exist',
            facts={"public.orders": {"declared": True, "dropped": True}},
        )

        result = DiagnosticAssembly().assemble(
            request=DiagnosticRequest(sqlstate="42P01"),
            root_cause=root_cause,
            limits=DiagnosticLimits(max_evidence=1),
        )

        self.assertEqual(result.status, DiagnosticStatus.RESOURCE_LIMIT)

    def test_hypotheses_ordered_deterministically(self):
        root_cause = RootCauseEngine().analyze(
            "23505",
            message="duplicate key",
            facts={},
        )

        first = assemble(root_cause=root_cause)
        second = assemble(root_cause=root_cause)

        self.assertEqual(
            [item.hypothesis_id for item in first.hypotheses],
            [item.hypothesis_id for item in second.hypotheses],
        )
        self.assertEqual(
            [item.rank for item in first.hypotheses],
            list(range(len(first.hypotheses))),
        )

    def test_hypothesis_ordering_does_not_use_confidence(self):
        """Ranking is state-first, not a fabricated percentage."""

        class Fake:
            def __init__(self, state, category="x", obj=None, rule="r",
                         hid="h"):
                self.state = state
                self.category = category
                self.object_ref = obj
                self.rule = rule
                self.hypothesis_id = hid

        ordered = sorted(
            [
                Fake("contradicted_by_available_evidence", hid="c"),
                Fake("supported_by_static_evidence", hid="s"),
                Fake("inferred", hid="i"),
            ],
            key=hypothesis_key,
        )

        self.assertEqual(
            [item.hypothesis_id for item in ordered], ["s", "i", "c"],
        )
        self.assertEqual(list(STATE_RANK), [
            "supported_by_static_evidence",
            "consistent_with_reported_error",
            "inferred",
            "unknown",
            "contradicted_by_available_evidence",
        ])

    def test_destructive_recommendations_sort_last(self):
        class Fake:
            def __init__(self, status, destructive, rid):
                self.status = status
                self.destructive = destructive
                self.rule = "r"
                self.recommendation_id = rid

        ordered = sorted(
            [
                Fake("verify_declaration", True, "a"),
                Fake("verify_declaration", False, "b"),
            ],
            key=recommendation_key,
        )

        self.assertEqual(
            [item.recommendation_id for item in ordered], ["b", "a"],
        )
        self.assertIn("verify_declaration", STATUS_RANK)

    def test_recommendation_evidence_resolves_to_delivered_ids(self):
        root_cause = RootCauseEngine().analyze(
            "42P01",
            message='relation "public.orders" does not exist',
            facts={"public.orders": {"declared": True, "dropped": True}},
        )

        from sql_toolkit.error_v2.evidence_engine import EvidenceEngine

        _report, stages = EvidenceEngine().run(UNDEFINED_TABLE)

        result = assemble(
            root_cause=root_cause,
            resolution=stages["resolution_intelligence"],
        )

        delivered = {item.evidence_id for item in result.evidence}

        for recommendation in result.recommendations:
            for evidence_id in recommendation.evidence_ids:
                self.assertIn(evidence_id, delivered)

    def test_recommendation_hypothesis_link_is_conservative(self):
        """A link is asserted only when exactly one hypothesis fits."""

        root_cause = RootCauseEngine().analyze(
            "42P01",
            message='relation "public.orders" does not exist',
            facts={},
        )

        from sql_toolkit.error_v2.evidence_engine import EvidenceEngine

        _report, stages = EvidenceEngine().run(UNDEFINED_TABLE)

        result = assemble(
            root_cause=root_cause,
            resolution=stages["resolution_intelligence"],
        )

        by_id = {item.hypothesis_id: item for item in result.hypotheses}

        for recommendation in result.recommendations:
            if recommendation.hypothesis is None:
                continue

            self.assertIn(recommendation.hypothesis, by_id)
            self.assertEqual(
                by_id[recommendation.hypothesis].category,
                recommendation.category,
            )

    def test_no_orphan_recommendations_when_hypotheses_dropped(self):
        root_cause = RootCauseEngine().analyze(
            "42P01",
            message='relation "public.orders" does not exist',
            facts={},
        )

        from sql_toolkit.error_v2.evidence_engine import EvidenceEngine

        _report, stages = EvidenceEngine().run(UNDEFINED_TABLE)

        result = DiagnosticAssembly().assemble(
            request=DiagnosticRequest(sqlstate="42P01"),
            root_cause=root_cause,
            resolution=stages["resolution_intelligence"],
            limits=DiagnosticLimits(max_hypotheses=0),
        )

        self.assertEqual(result.hypotheses, ())
        self.assertEqual(result.recommendations, ())

    def test_required_information_merges_and_sorts(self):
        root_cause = RootCauseEngine().analyze(
            "42P01",
            message='relation "public.orders" does not exist',
            facts={},
        )

        result = assemble(root_cause=root_cause)
        names = result.required_information

        self.assertEqual(list(names), sorted(names))
        self.assertEqual(len(names), len(set(names)))

    def test_coverage_preserves_not_run_dimensions(self):
        result = assemble()

        dimensions = dict(result.coverage.dimensions)

        self.assertIn("context_correlation", dimensions)
        self.assertFalse(result.coverage.complete)
        self.assertTrue(result.coverage.reasons)

    def test_limitations_are_merged(self):
        root_cause = RootCauseEngine().analyze(
            "42P01",
            message='relation "public.orders" does not exist',
            facts={},
        )

        result = assemble(root_cause=root_cause)

        self.assertEqual(list(result.limitations), sorted(result.limitations))
        self.assertTrue(result.limitations)

    def test_sections_are_ordered_and_titled(self):
        from sql_toolkit.error_v2.diagnostic_model import DIAGNOSTIC_SECTIONS

        result = assemble()
        kinds = [item.kind for item in result.sections]

        self.assertEqual(kinds, list(DIAGNOSTIC_SECTIONS))

        for section in result.sections:
            self.assertTrue(section.title)
            self.assertIsInstance(section.items, tuple)

    def test_identity_from_target_preserves_every_field(self):
        from sql_toolkit.error_v2.correlation_model import CorrelationTarget

        target = CorrelationTarget(
            text="public.orders", schema="public", name="orders",
            kind="table", subobject="email", generation=4,
        )

        identity = identity_from_target(target)

        self.assertEqual(identity.schema, "public")
        self.assertEqual(identity.name, "orders")
        self.assertEqual(identity.subobject, "email")
        self.assertEqual(identity.generation, 4)
        self.assertEqual(identity.kind, "table")

    def test_classification_block_reports_catalog_match(self):
        result = assemble()
        self.assertEqual(result.classification["catalog_version"], "17")
        self.assertTrue(result.classification["catalog_match"])

    def test_unknown_sqlstate_is_reported_as_catalog_nonmatch(self):
        """An unknown code must not be dropped; it is an explicit non-match."""

        result = DiagnosticAssembly().assemble(
            request=DiagnosticRequest(sqlstate="ZZZZZ"),
            root_cause=RootCauseEngine().analyze("ZZZZZ"),
        )

        self.assertFalse(result.classification["catalog_match"])
        self.assertFalse(result.classification["specialized_support"])
        # No hypotheses and incomplete coverage: an honest gap, not a cause.
        self.assertEqual(result.status, DiagnosticStatus.PARTIAL)
        self.assertEqual(result.hypotheses, ())


# ---------------------------------------------------------------------------
# JSON contract
# ---------------------------------------------------------------------------


class DiagnosticContractTests(unittest.TestCase):
    def document(self, **overrides):
        request = overrides.pop("request", DiagnosticRequest(
            sqlstate="42P01", condition="undefined_table", source="structured",
        ))
        return build_document(DiagnosticResult(
            status=DiagnosticStatus.PARTIAL, request=request, **overrides,
        ))

    def test_document_has_required_keys(self):
        problems = validate_document(self.document())
        self.assertEqual(problems, [])

    def test_schema_version_is_stable(self):
        self.assertEqual(SCHEMA_VERSION, "1.0")
        self.assertEqual(self.document()["schema_version"], "1.0")

    def test_missing_key_is_reported(self):
        document = self.document()
        document.pop("coverage")
        self.assertIn("missing:coverage", validate_document(document))

    def test_non_object_is_reported(self):
        self.assertEqual(validate_document([]), ["document_not_object"])

    def test_true_flag_is_rejected(self):
        document = self.document()
        document["sql_executed"] = True
        self.assertIn("flag:sql_executed", validate_document(document))

    def test_truthy_non_bool_flag_is_rejected(self):
        document = self.document()
        document["root_cause_verified"] = 1
        self.assertIn("flag:root_cause_verified", validate_document(document))

    def test_duplicate_hypothesis_id_is_rejected(self):
        hypothesis = DiagnosticHypothesis(
            hypothesis_id="h-1", rule="r", category="c", statement="s",
            state="inferred",
        )

        document = self.document(hypotheses=(hypothesis, hypothesis))

        self.assertIn(
            "hypotheses:duplicate_id", validate_document(document),
        )

    def test_broken_evidence_reference_is_rejected(self):
        hypothesis = DiagnosticHypothesis(
            hypothesis_id="h-1", rule="r", category="c", statement="s",
            state="supported_by_static_evidence", evidence_ids=("ev-0009",),
        )

        document = self.document(hypotheses=(hypothesis,))

        self.assertIn(
            "hypotheses:broken_reference", validate_document(document),
        )

    def test_supported_claim_without_evidence_is_rejected(self):
        hypothesis = DiagnosticHypothesis(
            hypothesis_id="h-1", rule="r", category="c", statement="s",
            state="supported_by_static_evidence",
        )

        document = self.document(hypotheses=(hypothesis,))

        self.assertIn(
            "hypotheses:unsupported_claim", validate_document(document),
        )

    def test_executable_statement_is_rejected(self):
        recommendation = DiagnosticRecommendation(
            recommendation_id="r-1", rule="r", category="c",
            status="review_required", statement="DROP TABLE orders;",
        )

        document = self.document(recommendations=(recommendation,))

        self.assertIn(
            "recommendations:executable_sql", validate_document(document),
        )

    def test_statistics_mismatch_is_rejected(self):
        document = self.document()
        document["statistics"]["hypotheses"] = 5
        self.assertIn(
            "statistics:hypotheses_mismatch", validate_document(document),
        )

    def test_incomplete_coverage_without_reason_is_rejected(self):
        document = self.document()
        document["coverage"]["reasons"] = []
        self.assertIn(
            "coverage:incomplete_without_reason", validate_document(document),
        )

    def test_identity_is_nested_in_error_block(self):
        identity = DiagnosticIdentity(
            text="public.orders", schema="public", name="orders",
            generation=2,
        )

        document = build_document(DiagnosticResult(
            status=DiagnosticStatus.PARTIAL,
            request=DiagnosticRequest(sqlstate="42P01", identity=identity),
        ))

        self.assertEqual(
            document["error"]["identity"]["generation"], 2,
        )
        self.assertNotIn("identity", document)
        self.assertEqual(validate_document(document), [])

    def test_identity_generation_is_validated(self):
        document = self.document()
        document["error"]["identity"] = {"text": "t", "generation": 0}
        self.assertIn(
            "error:identity:generation", validate_document(document),
        )


class SerializationTests(unittest.TestCase):
    def result(self, **options):
        return ErrorIntelligenceV2().diagnose(UNDEFINED_TABLE, **options)

    def test_full_document_is_deterministic(self):
        first = ErrorIntelligenceV2().diagnose_document(UNDEFINED_TABLE)[0]
        second = ErrorIntelligenceV2().diagnose_document(UNDEFINED_TABLE)[0]
        self.assertEqual(first, second)
        self.assertEqual(first.encode("utf-8"), second.encode("utf-8"))

    def test_full_document_is_valid_json(self):
        text, document = ErrorIntelligenceV2().diagnose_document(
            UNDEFINED_TABLE,
        )

        self.assertEqual(json.loads(text), document)
        self.assertEqual(validate_document(document), [])

    def test_output_bytes_matches_emitted_size(self):
        text, document = ErrorIntelligenceV2().diagnose_document(
            UNDEFINED_TABLE,
        )

        self.assertEqual(
            document["statistics"]["output_bytes"],
            len(text.encode("utf-8")),
        )

    def test_reduced_document_fits_and_keeps_facts(self):
        text, document = ErrorIntelligenceV2().diagnose_document(
            UNDEFINED_TABLE,
            options=DiagnosticOptions(max_output_bytes=6000),
        )

        self.assertLessEqual(len(text.encode("utf-8")), 6000)
        self.assertEqual(document["reason"], "response_reduced_to_fit")
        self.assertEqual(document["sections"], [])
        self.assertTrue(document["hypotheses"])
        self.assertIn("response_reduced_to_fit", document["limitations"])
        self.assertEqual(validate_document(document), [])

    def test_minimal_document_is_returned_when_needed(self):
        text, document = ErrorIntelligenceV2().diagnose_document(
            UNDEFINED_TABLE,
            options=DiagnosticOptions(max_output_bytes=900),
        )

        self.assertLessEqual(len(text.encode("utf-8")), 900)
        self.assertEqual(document["reason"], "minimal_diagnostic")
        self.assertEqual(document["hypotheses"], [])
        self.assertEqual(document["recommendations"], [])
        self.assertEqual(validate_document(document), [])
        self.assertLessEqual(document["statistics"]["output_bytes"], 900)

    def test_impossible_limit_raises_controlled_error(self):
        with self.assertRaises(DiagnosticResponseLimitError):
            ErrorIntelligenceV2().diagnose_document(
                UNDEFINED_TABLE,
                options=DiagnosticOptions(max_output_bytes=512),
            )

    def test_duplicate_json_keys_are_rejected(self):
        from sql_toolkit.error_v2.diagnostic_contract import (
            _reject_duplicate_keys,
        )

        with self.assertRaises(ContractError):
            _reject_duplicate_keys('{"a": 1, "a": 2}')

    def test_non_finite_value_is_rejected(self):
        result = DiagnosticResult(
            status=DiagnosticStatus.PARTIAL,
            request=DiagnosticRequest(sqlstate="42P01"),
            resources={"ratio": float("nan")},
        )

        with self.assertRaises(ErrorV2Error):
            serialize(result, max_bytes=100000)

    def test_non_json_object_becomes_type_marker(self):
        result = DiagnosticResult(
            status=DiagnosticStatus.PARTIAL,
            request=DiagnosticRequest(sqlstate="42P01"),
            resources={"obj": object()},
        )

        text, _document = serialize(result, max_bytes=100000)
        parsed = json.loads(text)
        self.assertIn("<object>", parsed["resource_usage"]["obj"])


# ---------------------------------------------------------------------------
# Unified orchestrator
# ---------------------------------------------------------------------------


class UnifiedEngineTests(unittest.TestCase):
    def test_text_input_runs_the_pipeline(self):
        result = ErrorIntelligenceV2().diagnose(
            "ERROR: relation \"public.orders\" does not exist\n"
            "SQLSTATE: 42P01",
        )

        self.assertTrue(result.hypotheses)
        self.assertTrue(result.evidence)

    def test_structured_input_runs_the_pipeline(self):
        result = ErrorIntelligenceV2().diagnose(UNDEFINED_TABLE)
        self.assertTrue(result.hypotheses)
        self.assertEqual(result.request.sqlstate, "42P01")

    def test_ast_facts_contradict_not_declared(self):
        result = ErrorIntelligenceV2().diagnose(UNDEFINED_TABLE, ast=ast_report())

        states = {item.hypothesis_id: item.state for item in result.hypotheses}
        self.assertIn(
            "contradicted_by_available_evidence", states.values(),
        )

    def test_input_is_bounded(self):
        limits = DiagnosticLimits(max_input_bytes=16)

        with self.assertRaises(ErrorV2Error):
            ErrorIntelligenceV2(limits).diagnose({"sqlstate": "42P01",
                                                  "message": "x" * 100})

    def test_empty_input_is_rejected(self):
        for value in ("", "   ", {}):
            with self.assertRaises(ErrorV2Error):
                ErrorIntelligenceV2().diagnose(value)

    def test_wrong_input_type_is_rejected(self):
        with self.assertRaises(ErrorV2Error):
            ErrorIntelligenceV2().diagnose(42)

    def test_no_sqlstate_yields_invalid_or_empty(self):
        result = ErrorIntelligenceV2().diagnose(
            "something happened without a code",
        )

        self.assertIn(
            result.status,
            (DiagnosticStatus.UNSUPPORTED, DiagnosticStatus.PARTIAL),
        )

    def test_unknown_sqlstate_is_not_invented(self):
        _text, document = ErrorIntelligenceV2().diagnose_document(
            {"sqlstate": "ZZZZZ", "message": "unknown"},
        )

        self.assertIsNone(document["error"]["condition"])
        self.assertFalse(document["classification"]["catalog_match"])
        # Coverage is incomplete because no stage could classify the code.
        self.assertIn(document["status"], ("partial", "unsupported"))
        self.assertEqual(document["hypotheses"], [])

    def test_invalid_sqlstate_is_reported_invalid(self):
        _text, document = ErrorIntelligenceV2().diagnose_document(
            {"sqlstate": "42P0", "message": "short code"},
        )

        self.assertNotEqual(document["status"], "complete_within_model")
        self.assertEqual(validate_document(document), [])

    def test_document_flags_are_all_false(self):
        _text, document = ErrorIntelligenceV2().diagnose_document(
            UNDEFINED_TABLE,
        )

        for flag in (
            "root_cause_verified", "sql_executed", "database_modified",
            "live_database_verified", "recommendations_executed",
            "automatic_fix",
        ):
            self.assertIs(document[flag], False, flag)

    def test_recommendations_never_end_with_semicolon(self):
        _text, document = ErrorIntelligenceV2().diagnose_document(
            UNDEFINED_TABLE,
        )

        for recommendation in document["recommendations"]:
            self.assertFalse(recommendation["statement"].strip().endswith(";"))

    def test_next_check_is_known_or_default(self):
        _text, document = ErrorIntelligenceV2().diagnose_document(
            UNDEFINED_TABLE,
        )

        known = set(NEXT_CHECK.values())

        for recommendation in document["recommendations"]:
            self.assertIn(recommendation["next_check"], known)

    def test_six_stages_are_reused_not_reimplemented(self):
        """The orchestrator delegates to EvidenceEngine().run(...)."""

        from sql_toolkit.error_v2 import evidence_engine

        with mock.patch.object(
            evidence_engine, "EvidenceEngine", wraps=evidence_engine.EvidenceEngine,
        ) as patched:
            ErrorIntelligenceV2().diagnose(UNDEFINED_TABLE)
            self.assertEqual(patched.call_count, 1)

    def test_reanalysis_is_single_pass(self):
        """Correlation facts trigger at most one root-cause re-analysis."""

        from sql_toolkit.error_v2 import root_cause_engine

        original = root_cause_engine.RootCauseEngine.analyze
        calls = {"n": 0}

        def counting(self, *args, **kwargs):
            calls["n"] += 1
            return original(self, *args, **kwargs)

        with mock.patch.object(
            root_cause_engine.RootCauseEngine, "analyze", counting,
        ):
            ErrorIntelligenceV2().diagnose(UNDEFINED_TABLE, ast=ast_report())

        # One analysis inside EvidenceEngine.run, at most one re-analysis.
        self.assertLessEqual(calls["n"], 2)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


class DiagnosticCliTests(unittest.TestCase):
    def test_blocked_payload_is_honest(self):
        from sql_toolkit.error_v2.cli import _blocked

        payload = _blocked("invalid_error_input")

        self.assertEqual(payload["status"], "invalid_request")
        self.assertIs(payload["sql_executed"], False)
        self.assertIs(payload["automatic_fix"], False)

    def test_cli_emits_valid_document(self):
        import io
        from contextlib import redirect_stdout

        from sql_toolkit.error_v2.cli import main

        buffer = io.StringIO()

        with redirect_stdout(buffer):
            code = main(["--sqlstate", "42P01", "--target", "public.orders"])

        document = json.loads(buffer.getvalue())

        self.assertIn(code, (0, 2))
        self.assertEqual(document["engine"], "error_intelligence_v2")
        self.assertEqual(validate_document(document), [])

    def test_cli_no_input_is_invalid_request(self):
        import io
        from contextlib import redirect_stdout

        from sql_toolkit.error_v2.cli import main

        buffer = io.StringIO()

        with redirect_stdout(buffer):
            code = main([])

        document = json.loads(buffer.getvalue())

        self.assertEqual(code, 1)
        self.assertEqual(document["status"], "invalid_request")

    def test_cli_message_input(self):
        import io
        from contextlib import redirect_stdout

        from sql_toolkit.error_v2.cli import main

        buffer = io.StringIO()

        with redirect_stdout(buffer):
            code = main(["--sqlstate", "23505", "--message", "duplicate key"])

        document = json.loads(buffer.getvalue())

        self.assertIn(code, (0, 2))
        self.assertEqual(document["error"]["sqlstate"], "23505")


# ---------------------------------------------------------------------------
# MCP adapter
# ---------------------------------------------------------------------------


class DiagnosticMcpAdapterTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self.root = Path(tempfile.mkdtemp())
        migrations = self.root / "migrations"
        migrations.mkdir()
        (migrations / "0001_init.sql").write_text(MIGRATION, encoding="utf-8")

    def test_diagnose_returns_valid_document(self):
        from sql_toolkit.error_v2.mcp_adapter import diagnose_error_v2

        document = diagnose_error_v2(
            self.root, sqlstate="42P01", target="public.orders",
        )

        self.assertEqual(document["engine"], "error_intelligence_v2")
        self.assertEqual(validate_document(document), [])

    def test_no_input_is_blocked(self):
        from sql_toolkit.error_v2.mcp_adapter import diagnose_error_v2

        blocked = diagnose_error_v2(self.root)

        self.assertEqual(blocked["status"], "invalid_request")

    def test_oversized_message_is_blocked(self):
        from sql_toolkit.error_v2.mcp_adapter import (
            MAX_MESSAGE_BYTES,
            diagnose_error_v2,
        )

        blocked = diagnose_error_v2(
            self.root, sqlstate="42P01",
            message="x" * (MAX_MESSAGE_BYTES + 1),
        )

        self.assertEqual(blocked["status"], "invalid_request")

    def test_invalid_sqlstate_is_blocked(self):
        from sql_toolkit.error_v2.mcp_adapter import diagnose_error_v2

        blocked = diagnose_error_v2(self.root, sqlstate="!!!")

        self.assertEqual(blocked["status"], "invalid_request")

    def test_invalid_output_limit_is_blocked(self):
        from sql_toolkit.error_v2.mcp_adapter import diagnose_error_v2

        for limit in (0, 100, 10 ** 9):
            blocked = diagnose_error_v2(
                self.root, sqlstate="42P01", max_output_bytes=limit,
            )
            self.assertEqual(blocked["status"], "invalid_request")

    def test_project_migrations_are_used_as_evidence(self):
        from sql_toolkit.error_v2.mcp_adapter import diagnose_error_v2

        document = diagnose_error_v2(
            self.root, sqlstate="42P01", target="public.orders",
        )

        self.assertEqual(document["project_sources"], 1)

        states = {
            item["state"] for item in document["hypotheses"]
        }
        self.assertIn("contradicted_by_available_evidence", states)

    def test_blocked_payload_has_no_sql(self):
        from sql_toolkit.error_v2.mcp_adapter import blocked

        payload = blocked("invalid_request")

        self.assertIs(payload["sql_executed"], False)
        self.assertIs(payload["database_modified"], False)
        self.assertIs(payload["automatic_fix"], False)


# ---------------------------------------------------------------------------
# Backward compatibility
# ---------------------------------------------------------------------------


class BackwardCompatibilityTests(unittest.TestCase):
    def test_v1_diagnose_still_works(self):
        from sql_toolkit.error_engine import diagnose

        report = diagnose("42P01")

        self.assertEqual(report["category"], "undefined_table")

    def test_v2_does_not_replace_v1(self):
        from sql_toolkit import error_engine, error_v2

        self.assertIsNot(error_engine.diagnose, error_v2.diagnose)

    def test_cli_still_has_both_commands(self):
        from sql_toolkit.cli import COMMANDS

        self.assertIn("diagnose", COMMANDS)
        self.assertIn("diagnose-v2", COMMANDS)


if __name__ == "__main__":
    unittest.main()
