"""Semantic Compression engine (Context Optimizer V3, Core 04).

Pipeline:

    TaskReport (Core 01)
      + RelevanceReport (Core 02, optional)
      + ContextGraphReport (Core 03, optional)
      + declared Preflight state (optional; needed for column types)
        -> admitted units (ranking, then graph expansion)
        -> normalized facts per unit (AST, Motor 02 edges, Preflight state)
        -> cross-engine deduplication by structural identity and fact key
        -> task-aware mode per unit (protection first)
        -> rendering + losses
        -> CompressionReport

What this core does **not** do: it does not select final context, it does not
count tokens, and it does not claim the compact text is equivalent to the SQL
it was derived from. ``compression_applied`` is the only flag it sets.

Facts absent from the engines are recorded as *not available*. They are never
filled by inference and never counted as a loss the compressor caused.
"""

import time

from . import compression_rules, representation_catalog, structural_normalizer
from .compression_model import (
    CompressionCoverage,
    CompressionDecision,
    CompressionLimits,
    CompressionLoss,
    CompressionMode,
    CompressionReport,
    CompressionUnit,
    FactOrigin,
    InformationClass,
)
from .limits import TaskV3Error
from .relevance_model import RelevanceReport


class CompressionEngine:
    """Render examined facts at the narrowest mode that keeps them honest."""

    def __init__(self, limits=None):
        self.limits = CompressionLimits() if limits is None else limits

        if not isinstance(self.limits, CompressionLimits):
            raise TypeError("CompressionLimits required")

    # -- public API -----------------------------------------------------

    def compress(self, task, migrations=None, *, relevance=None,
                 graph_report=None, state=None, mode=None, limits=None):
        """Return a :class:`CompressionReport`.

        ``task`` is a Core 01 :class:`TaskReport`. ``relevance`` and
        ``graph_report`` are optional Core 02/03 outputs; ``state`` is the
        declared Preflight ``SchemaState`` used for column types.
        ``mode`` is an optional ceiling, not an override of protection.
        """

        if limits is not None and not isinstance(limits, CompressionLimits):
            raise TypeError("CompressionLimits required")

        if mode is not None and not isinstance(mode, CompressionMode):
            raise TaskV3Error("CompressionMode required")

        effective = self.limits if limits is None else limits

        classification = getattr(task, "classification", task)

        if classification is None:
            raise TaskV3Error("Task classification required")

        if relevance is not None and not isinstance(
            relevance, RelevanceReport
        ):
            raise TaskV3Error("RelevanceReport required")

        started = time.perf_counter()

        used = _Usage()

        mandatory_ids = compression_rules.mandatory_requirement_ids(
            classification
        )

        units = _admit_units(
            classification, relevance, graph_report, migrations, used,
            effective,
        )

        if not units:
            return _empty_report(classification, used, started)

        # Mandatory units the sources claim, so a unit dropped by a limit is
        # visibly missing rather than silently absent.
        used.mandatory_expected = sum(
            1 for unit in units
            if compression_rules.unit_is_protected(unit, mandatory_ids)
        )

        facts_by_key = _collect_facts(
            units, migrations, relevance, state, used, effective,
        )

        from . import semantic_deduplicator

        merged_entries = semantic_deduplicator.merge_records(
            [(unit, facts_by_key.get(unit.identity_key(), ()))
             for unit in units]
        )

        used.comparisons += max(0, len(units) - len(merged_entries))

        return self._render(
            classification,
            merged_entries,
            mandatory_ids,
            mode,
            effective,
            used,
            started,
        )

    # -- internals ------------------------------------------------------

    def _render(self, classification, merged_entries, mandatory_ids, mode,
                limits, used, started):
        from . import semantic_deduplicator

        rendered = []
        decisions = []
        losses = []
        dropped_units = []

        for key in sorted(merged_entries):
            entry = merged_entries[key]

            if used.units >= limits.max_results:
                used.truncate("results_limit")
                dropped_units.append(key)
                continue

            unit_view = entry["unit"]

            protected = (
                entry["protected"]
                or compression_rules.unit_is_protected(
                    unit_view, mandatory_ids
                )
            )

            resolved = compression_rules.choose_mode(
                unit_view, protected=protected, mode=mode,
            )

            entry_facts = semantic_deduplicator.merged_facts(entry)

            if len(entry_facts) + used.facts > limits.max_facts:
                used.truncate("facts_limit")
                entry_facts = entry_facts[
                    : max(0, limits.max_facts - used.facts)
                ]

            kept_facts = _facts_for_mode(entry_facts, resolved)

            total_facts = len(entry_facts)
            used.facts += total_facts
            used.transformations += 1

            unit = CompressionUnit(
                identity=entry["identity"],
                mode=resolved,
                facts=kept_facts,
                knowledge=entry["knowledge"],
                origins=tuple(sorted(
                    entry["origins"], key=lambda item: item.value,
                )),
                evidence=tuple(
                    structural_normalizer.evidence_from(entry["evidence"])
                ),
                requirement_ids=tuple(sorted(entry["requirement_ids"])),
                protected=protected,
                limitations=tuple(sorted(entry["limitations"])),
                external_signals=tuple(sorted(entry["external_signals"])),
            )

            rendered.append(unit)
            used.units += 1

            decisions.append(CompressionDecision(
                identity_key=key,
                mode=resolved,
                reason=(
                    "protected_mandatory_fact"
                    if protected
                    else "task_mode"
                    if mode is not None
                    else "default_mode"
                ),
                facts_kept=len(kept_facts),
                facts_dropped=max(0, total_facts - len(kept_facts)),
            ))

            for _fact, kind, detail in compression_rules.losses_for_mode(
                unit_view, resolved, kept_facts, entry_facts,
            ):
                losses.append(CompressionLoss(
                    identity_key=key, kind=kind, detail=detail,
                ))

            for conflict in semantic_deduplicator.conflicts_in(entry):
                values = sorted({item.value for item in conflict})

                if len(values) < 2:
                    continue

                losses.append(CompressionLoss(
                    identity_key=key,
                    kind="conflicting_fact_preserved",
                    detail=f"{conflict[0].attribute} declared as "
                           f"{', '.join(values)}",
                ))

        losses = _cap_losses(losses, limits, used)

        baseline = representation_catalog.render_structured_full(rendered)

        # Admit whole units, never a fragment of one: a byte cut can split an
        # identifier, a fact or an evidence line. A unit that does not fit is
        # omitted entirely and reported, so the rendering stays well-formed.
        texts = [representation_catalog.render_unit(unit) for unit in rendered]

        admitted, content, dropped, cut = compression_rules.admit_by_bytes(
            rendered, texts, limits.max_output_bytes,
        )

        if cut:
            used.truncate("output_bytes_limit")

        kept_units = tuple(rendered[index] for index in admitted)

        for index in dropped:
            losses.append(CompressionLoss(
                identity_key=rendered[index].identity.key(),
                kind="truncated_by_limit",
                detail="unit omitted to respect max_output_bytes",
            ))

        metrics = _metrics(kept_units, baseline, content, losses)

        coverage = _coverage(
            kept_units, metrics, limits, used, dropped_units,
            omitted=len(dropped),
        )

        unmet = _unmet_requirements(classification, kept_units)

        return CompressionReport(
            units=kept_units,
            decisions=tuple(decisions),
            losses=tuple(losses),
            coverage=coverage,
            content=content,
            structured_full=baseline,
            metrics=metrics,
            unmet_requirements=unmet,
            limitations=_limitations(content, kept_units),
            resources=_resources(used, limits),
            duration_ms=int((time.perf_counter() - started) * 1000),
            task_intents=tuple(
                str(item.intent) for item in classification.intents
            ),
            modes=tuple(sorted(
                {unit.mode for unit in kept_units},
                key=lambda item: item.value,
            )),
        )

    # -- convenience ----------------------------------------------------

    @staticmethod
    def with_limits(limits):
        return CompressionEngine(limits)


