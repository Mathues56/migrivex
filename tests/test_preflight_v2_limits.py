"""Tests for preflight V2 budget accounting, JSON contract and serialization.

The contract module validates what the serializer emitted; these tests check
that a valid response passes, that each documented violation is detected, and
that truncation is always explicit rather than silent.
"""

import json
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sql_toolkit.preflight_v2.diagnostic_collector import (
    DiagnosticCollector,
)
from sql_toolkit.preflight_v2.diagnostic_contract import (
    MANDATORY_FLAGS,
    REQUIRED_FIELDS,
    validate_response,
)
from sql_toolkit.preflight_v2.diagnostic_serialization import (
    DiagnosticResponseLimitError,
    encode,
    serialize_result,
)
from sql_toolkit.preflight_v2.risk_model import (
    CORE_NAMES,
    COVERAGE_DOMAINS,
    DiagnosticLimits,
    DiagnosticSource,
    DiagnosticState,
    RiskConfidence,
    RiskDimension,
    RiskEvidence,
    RiskFinding,
    RiskSeverity,
    RiskV2Error,
)

COMPLETE = dict.fromkeys(
    COVERAGE_DOMAINS, (DiagnosticState.COMPLETE_WITHIN_MODEL, ())
)

BUDGET = 200000


def finding(index, rule_id="PREFLIGHT-DATA-004",
            severity=RiskSeverity.HIGH, subject=None):
    return RiskFinding(
        finding_id=f"PF-{index:016d}",
        rule_id=rule_id,
        dimension=(
            RiskDimension.DATA_LOSS
            if rule_id.startswith("PREFLIGHT-DATA")
            else RiskDimension.STRUCTURAL
        ),
        severity=severity,
        confidence=RiskConfidence.STATIC_EVIDENCE,
        subject=subject or f"public.table_{index}",
        statement_index=index,
        message="A DELETE statement declares no predicate.",
        consequence="rows_deleted_by_dml",
        evidence=(
            RiskEvidence(
                file="001.sql",
                line=index + 1,
                column=1,
                origin_rule="delete_without_where",
                origin_core="operation_intelligence",
                statement_kind="DeleteStmt",
                origin="candidate",
            ),
        ),
        origin_rules=("delete_without_where",),
        origin_cores=("operation_intelligence",),
    )


SOURCES = tuple(
    DiagnosticSource(core=core, ran=True, complete=True)
    for core in CORE_NAMES
)


def result(findings=(), domains=None):
    return DiagnosticCollector().collect(
        findings=findings,
        sources=SOURCES,
        domains=COMPLETE if domains is None else domains,
    )


class ValidResponseTest(unittest.TestCase):
    def test_empty_result_passes_the_contract(self):
        raw = serialize_result(result(), DiagnosticLimits())

        self.assertEqual(validate_response(raw, BUDGET), ())

    def test_result_with_findings_passes_the_contract(self):
        raw = serialize_result(
            result((finding(1), finding(2))), DiagnosticLimits(),
        )

        self.assertEqual(validate_response(raw, BUDGET), ())

    def test_payload_is_compact_and_sorted(self):
        raw = serialize_result(result((finding(1),)), DiagnosticLimits())
        payload = json.loads(raw)

        self.assertEqual(list(payload), sorted(payload))
        self.assertNotIn("\n", raw)
        self.assertNotIn(", ", raw)

    def test_payload_has_every_required_field(self):
        payload = json.loads(
            serialize_result(result(), DiagnosticLimits())
        )

        for name in REQUIRED_FIELDS:
            self.assertIn(name, payload)

        for name in MANDATORY_FLAGS:
            self.assertIs(payload[name], False)

    def test_payload_never_contains_sql_text(self):
        raw = serialize_result(
            result((finding(1),)), DiagnosticLimits(),
        )

        self.assertNotIn("DELETE FROM", raw)
        self.assertNotIn("SELECT", raw)

    def test_no_non_finite_values(self):
        raw = serialize_result(
            result((finding(1),)), DiagnosticLimits(),
        )

        self.assertNotIn("NaN", raw)
        self.assertNotIn("Infinity", raw)


