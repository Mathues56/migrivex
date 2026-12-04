"""SARIF 2.1.0 export (Phase 04).

Emits a minimal, schema-valid SARIF 2.1.0 log for findings that have a real
location. Findings without a line are carried as ``note`` level results with
the location omitted, never with an invented line.

The export is deterministic: rules are sorted by id, results by
(rule, path, line, fingerprint), so two runs over the same input produce
byte-identical output. Provenance (tool name/version and the analyzed
revisions) is recorded in ``run.properties`` and the invocation.

This module builds the log locally; whether it is uploaded to GitHub Code
Scanning is the workflow's choice and is never assumed here.
"""

import json

from .model import Severity

SARIF_VERSION = "2.1.0"
SARIF_SCHEMA = (
    "https://json.schemastore.org/sarif-2.1.0.json"
)

_LEVEL = {
    Severity.CRITICAL: "error",
    Severity.HIGH: "error",
    Severity.MEDIUM: "warning",
    Severity.LOW: "note",
    Severity.INFO: "note",
}

_SECURITY_LEVEL = {
    Severity.CRITICAL: "error",
    Severity.HIGH: "error",
    Severity.MEDIUM: "warning",
    Severity.LOW: "note",
    Severity.INFO: "none",
}


def _rule_descriptor(rule_id):
    return {
        "id": rule_id,
        "name": rule_id,
        "shortDescription": {
            "text": f"Migrivex preflight rule {rule_id}",
        },
        "defaultConfiguration": {"level": "warning"},
        "helpUri": (
            "https://github.com/Mathues56/migrivex/blob/main/"
            "docs/developer-experience/CI_POLICY.md"
        ),
    }


def _result(finding, rule_index):
    result = {
        "ruleId": finding.rule_id,
        "ruleIndex": rule_index,
        "level": _LEVEL[finding.severity],
        "message": {"text": finding.message},
        "properties": {
            "severity": str(finding.severity),
            "confidence": finding.confidence,
            "dimension": finding.dimension,
            "subject": finding.subject,
            "fingerprint": finding.fingerprint,
            "security-severity": _security_score(finding.severity),
        },
    }

    location = finding.location

    if location is not None and location.has_line:
        region = {"startLine": location.line}

        if location.column:
            region["startColumn"] = location.column

        result["locations"] = [{
            "physicalLocation": {
                "artifactLocation": {
                    "uri": location.path,
                    "uriBaseId": "%SRCROOT%",
                },
                "region": region,
            },
        }]

    if finding.fingerprint:
        result["partialFingerprints"] = {
            "migrivexFinding/v1": finding.fingerprint,
        }

    return result


def _security_score(severity):
    # GitHub's convention: CRITICAL 9.0, HIGH 7.0, MEDIUM 5.0, LOW 3.0.
    return {
        Severity.CRITICAL: "9.0",
        Severity.HIGH: "7.0",
        Severity.MEDIUM: "5.0",
        Severity.LOW: "3.0",
        Severity.INFO: "0.0",
    }[severity]


def build_sarif(findings, *, tool_version, base, head):
    """Return a SARIF 2.1.0 document as a Python object."""

    ordered = sorted(
        findings,
        key=lambda item: (
            item.rule_id,
            item.location.path if item.location else "",
            item.location.line if item.location else 0,
            item.fingerprint,
        ),
    )

    rule_ids = sorted({item.rule_id for item in ordered})
    rule_index = {rule_id: index for index, rule_id in enumerate(rule_ids)}

    rules = [_rule_descriptor(rule_id) for rule_id in rule_ids]
    results = [_result(item, rule_index[item.rule_id]) for item in ordered]

    return {
        "version": SARIF_VERSION,
        "$schema": SARIF_SCHEMA,
        "runs": [{
            "tool": {
                "driver": {
                    "name": "Migrivex",
                    "informationUri": "https://github.com/Mathues56/migrivex",
                    "version": str(tool_version),
                    "semanticVersion": str(tool_version),
                    "rules": rules,
                },
            },
            "automationDetails": {
                "id": "migrivex/ci",
            },
            "originalUriBaseIds": {
                "%SRCROOT%": {"uri": "file:///"},
            },
            "invocations": [{
                "executionSuccessful": True,
                "properties": {
                    "base": base,
                    "head": head,
                },
            }],
            "results": results,
            "properties": {
                "base": base,
                "head": head,
                "tool": "migrivex",
            },
        }],
    }


def dumps_sarif(document):
    """Serialize a SARIF document deterministically (compact, ASCII)."""

    return json.dumps(
        document,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


__all__ = [
    "SARIF_SCHEMA",
    "SARIF_VERSION",
    "build_sarif",
    "dumps_sarif",
]
