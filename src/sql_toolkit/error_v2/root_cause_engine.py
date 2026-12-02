"""Root Cause Analysis (Engine 06, Core 03).

Produces bounded hypotheses from the SQLSTATE and any evidence the caller
provides (previous reports, declared facts). It does not run the other
engines, contact a database, or invent evidence.

When no evidence is provided for a code, the hypothesis is reported at
``INFERRED`` - a possibility, not a finding. When provided facts contradict a
hypothesis, it becomes ``CONTRADICTED_BY_AVAILABLE_EVIDENCE`` rather than
being dropped silently.

Contradiction is scoped to the model: a table declared in the admitted
history contradicts the hypothesis "not declared here". It does **not**
refute the condition the server reported, and it does **not** prove the
object exists in the live database. The reported SQLSTATE and the declared
history are different layers of truth.
"""

import re

from .root_cause_catalog import rules_for
from .root_cause_model import (
    HypothesisState,
    RootCauseCoverage,
    RootCauseEvidence,
    RootCauseHypothesis,
    RootCauseLimits,
    RootCauseReport,
)

#: Quoted identifier, preserving embedded quotes; or a bare qualified name.
_BARE_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")

#: Identity words for the object names this core recognizes.
_OBJECT_WORDS = (
    "relation", "table", "column", "function", "schema", "constraint",
    "index", "role", "type", "view",
)


def extract_identities(message):
    """Extract candidate object names from a message, preserving quoting.

    Returns ``(identities, kinds)`` where each identity is the literal token
    as written. Quoted identifiers keep their inner text; a qualified name
    stays whole (``public.orders``). Nothing is normalized away.
    """

    if not isinstance(message, str) or not message:
        return (), ()

    identities = []
    seen = set()

    # Adjacent quoted parts ("public"."orders") form one qualified identity.
    for match in re.finditer(
        r'"((?:[^"]|"")+)"(?:\s*\.\s*"((?:[^"]|"")+)")?', message
    ):
        head = match.group(1).replace('""', '"')
        tail = match.group(2)

        if tail is not None:
            text = head + "." + tail.replace('""', '"')
        else:
            text = head

        if text and text not in seen:
            seen.add(text)
            identities.append(text)

    # A fully unquoted qualified name like public.orders.
    for match in re.finditer(
        r"\b([A-Za-z_][A-Za-z0-9_$]*(?:\.[A-Za-z_][A-Za-z0-9_$]*)+)\b",
        message,
    ):
        text = match.group(1)

        if text not in seen and not any(part in text for part in ("?",)):
            seen.add(text)
            identities.append(text)

    kinds = []

    for word in _OBJECT_WORDS:
        if re.search(rf"\b{word}\b", message, re.IGNORECASE):
            kinds.append(word)

    return tuple(identities), tuple(kinds)


def _hypothesis_id(rule, index):
    return f"{rule.rule_id}#{index}"