def _admit_units(classification, relevance, graph_report, migrations,
                 used, limits):
    """Units admitted to compression: ranking order, then expansion.

    With neither a relevance nor a graph report the corpus is built directly
    from the migration history, so a caller holding only a classification
    still gets every declared unit compressed.
    """

    units = []
    seen = set()

    if relevance is not None:
        for item in relevance.ranked:
            key = item.unit.identity_key()

            if key in seen:
                continue

            seen.add(key)
            units.append(item.unit)

    if graph_report is not None:
        for item in graph_report.units:
            key = item.unit.identity_key()

            if key in seen:
                continue

            seen.add(key)
            units.append(item.unit)

    if not units and migrations:
        from .relevance_corpus import build_corpus

        corpus = build_corpus(classification, migrations)

        for reason in corpus.truncated:
            used.truncate(reason)

        for unit in corpus.units:
            key = unit.identity_key()

            if key in seen:
                continue

            seen.add(key)
            units.append(unit)

    if len(units) > limits.max_units:
        units = units[:limits.max_units]
        used.truncate("units_limit")

    used.units_examined = len(units)

    return tuple(units)


def _collect_facts(units, migrations, relevance, state, used, limits):
    """Facts per unit key, from every source that is available."""

    facts = {}
    graph = getattr(relevance, "graph", None)

    ast_by_key = _ast_index(migrations, used) if migrations else {}

    # A (kind, name, subobject) triple the graph resolved to exactly one
    # qualified node: only there may an unqualified AST record be attached.
    unique_names = set()

    if graph is not None:
        counts = {}

        for node in graph.sorted_nodes():
            triple = (node.kind, node.name, node.subobject or "")
            counts[triple] = counts.get(triple, 0) + 1

        graph_unique = {
            triple for triple, count in counts.items() if count == 1
        }

        # The attachment must also be unambiguous on the AST side: when two
        # AST records collapse onto one (kind, name, subobject), picking one
        # would be a guess, so neither is attached.
        ast_counts = {}

        for (kind, _schema, name, subobject) in ast_by_key.get(
            "exact", {}
        ):
            triple = (kind, name, subobject)
            ast_counts[triple] = ast_counts.get(triple, 0) + 1

        unique_names = {
            triple for triple in graph_unique
            if ast_counts.get(triple, 0) <= 1
        }

    node_by_key = {}

    if graph is not None:
        for node in graph.sorted_nodes():
            key = (
                node.kind,
                node.schema or "",
                node.name,
                node.subobject or "",
            )
            # A unit key carries a generation; a node does not, so the two are
            # matched on the four structural fields.
            node_by_key.setdefault(key, node)

    column_state = {}

    if state is not None:
        for table in getattr(state, "tables", ()) or ():
            for item in getattr(table, "columns", ()) or ():
                identity = table.identity

                column_state.setdefault(
                    (identity.schema, identity.name, item.name), item,
                )

    for unit in units:
        key = unit.identity_key()

        collected = []

        item = _lookup_ast(ast_by_key, unit.identity, unique_names)
        if item is not None:
            collected.extend(
                structural_normalizer.ast_facts(
                    item, _compression_identity(unit.identity),
                )
            )

        if node_by_key and graph is not None:
            node = node_by_key.get((
                unit.identity.kind,
                unit.identity.schema or "",
                unit.identity.name,
                unit.identity.subobject or "",
            ))

            if node is not None:
                collected.extend(
                    _graph_facts(graph, node)
                )

        if unit.identity.kind == "column":
            declared = column_state.get((
                unit.identity.schema,
                unit.identity.subobject,
                unit.identity.name,
            ))

            if declared is not None:
                collected.extend(
                    structural_normalizer.column_type_facts(
                        _compression_identity(unit.identity), declared,
                    )
                )
            else:
                collected.append(structural_normalizer.fact(
                    _label_of(unit.identity),
                    "column_type", "type", "unknown",
                    origin=FactOrigin.PREFLIGHT,
                    classification=InformationClass.UNKNOWN,
                ))

        if not collected:
            collected.extend(
                structural_normalizer.facts_from_unit(unit)
            )

        evidence = structural_normalizer.evidence_from(unit.evidence)

        existing = {item_.key() for item_ in collected}

        for fact in structural_normalizer.identity_facts(
            _compression_identity(unit.identity),
            unit.knowledge,
            evidence=evidence,
        ):
            if fact.key() not in existing:
                collected.append(fact)
                existing.add(fact.key())

        if len(collected) > limits.max_facts:
            collected = collected[:limits.max_facts]
            used.truncate("facts_limit")

        facts[key] = tuple(collected)

    return facts


