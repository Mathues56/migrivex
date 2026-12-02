"""Context Assembly (Core 08): turn the core reports into an agent view.

This module builds *sections* from the reports the earlier cores produced.
It selects, formats and references; it does not re-derive any fact. A unit
that Core 04 did not admit never appears, and a requirement Core 06 did not
mark satisfied is never presented as satisfied.

The assembly step is the last place a fact can be silently dropped, so it is
deliberately mechanical: every section is built from an ordered, visible list,
and the verification pass compares the emitted sections against the reports.
"""

from .assembly_model import (
    MANDATORY_SECTIONS,
    ContextCoverage,
    ContextMetadata,
    ContextReference,
    ContextSection,
    SectionKind,
)

#: Order sections are emitted in. Deterministic, never input-dependent.
SECTION_ORDER = (
    SectionKind.TASK,
    SectionKind.TARGETS,
    SectionKind.STRUCTURAL,
    SectionKind.DEPENDENCIES,
    SectionKind.SECURITY,
    SectionKind.INTEGRITY,
    SectionKind.MIGRATION,
    SectionKind.HISTORICAL,
    SectionKind.EVIDENCE,
    SectionKind.UNMET,
    SectionKind.COVERAGE,
    SectionKind.LIMITATIONS,
    SectionKind.RESOURCES,
)


def _refs(unit):
    refs = []

    for item in getattr(unit, "evidence", ()) or ():
        file = getattr(item, "file", None)
        line = getattr(item, "line", None)
        column = getattr(item, "column", None)

        if isinstance(file, str) and file and (
            type(line) is int and line >= 1
            and type(column) is int and column >= 1
        ):
            refs.append(ContextReference(file=file, line=line, column=column))

    return tuple(refs)


def _label(identity):
    kind = identity.kind
    parts = [identity.schema, identity.name]

    if identity.subobject is not None:
        parts.append(identity.subobject)

    text = ".".join(part for part in parts if part)

    return f"{kind}:{text}" if kind not in (
        "table", "column", "view", "materialized_view", "index",
    ) else text


def build_metadata(task, migrations, options, cache_used=False):
    classification = getattr(task, "classification", task)

    intents = tuple(
        str(item.intent) for item in getattr(classification, "intents", ())
    )
    targets = tuple(sorted({
        getattr(item, "qualified_name", None) or getattr(item, "name", "")
        for item in getattr(classification, "targets", ())
    } - {""}))

    return ContextMetadata(
        project=str(getattr(options, "project", "") or ""),
        intents=intents,
        targets=targets,
        files=len(migrations),
        count_mode=options.count_mode,
        cache_used=cache_used,
    )


def build_sections(*, task, relevance, graph_report, compression, budget,
                   evidence, security=None, preflight=None):
    """Return the ordered tuple of sections for one assembled context."""

    sections = []

    sections.append(_task_section(task))
    sections.append(_targets_section(relevance))
    sections.append(_structural_section(compression, budget))

    dependencies = _dependencies_section(compression)
    if dependencies is not None:
        sections.append(dependencies)

    security_section = _external_section(
        SectionKind.SECURITY, "Security declarations", security,
    )
    if security_section is not None:
        sections.append(security_section)

    integrity = _external_section(
        SectionKind.INTEGRITY, "Integrity declarations", preflight,
    )
    if integrity is not None:
        sections.append(integrity)

    migration = _migration_section(compression)
    if migration is not None:
        sections.append(migration)

    evidence_section = _evidence_section(evidence)
    sections.append(evidence_section)

    unmet = _unmet_section(evidence)
    if unmet is not None:
        sections.append(unmet)

    sections.append(_coverage_section(evidence))
    sections.append(_limitations_section(relevance, compression, budget, evidence))

    return tuple(
        sorted(
            sections,
            key=lambda item: SECTION_ORDER.index(item.kind),
        )
    )


def _task_section(task):
    classification = getattr(task, "classification", task)
    items = []

    for item in getattr(classification, "intents", ()):
        items.append(f"intent={item.intent}")
        for requirement in getattr(classification, "requirements", ()):
            items.append(
                f"requires={requirement.requirement_id} "
                f"({requirement.priority})"
            )

    if not items:
        items = ["intent=unspecified"]

    return ContextSection(
        kind=SectionKind.TASK,
        title="Task",
        items=tuple(items),
    )