class RootCauseEngine:
    """Build bounded hypotheses for a classified SQLSTATE."""

    def __init__(self, limits=None):
        self.limits = limits if limits is not None else RootCauseLimits()

        if not isinstance(self.limits, RootCauseLimits):
            raise TypeError("RootCauseLimits required")

    def analyze(self, sqlstate, *, message=None, facts=None, limits=None):
        """Return a :class:`RootCauseReport`.

        ``sqlstate`` is the resolved condition code (or ``None``).
        ``message`` is the parsed error message, used only for identity
        extraction — never for activation.
        ``facts`` is an optional mapping of evidence the caller already has:
        ``{"schema.orders": {"declared": True, "generation": 2, ...}}``.
        """

        if limits is not None and not isinstance(limits, RootCauseLimits):
            raise TypeError("RootCauseLimits required")

        effective = self.limits if limits is None else limits

        if sqlstate is None:
            return RootCauseReport(
                sqlstate=None,
                hypotheses=(),
                coverage=RootCauseCoverage(
                    complete=False,
                    reasons=("no_sqlstate",),
                    rules_examined=0,
                    hypotheses_produced=0,
                ),
                limitations=("no_sqlstate_present",),
            )

        rules = rules_for(sqlstate)

        identities, _kinds = extract_identities(message)

        hypotheses = []
        examined = 0

        for index, rule in enumerate(rules):
            if examined >= effective.max_rules:
                break

            examined += 1

            for identity in identities or (None,):
                hypothesis = self._build(rule, identity, facts, index)

                if hypothesis is None:
                    continue

                hypotheses.append(hypothesis)

                if len(hypotheses) >= effective.max_hypotheses:
                    break

            if len(hypotheses) >= effective.max_hypotheses:
                break

        truncated = (
            len(rules) > effective.max_rules
            or len(hypotheses) >= effective.max_hypotheses
        )

        coverage = RootCauseCoverage(
            complete=not truncated and bool(rules),
            reasons=(
                () if not truncated and rules
                else ("no_specialized_rule" if not rules
                      else "hypothesis_limit")
            ),
            rules_examined=examined,
            hypotheses_produced=len(hypotheses),
        )

        limitations = ()

        if not rules:
            limitations = ("no_specialized_root_cause_rule",)

        return RootCauseReport(
            sqlstate=sqlstate,
            hypotheses=tuple(hypotheses),
            coverage=coverage,
            limitations=limitations,
            resources={
                "rules_examined": examined,
                "hypotheses": len(hypotheses),
                "identities": len(identities),
            },
        )

    def _build(self, rule, identity, facts, index):
        evidence = [
            RootCauseEvidence(
                kind="sqlstate",
                detail=f"reported condition {rule.sqlstate} ({rule.signal})",
                source="parser",
                supports=True,
            ),
        ]

        contra = []
        state = HypothesisState.INFERRED

        if identity is not None:
            evidence.append(RootCauseEvidence(
                kind="identity",
                detail=f"object referenced as {identity}",
                source="message",
                supports=True,
            ))

        limitations = list(rule.limitations)

        offered_result = self._fact_for(identity, facts)

        if offered_result is not None:
            offered, exact = offered_result

            state, extra, against = self._evaluate(rule, offered)

            evidence.extend(extra)
            contra.extend(against)

            if not exact:
                limitations.append("fact_matched_by_bare_name")

        if identity is None:
            limitations.append("no_object_identity_in_message")

        return RootCauseHypothesis(
            hypothesis_id=_hypothesis_id(rule, index),
            rule_id=rule.rule_id,
            category=rule.category,
            sqlstate=rule.sqlstate,
            statement=rule.hypothesis,
            state=state,
            evidence=tuple(evidence),
            contra_evidence=tuple(contra),
            limitations=tuple(limitations),
            needs=rule.needs,
            object_ref=identity,
        )

    def _fact_for(self, identity, facts):
        """Return ``(fact_map, matched_exactly)`` for an identity, or None.

        Only an exact qualified key matches. A bare-name fact is accepted
        only when the identity itself is bare, or when that bare name is
        unique in the fact map — otherwise two different schemas could
        silently resolve to the same fact, which is identity by similarity.
        """

        if not isinstance(facts, dict) or identity is None:
            return None

        direct = facts.get(identity)

        if isinstance(direct, dict):
            return direct, True

        # Only fall back to a bare name when it cannot be ambiguous.
        if "." in identity:
            bare = identity.split(".")[-1]
            candidates = [
                key for key in facts
                if isinstance(key, str) and key.split(".")[-1] == bare
            ]

            if len(candidates) == 1 and candidates[0] == bare:
                value = facts.get(bare)

                if isinstance(value, dict):
                    return value, False

            return None

        value = facts.get(identity)

        return (value, True) if isinstance(value, dict) else None

    def _evaluate(self, rule, offered):
        """Return ``(state, evidence, contra)`` from a supplied fact map.

        A supplied fact only affects the rule it directly evidences. A
        declaration does not, for example, make "the table was dropped" more
        likely; that would be inventing causation from a different fact.
        """

        declared = offered.get("declared")
        generation = offered.get("generation")
        dropped = offered.get("dropped")

        evidence = []
        contra = []
        state = HypothesisState.INFERRED

        if declared is True:
            evidence.append(RootCauseEvidence(
                kind="declaration",
                detail="object is declared in the supplied evidence",
                source="facts",
                supports=True,
            ))

            if rule.rule_id in (
                "ERR-STRUCTURAL-TABLE-NOT-DECLARED",
                "ERR-STRUCTURAL-COLUMN-NOT-DECLARED",
            ):
                # A declaration directly contradicts an "undefined" hypothesis.
                state = HypothesisState.CONTRADICTED_BY_AVAILABLE_EVIDENCE
                contra.append(RootCauseEvidence(
                    kind="declaration",
                    detail="object appears declared, contradicting absence",
                    source="facts",
                    supports=False,
                ))

        if declared is False and rule.rule_id in (
            "ERR-STRUCTURAL-TABLE-NOT-DECLARED",
            "ERR-STRUCTURAL-COLUMN-NOT-DECLARED",
        ):
            state = HypothesisState.SUPPORTED_BY_STATIC_EVIDENCE
            evidence.append(RootCauseEvidence(
                kind="declaration",
                detail="object is absent from the supplied evidence",
                source="facts",
                supports=True,
            ))

        if dropped is True and rule.rule_id == "ERR-STRUCTURAL-TABLE-DROPPED":
            state = HypothesisState.SUPPORTED_BY_STATIC_EVIDENCE
            evidence.append(RootCauseEvidence(
                kind="drop",
                detail="object was dropped in the supplied evidence",
                source="facts",
                supports=True,
            ))

        if (
            type(generation) is int
            and rule.rule_id == "ERR-STRUCTURAL-COLUMN-GENERATION"
        ):
            state = HypothesisState.SUPPORTED_BY_STATIC_EVIDENCE
            evidence.append(RootCauseEvidence(
                kind="generation",
                detail=f"object generation {generation} supplied",
                source="facts",
                supports=True,
            ))

        return state, tuple(evidence), tuple(contra)


def analyze_root_cause(sqlstate, **options):
    """Module-level convenience wrapper."""

    limits = options.pop("limits", None)

    return RootCauseEngine(limits).analyze(sqlstate, **options)


__all__ = [
    "RootCauseEngine",
    "analyze_root_cause",
    "extract_identities",
]
