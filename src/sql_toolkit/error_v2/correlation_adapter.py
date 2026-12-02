"""Correlation adapters (Engine 06, Core 04).

These functions read facts out of the reports the earlier engines produce,
without importing those engines at module import time beyond what is already
present in the package. Every adapter is optional: a missing report is
reported as not supplied, never fabricated.

The adapters here do not call the engines. A caller that has a
`RelevanceReport`, a `DependencyGraph`, a Security V2 result or a Preflight V2
result passes it in; the adapter reads it.
"""

from .correlation_model import (
    CorrelationFact,
    CorrelationSource,
    CorrelationStatus,
    CorrelationTarget,
)
from .limits import ErrorV2Error


def target_from_identity(identity):
    """Build a target from a reported identity (``.kind``/``.name`` fields)."""

    kind = getattr(identity, "kind", None)
    name = getattr(identity, "name", None)

    if not isinstance(name, str) or not name:
        raise ErrorV2Error("Identity name required")

    return CorrelationTarget(
        text=_qualified(identity),
        kind=kind if isinstance(kind, str) else None,
        schema=_optional(getattr(identity, "schema", None)),
        name=name,
        subobject=_optional(getattr(identity, "subobject", None)),
        generation=_optional_int(getattr(identity, "generation", None)),
        quoted=bool(getattr(identity, "quoted", False)),
    )


def target_from_text(text):
    """Build a target from a message identity, splitting a qualified name.

    The split is structural (one dot), not a schema assumption: an unqualified
    name keeps ``schema=None``.
    """

    if not isinstance(text, str) or not text:
        raise ErrorV2Error("Target text required")

    if "." in text:
        schema, name = text.rsplit(".", 1)

        return CorrelationTarget(
            text=text, schema=schema or None, name=name or None,
        )

    return CorrelationTarget(text=text, name=text)


def _optional(value):
    return value if isinstance(value, str) and value else None


def _optional_int(value):
    return value if type(value) is int and value >= 1 else None


def _qualified(identity):
    parts = [
        getattr(identity, "schema", None),
        getattr(identity, "name", None),
    ]

    subobject = getattr(identity, "subobject", None)

    if subobject is not None:
        parts.append(subobject)

    return ".".join(part for part in parts if part) or str(
        getattr(identity, "name", "")
    )


def ast_facts(report, target):
    """Read AST V2 object records matching ``target``.

    ``report`` is the dict returned by ``postgres_ast.extract``. A match is by
    exact kind and qualified name; a partial name is ``PARTIAL_MATCH``.
    """

    if not isinstance(report, dict):
        return ()

    objects = report.get("objects") or ()

    facts = []

    for item in objects:
        if not isinstance(item, dict):
            continue

        name = item.get("name")
        kind = item.get("kind")

        if not isinstance(name, str):
            continue

        if _name_matches(target, name):
            facts.append(CorrelationFact(
                source=CorrelationSource.AST,
                statement=f"{kind}:{name}",
                detail=f"declared at {item.get('file', '?')}:"
                       f"{item.get('line', '?')}",
                reference=(
                    item.get("file"), item.get("line"), item.get("column"),
                )
                if isinstance(item.get("file"), str)
                else None,
            ))

    return tuple(facts)


def graph_facts(graph, target):
    """Read Motor 02 edges incident to the target's node."""

    if graph is None:
        return ()

    facts = []

    for node in graph.sorted_nodes():
        label = node.label() if hasattr(node, "label") else str(node)

        if not _label_matches(target, label):
            continue

        for direction in ("forward", "reverse"):
            adjacency = graph.adjacency(node, direction)

            for neighbour in sorted(adjacency, key=lambda n: n.sort_key()):
                facts.append(CorrelationFact(
                    source=CorrelationSource.GRAPH,
                    statement=(
                        f"{direction} {label} -> "
                        f"{neighbour.label()}"
                    ),
                    detail=f"{len(adjacency[neighbour])} edge(s)",
                ))

    return tuple(facts)


def security_facts(report, target):
    """Read a Security V2 payload for declarations about ``target``."""

    if report is None:
        return ()

    facts = []

    findings = _as_list(report, "findings")

    for finding in findings:
        if not isinstance(finding, dict):
            continue

        subject = finding.get("target") or finding.get("object") or ""

        if isinstance(subject, str) and _label_matches(target, subject):
            facts.append(CorrelationFact(
                source=CorrelationSource.SECURITY,
                statement=str(finding.get("title") or finding.get("rule")
                              or "security_finding"),
                detail=str(finding.get("detail") or ""),
            ))

    return tuple(facts)


def preflight_facts(report, target):
    """Read a Preflight V2 payload for findings about ``target``."""

    if report is None:
        return ()

    facts = []

    findings = _as_list(report, "findings")

    for finding in findings:
        if not isinstance(finding, dict):
            continue

        subject = finding.get("target") or finding.get("object") or ""

        if isinstance(subject, str) and _label_matches(target, subject):
            facts.append(CorrelationFact(
                source=CorrelationSource.PREFLIGHT,
                statement=str(finding.get("rule") or "preflight_finding"),
                detail=str(finding.get("message") or ""),
            ))

    return tuple(facts)


def context_facts(report, target):
    """Read a Context Optimizer V3 result for sections mentioning target."""

    if report is None:
        return ()

    facts = []

    for section in getattr(report, "sections", ()):
        for item in getattr(section, "items", ()):
            if isinstance(item, str) and _text_mentions(target, item):
                facts.append(CorrelationFact(
                    source=CorrelationSource.CONTEXT,
                    statement=f"{section.kind}:{item[:120]}",
                    detail="",
                ))

    return tuple(facts)


def match_status(target, facts):
    """Derive the status from the facts that matched."""

    if not facts:
        return CorrelationStatus.UNRESOLVED, "no_fact_matches_target"

    identities = {fact.statement for fact in facts}

    if len(identities) > 1:
        return CorrelationStatus.AMBIGUOUS, "multiple_facts_match"

    return CorrelationStatus.EXACT_MATCH, "fact_matches_target"


# -- name matching -------------------------------------------------------

def _name_matches(target, name):
    if target.schema:
        return name == target.qualified() or name == target.name

    return name.split(".")[-1] == target.name


def _label_matches(target, label):
    bare = label.split(":")[-1]

    if target.schema:
        return bare.endswith(target.qualified()) or bare == target.qualified()

    return bare.split(".")[-1] == target.name


def _text_mentions(target, text):
    if target.schema:
        return target.qualified() in text

    return target.name in text


def _as_list(report, name):
    value = (
        report.get(name) if isinstance(report, dict)
        else getattr(report, name, None)
    )

    return value if isinstance(value, (list, tuple)) else ()


__all__ = [
    "ast_facts",
    "context_facts",
    "graph_facts",
    "match_status",
    "preflight_facts",
    "security_facts",
    "target_from_identity",
    "target_from_text",
]