def _compression_identity(identity):
    from .compression_model import CompressionIdentity

    return CompressionIdentity.from_unit(identity)


def _label_of(identity):
    """Readable label of a Core 02 identity, without importing its model."""

    if identity.kind == "column" and identity.subobject is not None:
        table = (
            f"{identity.schema}.{identity.subobject}"
            if identity.schema is not None
            else identity.subobject
        )
        return f"{identity.kind}:{table}.{identity.name}"

    parts = []

    if identity.schema is not None:
        parts.append(identity.schema)

    parts.append(identity.name)

    if identity.subobject is not None:
        parts.append(identity.subobject)

    text = ".".join(parts)

    if identity.kind not in (
        "table", "view", "materialized_view", "sequence", "index", "column",
    ):
        text = f"{identity.kind}:{text}"

    if identity.signature is not None:
        text = f"{text}({','.join(identity.signature)})"

    if identity.generation is not None:
        text = f"{text}@g{identity.generation}"

    return text


def _label_of_node(node):
    """Readable label of a Motor 02 node."""

    parts = []

    if node.schema is not None:
        parts.append(node.schema)

    parts.append(node.name)

    if node.subobject is not None:
        parts.append(node.subobject)

    text = ".".join(parts)

    if node.kind not in (
        "table", "view", "materialized_view", "sequence", "index", "column",
    ):
        text = f"{node.kind}:{text}"

    if node.signature is not None:
        text = f"{text}({','.join(node.signature)})"

    return text