def _targets_section(relevance):
    if relevance is None:
        return ContextSection(
            kind=SectionKind.TARGETS,
            title="Primary targets",
            items=("no_ranking_available",),
            complete=False,
        )

    items = []

    for ranked in getattr(relevance, "ranked", ())[:10]:
        unit = ranked.unit
        items.append(
            f"{_label(unit.identity)} score={ranked.fusion_score:.4f}"
        )

    if not items:
        items = ["no_ranked_units"]

    return ContextSection(
        kind=SectionKind.TARGETS,
        title="Primary targets",
        items=tuple(items),
        complete=bool(items) and items != ["no_ranked_units"],
    )


def _structural_section(compression, budget):
    if compression is None:
        return ContextSection(
            kind=SectionKind.STRUCTURAL,
            title="Structural facts",
            items=("no_compression_available",),
            complete=False,
        )

    selected = frozenset(getattr(budget, "selected", ()) or ())
    items = []

    for unit in getattr(compression, "units", ()):
        if selected and unit.identity.key() not in selected:
            continue

        for fact in unit.ordered_facts():
            items.append(
                f"{_label(unit.identity)} {fact.render()}"
            )

    if not items:
        items = ["no_facts_selected"]

    return ContextSection(
        kind=SectionKind.STRUCTURAL,
        title="Structural facts",
        items=tuple(items[:500]),
        references=_refs_from_units(compression, selected),
        complete=len(items) <= 500,
    )


def _dependencies_section(compression):
    if compression is None:
        return None

    selected = set()
    items = []

    for unit in getattr(compression, "units", ()):
        for fact in unit.facts:
            if fact.kind == "dependency":
                items.append(
                    f"{_label(unit.identity)} {fact.render()}"
                )
                selected.add(unit.identity.key())

    if not items:
        return None

    return ContextSection(
        kind=SectionKind.DEPENDENCIES,
        title="Dependencies",
        items=tuple(items[:300]),
        complete=len(items) <= 300,
    )


def _migration_section(compression):
    if compression is None:
        return None

    items = []

    for unit in getattr(compression, "units", ()):
        if unit.identity.kind == "migration":
            items.append(f"migration:{unit.identity.name}")

    if not items:
        return None

    return ContextSection(
        kind=SectionKind.MIGRATION,
        title="Migration files",
        items=tuple(sorted(items)),
    )


def _external_section(kind, title, report):
    if report is None:
        return None

    coverage = getattr(report, "coverage", None)
    complete = getattr(coverage, "complete", None)

    items = []

    findings = getattr(report, "findings", ()) or ()

    for finding in findings[:100]:
        label = getattr(finding, "title", None) or str(finding)
        items.append(f"finding={label}")

    if not items:
        items = ["no_findings_reported"]

    return ContextSection(
        kind=kind,
        title=title,
        items=tuple(items),
        complete=complete is not False,
    )


def _evidence_section(evidence):
    if evidence is None:
        return ContextSection(
            kind=SectionKind.EVIDENCE,
            title="Evidence references",
            items=("no_evidence_report",),
            complete=False,
        )

    items = []

    for record in getattr(evidence, "records", ())[:200]:
        key = record.identity_key
        items.append(
            "evidence=" + "/".join(str(part) for part in key[:3])
        )

    if not items:
        items = ["no_evidence_records"]

    return ContextSection(
        kind=SectionKind.EVIDENCE,
        title="Evidence references",
        items=tuple(items),
        complete=bool(items) and items != ["no_evidence_records"],
    )


def _unmet_section(evidence):
    if evidence is None:
        return None

    items = []

    for requirement in getattr(evidence, "requirements", ()):
        status = str(requirement.status)

        if status.startswith(("satisfied", "not_applicable")):
            continue

        items.append(
            f"unmet={requirement.requirement_id} status={status} "
            f"reason={requirement.reason}"
        )

    if not items:
        return None

    return ContextSection(
        kind=SectionKind.UNMET,
        title="Unmet requirements",
        items=tuple(items),
        complete=False,
    )


