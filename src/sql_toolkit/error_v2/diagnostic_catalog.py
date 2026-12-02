"""Diagnostic assembly ordering data (Engine 06, Core 07).

Ordering is data, not heuristics: a hypothesis's position is determined by how
strongly its own cited evidence supports it, never by a percentage or an
arbitrary score. Comparing two hypotheses with the same support level uses
their condition, identity and id, in that order, so the output is stable.

No value here expresses confidence. ``STATE_RANK`` orders states by how much
the *engine* could establish, not by how likely a cause is.
"""

#: Lower rank is surfaced earlier. Contradicted hypotheses are kept, not
#: dropped: a reader needs to see what was ruled out and why.
STATE_RANK = {
    "supported_by_static_evidence": 0,
    "consistent_with_reported_error": 1,
    "inferred": 2,
    "unknown": 3,
    "contradicted_by_available_evidence": 4,
}

#: Recommendation status ordering: investigation before conditional advice,
#: and anything that asks for confirmation before anything destructive.
STATUS_RANK = {
    "verify_declaration": 0,
    "verify_input": 1,
    "verify_runtime_state": 2,
    "verify_dependency": 3,
    "verify_configuration": 4,
    "review_required": 5,
    "conditional_recommendation": 6,
    "insufficient_evidence": 7,
    "unsupported": 8,
}

#: Human-facing section titles, in assembled order. The kinds are the
#: contract; the titles are presentation only.
SECTION_TITLES = {
    "reported_condition": "Reported condition",
    "classification": "SQLSTATE classification",
    "identity": "Structural identity",
    "hypotheses": "Hypotheses",
    "evidence": "Evidence",
    "contradictions": "Contradictions",
    "recommendations": "Recommendations",
    "required_information": "Required information",
    "coverage": "Coverage",
    "limitations": "Limitations",
}

#: The concrete next step a recommendation asks for. A recommendation never
#: says "apply this"; it says what to verify first.
NEXT_CHECK = {
    "verify_declaration": "compare_declaration_with_reported_identity",
    "verify_input": "inspect_submitted_value",
    "verify_runtime_state": "inspect_runtime_session_state",
    "verify_dependency": "enumerate_declared_dependencies",
    "verify_configuration": "inspect_declared_configuration",
    "review_required": "review_before_acting",
    "conditional_recommendation": "confirm_condition_before_acting",
    "insufficient_evidence": "gather_missing_evidence",
    "unsupported": "no_static_next_step",
}


def hypothesis_key(hypothesis):
    """Deterministic sort key for a diagnostic hypothesis.

    Ordering does not use a confidence number. The state rank comes first so
    evidence-backed hypotheses appear before inferred ones and contradicted
    ones appear last but are never removed.
    """

    return (
        STATE_RANK.get(hypothesis.state, 99),
        hypothesis.category,
        hypothesis.object_ref or "",
        hypothesis.rule,
        hypothesis.hypothesis_id,
    )


def recommendation_key(recommendation):
    """Deterministic sort key for a diagnostic recommendation.

    Destructive recommendations always sort last, regardless of status, so a
    reader meets the safe advice first.
    """

    return (
        1 if recommendation.destructive else 0,
        STATUS_RANK.get(recommendation.status, 99),
        recommendation.rule,
        recommendation.recommendation_id,
    )


__all__ = [
    "NEXT_CHECK",
    "SECTION_TITLES",
    "STATE_RANK",
    "STATUS_RANK",
    "hypothesis_key",
    "recommendation_key",
]