def _graph_facts(graph, node):
    """Facts Motor 02's edges establish about one node."""

    collected = []
    label = _label_of_node(node)

    for edge in graph.edges:
        if edge.source != node and edge.source is not node:
            continue

        collected.extend(
            structural_normalizer.edge_facts(edge, label)
        )

        rls = structural_normalizer.rls_fact(edge, label)

        if rls is not None:
            collected.append(rls)

    return collected


def _ast_index(migrations, used):
    """AST objects by identity key, preserving first declaration.

    A file that cannot be parsed contributes no AST facts; the failure is
    recorded on ``used`` so the report says so rather than losing it silently.
    """

    from .. import postgres_ast
    index = {}

    for filename, source in migrations:
        try:
            report = postgres_ast.extract(source, filename)
        except Exception as error:
            used.note_unparseable(filename, type(error).__name__)
            continue

        for item in report.get("objects", ()):
            kind = item.get("kind")
            name = item.get("name")

            if not isinstance(name, str) or not name:
                continue

            schema, local, sub = _split(name)

            mapped = {
                "table": "table",
                "view": "view",
                "materialized_view": "materialized_view",
                "index": "index",
                "policy": "policy",
                "sequence": "sequence",
                "type": "type",
                "trigger": "trigger",
                "function": "function",
                "schema": "schema",
            }.get(kind)

            if mapped is None:
                continue

            # An unqualified policy/index is reported by AST without a schema;
            # its qualified identity comes from the graph. The record can
            # therefore be reached from a qualified unit, but only when it is
            # the *only* AST record for that (kind, name, subobject): with two
            # schemas the record would be ambiguous and is not attached.
            index.setdefault(
                "exact", {}
            ).setdefault((mapped, schema or "", local, sub or ""), item)
            index.setdefault(
                "unqualified", {}
            ).setdefault((mapped, local, sub or ""), []).append(item)

    return index