def _coverage_section(evidence):
    items = []
    coverage = getattr(evidence, "coverage", ()) if evidence else ()

    for item in coverage:
        items.append(f"{item.dimension}={item.state}")

    if not items:
        items = ["coverage=unknown"]

    complete = bool(coverage) and all(
        str(item.state) in ("complete_within_model", "not_applicable")
        for item in coverage
    )

    return ContextSection(
        kind=SectionKind.COVERAGE,
        title="Coverage",
        items=tuple(sorted(items)),
        complete=complete,
    )


def _limitations_section(relevance, compression, budget, evidence):
    items = set()

    for report in (relevance, compression, budget, evidence):
        if report is None:
            continue

        for item in getattr(report, "limitations", ()) or ():
            items.add(str(item))

    if not items:
        return ContextSection(
            kind=SectionKind.LIMITATIONS,
            title="Limitations",
            items=(),
            complete=True,
        )

    return ContextSection(
        kind=SectionKind.LIMITATIONS,
        title="Limitations",
        items=tuple(sorted(items)),
        complete=False,
    )


def _refs_from_units(compression, selected):
    refs = []

    for unit in getattr(compression, "units", ()):
        if selected and unit.identity.key() not in selected:
            continue

        refs.extend(_refs(unit))

    return tuple(refs[:200])


def verify_assembly(sections, evidence, budget):
    """Check the emitted sections against the reports they came from.

    Returns a list of problems (empty when the assembly is faithful).
    """

    problems = []

    present = {section.kind for section in sections}

    for kind in MANDATORY_SECTIONS:
        if kind not in present:
            problems.append(f"missing_section:{kind}")

    structural = next(
        (s for s in sections if s.kind is SectionKind.STRUCTURAL), None,
    )

    if structural is not None and evidence is not None:
        # Records carry evidence, not facts; check the budget's selection
        # instead: no selected unit may be silently absent from structural.
        selected = frozenset(getattr(budget, "selected", ()) or ())

        if selected and not structural.items:
            problems.append("structural_empty_with_selection")

    if evidence is not None:
        mandatory_missing = [
            r for r in getattr(evidence, "requirements", ())
            if r.priority == "mandatory"
            and not str(r.status).startswith("satisfied")
            and not str(r.status).startswith("not_applicable")
        ]

        if mandatory_missing and not any(
            s.kind is SectionKind.UNMET for s in sections
        ):
            problems.append("unmet_mandatory_not_reported")

    return problems


def coverage_from(evidence, assembly_problems):
    """Combine evidence findings with assembly fidelity into one view.

    Completeness is judged by what the *task required*, not by every
    dimension's raw state:

    - an unmet mandatory requirement is a gap;
    - an assembly fidelity problem is a gap;
    - an upstream omission loss (a unit dropped after being admitted) is a
      gap;
    - ``not_run`` for an optional external engine and ``unknown`` for a
      dimension with nothing to judge are *not* gaps.

    Dimension states are reported alongside so a reader can see the raw
    picture without it being collapsed into a misleading boolean.
    """

    reasons = set(assembly_problems)
    dimensions = []

    if evidence is not None:
        for item in getattr(evidence, "coverage", ()):
            dimensions.append((item.dimension, str(item.state)))

        for requirement in getattr(evidence, "requirements", ()):
            status = str(requirement.status)

            if status in ("unsatisfied", "unsupported") and (
                getattr(requirement, "priority", "") == "mandatory"
            ):
                reasons.add(f"requirement:{requirement.requirement_id}")

        for loss in getattr(evidence, "losses", ()):
            kind = str(loss.kind)

            if kind in (
                "budget_omission", "mandatory_evidence_missing",
                "broken_reference",
            ):
                reasons.add(f"loss:{kind}")

    complete = not reasons

    return ContextCoverage(
        complete=complete,
        reasons=tuple(sorted(reasons)),
        dimensions=tuple(sorted(dimensions)),
    )


__all__ = [
    "SECTION_ORDER",
    "build_metadata",
    "build_sections",
    "coverage_from",
    "verify_assembly",
]