class ViolationTest(unittest.TestCase):
    def _payload(self):
        return json.loads(
            serialize_result(result((finding(1),)), DiagnosticLimits())
        )

    def _violations(self, mutate):
        payload = self._payload()
        mutate(payload)
        return validate_response(encode(payload).decode("utf-8"), BUDGET)

    def test_wrong_schema_version(self):
        reasons = self._violations(
            lambda payload: payload.update({"schema_version": "2.0"})
        )

        self.assertIn("invalid_schema_version", reasons)

    def test_wrong_engine(self):
        reasons = self._violations(
            lambda payload: payload.update({"engine": "other"})
        )

        self.assertIn("invalid_engine", reasons)

    def test_true_verification_flag(self):
        reasons = self._violations(
            lambda payload: payload.update({"sql_executed": True})
        )

        self.assertIn("invalid_verification_claim", reasons)

    def test_upper_bound_claim(self):
        reasons = self._violations(
            lambda payload: payload.update({
                "highest_observed_severity_is_upper_bound": True,
            })
        )

        self.assertIn("upper_bound_claim", reasons)

    def test_summary_findings_mismatch(self):
        reasons = self._violations(
            lambda payload: payload["summary"].update({"findings": 99})
        )

        self.assertIn("inconsistent_summary_findings", reasons)

    def test_severity_count_mismatch(self):
        reasons = self._violations(
            lambda payload: payload["summary"].update({"high": 9})
        )

        self.assertIn("inconsistent_summary_findings", reasons)

    def test_missing_coverage_domain(self):
        reasons = self._violations(
            lambda payload: payload["coverage"].pop()
        )

        self.assertIn("incomplete_coverage_domains", reasons)

    def test_conflicting_coverage_state(self):
        def mutate(payload):
            for entry in payload["coverage"]:
                if entry["state"] == "COMPLETE_WITHIN_MODEL":
                    entry["reasons"] = ["unexpected"]
                    break

        self.assertIn(
            "conflicting_coverage_state", self._violations(mutate),
        )

    def test_incomplete_coverage_without_a_reason(self):
        def mutate(payload):
            for entry in payload["coverage"]:
                entry["state"] = "PARTIAL"
                entry["reasons"] = []
                break

        self.assertIn(
            "incomplete_coverage_without_reason", self._violations(mutate),
        )

    def test_unknown_rule(self):
        reasons = self._violations(
            lambda payload: payload["findings"][0].update({
                "rule_id": "PREFLIGHT-NOT-A-RULE-999",
            })
        )

        self.assertIn("unknown_rule", reasons)

    def test_missing_evidence(self):
        reasons = self._violations(
            lambda payload: payload["findings"][0].update({"evidence": []})
        )

        self.assertIn("missing_evidence", reasons)

    def test_invalid_evidence_location(self):
        def mutate(payload):
            payload["findings"][0]["evidence"][0]["line"] = 0

        self.assertIn("invalid_evidence", self._violations(mutate))

    def test_invalid_evidence_origin_core(self):
        def mutate(payload):
            payload["findings"][0]["evidence"][0]["origin_core"] = "nope"

        self.assertIn("invalid_evidence", self._violations(mutate))

    def test_unfounded_critical(self):
        def mutate(payload):
            entry = payload["findings"][0]
            entry["severity"] = "CRITICAL"
            payload["summary"]["critical"] = 1
            payload["summary"]["high"] = 0
            payload["highest_observed_severity"] = "CRITICAL"

        self.assertIn(
            "unfounded_critical_severity", self._violations(mutate),
        )

    def test_duplicate_json_keys_are_rejected(self):
        raw = '{"a":1,"a":2}'

        self.assertIn("invalid_json", validate_response(raw, BUDGET))

    def test_non_finite_json_is_rejected(self):
        raw = '{"a": NaN}'

        self.assertIn("invalid_json", validate_response(raw, BUDGET))

    def test_oversized_response_is_rejected(self):
        raw = serialize_result(result(), DiagnosticLimits())

        self.assertIn(
            "response_bytes_exceeded", validate_response(raw, 10),
        )

    def test_non_text_response_is_rejected(self):
        self.assertEqual(
            validate_response(b"{}", BUDGET), ("response_not_text",),
        )


class TruncationTest(unittest.TestCase):
    def _many(self, count):
        return tuple(finding(index) for index in range(count))

    def test_omission_is_explicit_and_keeps_the_contract(self):
        limits = DiagnosticLimits(max_response_bytes=4000)

        result_ = result(self._many(40))
        raw = serialize_result(result_, limits)

        self.assertLessEqual(len(raw.encode("utf-8")), 4000)
        self.assertEqual(validate_response(raw, 4000), ())

        payload = json.loads(raw)

        self.assertTrue(
            payload["resource_usage"]["findings_omitted"] > 0
        )
        self.assertEqual(payload["status"], "partial")
        self.assertIn(
            "response_truncated_to_fit_byte_budget", payload["limitations"],
        )

        serialization = next(
            entry for entry in payload["coverage"]
            if entry["domain"] == "serialization"
        )

        self.assertEqual(serialization["state"], "PARTIAL")

    def test_counts_stay_consistent_when_truncated(self):
        limits = DiagnosticLimits(max_response_bytes=4000)
        raw = serialize_result(result(self._many(40)), limits)
        payload = json.loads(raw)

        self.assertEqual(
            payload["summary"]["findings"], len(payload["findings"]),
        )

    def test_minimal_response_that_cannot_fit_raises(self):
        with self.assertRaises(DiagnosticResponseLimitError):
            serialize_result(
                result(self._many(3)),
                DiagnosticLimits(max_response_bytes=200),
            )

    def test_findings_limit_is_reported(self):
        collected = DiagnosticCollector(
            DiagnosticLimits(max_findings=5)
        ).collect(
            findings=self._many(9),
            sources=(),
            domains=COMPLETE,
        )

        self.assertEqual(len(collected.findings), 5)

        state = collected.coverage_state("diagnostics")

        self.assertNotEqual(state, DiagnosticState.COMPLETE_WITHIN_MODEL)

    def test_serializer_truncates_without_losing_the_envelope(self):
        limits = DiagnosticLimits(max_response_bytes=12000)
        raw = serialize_result(result(self._many(60)), limits)

        self.assertLessEqual(len(raw.encode("utf-8")), 12000)
        self.assertEqual(validate_response(raw, 12000), ())


class LimitValidationTest(unittest.TestCase):
    def test_negative_limit_is_rejected(self):
        with self.assertRaises(RiskV2Error):
            DiagnosticLimits(max_findings=-1)

    def test_core_count_bounds(self):
        with self.assertRaises(RiskV2Error):
            DiagnosticLimits(max_cores=0)

        with self.assertRaises(RiskV2Error):
            DiagnosticLimits(max_cores=9)

    def test_response_limit_must_be_an_integer(self):
        with self.assertRaises(RiskV2Error):
            DiagnosticLimits(max_response_bytes="200000")

    def test_zero_budget_is_accepted_and_reported(self):
        with self.assertRaises(DiagnosticResponseLimitError):
            serialize_result(
                result(), DiagnosticLimits(max_response_bytes=0),
            )


if __name__ == "__main__":
    unittest.main()