def _lookup_ast(index, identity, unique_names):
    """AST record for one unit identity, or ``None``.

    ``unique_names`` is the set of ``(kind, name, subobject)`` triples the
    graph resolved to exactly one qualified node. Only for those may an
    unqualified AST record be attached to a qualified unit — otherwise the
    schema would be a guess, which is what Core 03 forbids.
    """

    exact = index.get("exact", {})

    key = (
        identity.kind, identity.schema or "", identity.name,
        identity.subobject or "",
    )

    if key in exact:
        return exact[key]

    triple = (identity.kind, identity.name, identity.subobject or "")

    if triple not in unique_names:
        return None

    unqualified = index.get("unqualified", {}).get(triple, ())

    if len(unqualified) == 1:
        return unqualified[0]

    return None


def _split(name):
    parts = name.split(".")

    if len(parts) == 2:
        return parts[0], parts[1], None

    if len(parts) == 1:
        return None, parts[0], None

    return None, name, None


def _facts_for_mode(facts, mode):
    """Facts a unit keeps under one mode."""

    if mode in (
        CompressionMode.STRUCTURED_FULL, CompressionMode.COMPACT,
    ):
        return tuple(facts)

    if mode is CompressionMode.REFERENCE:
        return tuple(
            item for item in facts
            if item.classification is InformationClass.PROTECTED
        )

    # IDENTITY_ONLY: identity facts only.
    return tuple(
        item for item in facts
        if item.kind == "identity"
    )


def _cap_losses(losses, limits, used):
    if len(losses) > limits.max_losses:
        used.truncate("losses_limit")
        return losses[:limits.max_losses]

    return losses


def _metrics(units, baseline, content, losses):
    original_bytes = len(baseline.encode("utf-8"))
    compressed_bytes = len(content.encode("utf-8"))

    original_chars = len(baseline)
    compressed_chars = len(content)

    facts = sum(len(unit.facts) for unit in units)
    evidence = sum(len(unit.evidence) for unit in units)

    return {
        "original_bytes": original_bytes,
        "compressed_bytes": compressed_bytes,
        "byte_reduction": byte_reduction(
            original_bytes, compressed_bytes,
        ),
        "original_characters": original_chars,
        "compressed_characters": compressed_chars,
        "character_reduction": byte_reduction(
            original_chars, compressed_chars,
        ),
        "units": len(units),
        "facts": facts,
        "evidence_records": evidence,
        "losses": len(losses),
        "modes": sorted({str(unit.mode) for unit in units}),
        "baseline": "structured_full_rendering_of_the_same_units",
        "measurement": "utf8_bytes_and_characters, not tokens",
    }


def byte_reduction(original_bytes, compressed_bytes):
    """``1 - compressed/original``; ``None`` when there is no baseline."""

    if not isinstance(original_bytes, int) or not isinstance(
        compressed_bytes, int
    ):
        raise TaskV3Error("Byte counts must be integers")

    if original_bytes <= 0:
        return None

    return 1 - compressed_bytes / original_bytes


def _coverage(units, metrics, limits, used, dropped_units, omitted=0):
    reasons = []
    truncations = tuple(used.truncations)

    mandatory = [unit for unit in units if unit.protected]

    if truncations:
        reasons.append("truncated")

    if dropped_units or omitted:
        reasons.append("units_omitted_by_limit")

    if used.mandatory_expected > len(mandatory):
        reasons.append("mandatory_context_unfulfilled")

    if any(
        unit.mode is CompressionMode.IDENTITY_ONLY for unit in units
    ):
        reasons.append("identity_only_rendering")

    if metrics["byte_reduction"] is None:
        reasons.append("empty_baseline")

    evidence_preserved = sum(
        len(unit.evidence) for unit in units
    )

    return CompressionCoverage(
        complete=not reasons,
        reasons=tuple(dict.fromkeys(reasons)),
        units_examined=used.units_examined,
        units_rendered=len(units),
        facts_examined=used.facts,
        facts_preserved=metrics["facts"],
        evidence_preserved=evidence_preserved,
        mandatory_preserved=len(mandatory),
        mandatory_expected=used.mandatory_expected,
        truncations=truncations,
    )


def _unmet_requirements(classification, units):
    satisfied = set()

    for unit in units:
        satisfied.update(unit.requirement_ids)

    unmet = []

    for requirement in classification.requirements:
        if requirement.requirement_id in satisfied:
            continue

        from .task_model import TaskPriority

        if requirement.priority is not TaskPriority.MANDATORY:
            continue

        unmet.append(requirement.requirement_id)

    return tuple(unmet)


def _limitations(content, units):
    limitations = []

    if not content.strip():
        limitations.append("compressed_content_is_empty")

    if any(
        item.classification is InformationClass.UNKNOWN
        for unit in units for item in unit.facts
    ):
        limitations.append("facts_marked_unknown_preserved")

    return tuple(sorted(set(limitations)))


def _resources(used, limits):
    return {
        "units_examined": used.units_examined,
        "units_rendered": used.units,
        "facts": used.facts,
        "comparisons": used.comparisons,
        "transformations": used.transformations,
        "losses": len(used.truncations),
        "work": used.work,
        "max_output_bytes": limits.max_output_bytes,
        "truncations": list(used.truncations),
    }


def _empty_report(classification, used, started):
    coverage = CompressionCoverage(
        complete=False,
        reasons=("no_units",),
        units_examined=0,
        truncations=tuple(used.truncations),
    )

    return CompressionReport(
        units=(),
        decisions=(),
        losses=(),
        coverage=coverage,
        content="",
        structured_full="",
        metrics={
            "original_bytes": 0,
            "compressed_bytes": 0,
            "byte_reduction": None,
            "original_characters": 0,
            "compressed_characters": 0,
            "character_reduction": None,
            "units": 0,
            "facts": 0,
            "evidence_records": 0,
            "losses": 0,
            "modes": [],
            "baseline": "structured_full_rendering_of_the_same_units",
            "measurement": "utf8_bytes_and_characters, not tokens",
        },
        unmet_requirements=(),
        limitations=("no_units_admitted",),
        resources={
            "units_examined": 0,
            "units_rendered": 0,
            "facts": 0,
            "comparisons": 0,
            "transformations": 0,
            "losses": 0,
            "work": used.work,
            "truncations": list(used.truncations),
        },
        duration_ms=int((time.perf_counter() - started) * 1000),
        task_intents=tuple(
            str(item.intent) for item in classification.intents
        ),
        modes=(),
    )


class _Usage:
    __slots__ = (
        "comparisons",
        "facts",
        "mandatory_expected",
        "transformations",
        "truncations",
        "units",
        "units_examined",
        "work",
    )

    def __init__(self):
        self.units_examined = 0
        self.units = 0
        self.facts = 0
        self.comparisons = 0
        self.transformations = 0
        self.mandatory_expected = 0
        self.work = 0
        self.truncations = []

    def truncate(self, reason):
        if reason not in self.truncations:
            self.truncations.append(reason)

    def note_unparseable(self, filename, error):
        self.truncate(f"unparseable_ast:{filename}")


def compress_task(task, migrations=None, **options):
    """Module-level convenience wrapper."""

    return CompressionEngine(options.pop("limits", None)).compress(
        task, migrations, **options,
    )


__all__ = [
    "CompressionEngine",
    "byte_reduction",
    "compress_task",
]
