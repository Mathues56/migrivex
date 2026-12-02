"""Candidate corpus construction for Context Optimizer V3, Core 02.

The corpus is built from what the existing engines already produce:

- Motor 01 ``postgres_ast.extract`` supplies declared objects and their
  evidence for each migration file.
- Motor 02 ``dependency_graph_v2.extract_structured`` supplies the typed
  relationships and the registry of known identities (including generations
  and revoked objects).

No parser is written here and no graph is built here: both are consumed from
the existing engines. Security V2 and Preflight V2 are never run just to
produce candidates; if a caller already holds their reports, only their rule
identifiers are attached as requirement links.

The searchable text of a unit is its declared identity plus structural
context (parent table, column names for tables). It is kept for ranking only:
``ContextUnit.as_report`` never emits it, and no function body, credential or
SQL literal is ever collected.
"""

from dataclasses import dataclass

from .. import dependency_graph_v2 as graph_engine
from .. import postgres_ast
from .relevance_model import (
    ContextUnit,
    ContextUnitIdentity,
    UnitEvidence,
)
from .task_model import (
    TaskIntent,
    TaskPriority,
    TaskTargetKind,
)

#: AST object kind -> unit kind. Anything unmapped is skipped rather than
#: guessed.
_KIND_MAP = {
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
    "constraint": "constraint",
}

#: Requirement category -> unit kinds that can satisfy it. ``None`` means the
#: category is satisfied by migration/evidence records rather than by an
#: object kind.
_REQUIREMENT_KINDS = {
    "table_definition": ("table",),
    "rls_state": ("table", "policy"),
    "policies": ("policy",),
    "roles": ("role",),
    "grants": ("role", "table"),
    "dependencies": ("table", "view", "column"),
    "security_evidence": ("policy", "table", "role"),
    "object_identity": ("table", "view", "column", "function"),
    "direct_dependencies": ("table", "view", "column"),
    "transitive_dependencies": ("table", "view", "column"),
    "dependency_paths": ("table", "view", "column"),
    "graph_coverage": ("migration",),
    "object_definition": ("table", "view", "column"),
    "columns": ("column",),
    "constraints": ("constraint",),
    "structural_evidence": ("table", "view", "column"),
    "migration_files": ("migration",),
    "migration_statements": ("migration",),
    "migration_evidence": ("migration",),
    "matching_objects": ("table", "view", "column", "policy"),
    "budget_statement": ("migration",),
    "project_summary": ("migration",),
    "clarification": (),
    "candidate_migration": ("migration",),
    "historical_state": ("table", "stale"),
    "operations": ("table",),
    "compatibility": ("table",),
    "integrity": ("constraint",),
    "locks": ("table",),
    "security": ("policy", "role"),
    "consolidated_diagnostics": ("diagnostic",),
    "compatibility_dimensions": ("table",),
    "postgres_version": (),
    "indexes": ("index",),
    "integrity_evidence": ("constraint",),
    "lock_modes": ("table",),
    "rewrite_status": ("table",),
    "scan_status": ("table",),
    "transaction_context": ("table",),
    "error_code": (),
    "error_target": ("table", "view", "column"),
    "related_migration": ("migration",),
    "related_operation": ("table",),
    "error_evidence": ("migration",),
    "role_membership": ("role",),
    "privileges": ("role", "table"),
    "security_declarations": ("policy", "role"),
    "table_definition_columns": ("column",),
    "error_target_kind": ("table",),
}

#: Task target kind -> unit kinds a target may match.
_TARGET_KINDS = {
    TaskTargetKind.TABLE: ("table",),
    TaskTargetKind.COLUMN: ("column",),
    TaskTargetKind.VIEW: ("view",),
    TaskTargetKind.MATERIALIZED_VIEW: ("materialized_view",),
    TaskTargetKind.FUNCTION: ("function",),
    TaskTargetKind.INDEX: ("index",),
    TaskTargetKind.CONSTRAINT: ("constraint",),
    TaskTargetKind.POLICY: ("policy",),
    TaskTargetKind.SCHEMA: ("schema",),
    TaskTargetKind.ROLE: ("role",),
    TaskTargetKind.SEQUENCE: ("sequence",),
    TaskTargetKind.TYPE: ("type",),
    TaskTargetKind.TRIGGER: ("trigger",),
    TaskTargetKind.UNKNOWN: (
        "table", "view", "column", "function", "index", "constraint",
        "policy", "role", "schema", "sequence", "type", "trigger",
    ),
}

#: Intents whose scope is the structure itself rather than security state.
_STRUCTURAL_INTENTS = frozenset({
    TaskIntent.STRUCTURAL_INSPECTION,
    TaskIntent.DEPENDENCY_ANALYSIS,
    TaskIntent.MIGRATION_PREFLIGHT,
    TaskIntent.COMPATIBILITY_REVIEW,
    TaskIntent.INTEGRITY_REVIEW,
    TaskIntent.LOCK_RISK_REVIEW,
    TaskIntent.HISTORICAL_INSPECTION,
    TaskIntent.CONTEXT_RETRIEVAL,
})

_SECURITY_INTENTS = frozenset({
    TaskIntent.RLS_REVIEW,
    TaskIntent.SECURITY_REVIEW,
    TaskIntent.AUTHORIZATION_REVIEW,
})


@dataclass(frozen=True, slots=True)
class Corpus:
    """The candidate set plus the graph it was derived from."""

    units: tuple[ContextUnit, ...]
    graph: object
    migrations: tuple[str, ...]
    truncated: tuple[str, ...] = ()
    requirements_by_unit: tuple = ()

    def __post_init__(self):
        if not isinstance(self.units, tuple):
            raise ValueError("Units must be immutable")

        if not isinstance(self.migrations, tuple):
            raise ValueError("Migrations must be immutable")


def _evidence(item):
    line = item.get("line")
    column = item.get("column")

    if type(line) is not int or line < 1:
        line = 1

    if type(column) is not int or column < 1:
        column = 1

    statement_type = item.get("statement_type")

    evidence = UnitEvidence(
        file=str(item.get("file") or "unknown"),
        line=line,
        column=column,
        statement_kind=(
            statement_type if isinstance(statement_type, str) else None
        ),
    )

    return (evidence,)


def _split_qualified(name):
    if not isinstance(name, str) or not name:
        return None, None

    parts = name.split(".")

    if len(parts) == 2:
        return parts[0], parts[1]

    if len(parts) == 1:
        return None, parts[0]

    # More than two parts is a dotted name the AST parser should not have
    # produced; keep the whole string as the name rather than guess.
    return None, name


def _search_text(kind, qualified, extra=()):
    tokens = [qualified]

    if kind == "column":
        table, _ = _split_qualified(qualified.rsplit(".", 2)[0]
                                    if qualified.count(".") >= 2
                                    else qualified)
        if table:
            tokens.append(table)

    tokens.extend(extra)

    return " ".join(part for part in tokens if part)


def _unit_from_ast(item, extra_columns=()):
    kind = _KIND_MAP.get(item.get("kind"))

    if kind is None:
        return None

    name = item.get("name")

    if kind in ("index", "policy", "constraint", "trigger", "function"):
        # These are often unqualified in the AST report; keep them as they
        # are rather than inventing a schema.
        schema, local = _split_qualified(name)
    else:
        schema, local = _split_qualified(name)

    if not local:
        return None

    subobject = None

    if kind == "policy" and isinstance(item.get("table"), str):
        # A policy's parent table is useful ranking context, but the unit's
        # identity is the policy itself: storing the table in ``subobject``
        # would split the same policy into two identities when Motor 02 also
        # reports it. The parent goes into the search text instead.
        table_name = _split_qualified(item["table"])[1]

        if table_name:
            extra_columns = (*extra_columns, table_name)

    identity = ContextUnitIdentity(
        kind=kind,
        name=local,
        schema=schema,
        subobject=subobject,
    )

    return ContextUnit(
        identity=identity,
        knowledge="declared",
        origin="structural_state",
        evidence=_evidence(item),
        search_text=_search_text(kind, name or "", extra_columns),
    )


def build_corpus(classification, migrations, *, limits=None):
    """Return the candidate corpus for ``classification``.

    ``migrations`` is the ordered ``(filename, source)`` history. The graph
    is built once here with Motor 02 and reused by the structural ranker;
    nothing else builds another one.
    """

    budget_reasons = []
    local_reasons = []

    units = []
    seen = {}
    columns_for = {}

    for filename, source in migrations:
        if not isinstance(filename, str) or not isinstance(source, str):
            raise ValueError("Migrations must be (filename, source)")

        try:
            report = postgres_ast.extract(source, filename)
        except Exception:
            budget_reasons.append(f"unparseable:{filename}")
            continue

        for item in report.get("objects", ()):
            extra = ()

            if item.get("kind") == "table":
                columns = tuple(
                    str(name) for name in item.get("columns", ()) or ()
                )
                columns_for[str(item.get("name"))] = columns
                extra = columns

            unit = _unit_from_ast(item, extra)

            if unit is None:
                continue

            key = unit.identity_key()

            if key in seen:
                continue

            seen[key] = len(units)
            units.append(unit)

    # Columns are separate units so column-level targets rank precisely.
    for table_name, columns in columns_for.items():
        schema, local = _split_qualified(table_name)

        if not local:
            continue

        for column in columns:
            identity = ContextUnitIdentity(
                kind="column",
                name=column,
                schema=schema,
                subobject=local,
            )

            if identity.identity_key() in seen:
                continue

            seen[identity.identity_key()] = len(units)

            units.append(ContextUnit(
                identity=identity,
                knowledge="declared",
                origin="structural_state",
                search_text=f"{table_name} {column}",
            ))

    for filename, _source in migrations:
        identity = ContextUnitIdentity(kind="migration", name=filename)

        if identity.identity_key() in seen:
            continue

        seen[identity.identity_key()] = len(units)

        units.append(ContextUnit(
            identity=identity,
            knowledge="declared",
            origin="structural_state",
            evidence=(UnitEvidence(file=filename, line=1, column=1),),
            search_text=filename,
        ))

    # Roles and other graph-only nodes are added from the graph registry so a
    # policy's role is rankable without a second extraction.

    # Motor 02 needs parseable text. A history with an unparseable file is
    # still ranked from the AST pass; the graph simply reports that it could
    # not be built rather than failing the whole run.
    #
    # Files are fed one at a time through one shared collector, so the file
    # name Motor 02 records on each edge is the real migration file rather
    # than a synthesized combined name.
    collector = None

    for filename, source in migrations:
        try:
            collector = graph_engine.extract_structured(
                source, filename, collector=collector,
            )
        except Exception:
            # One unparseable file must not discard the graph built from the
            # files that did parse. The corpus already records
            # ``unparseable:<file>`` for the AST pass; the graph keeps the
            # relationships it did establish and says so.
            local_reasons.append(f"graph_partial:{filename}")

    if collector is None:
        graph = None
        truncated = (*budget_reasons, "graph_not_built")
    else:
        graph = graph_engine.DependencyGraph(
            collector.freeze(), declared=collector.registry.known(),
        )

    # Evidence available only in Motor 02's edges for a node the AST pass did
    # not report with a location. Lazily built once, and only from real edge
    # evidence, so it can never fabricate a site.
    node_evidence = _node_evidence_index(graph) if graph is not None else {}

    for node in (graph.sorted_nodes() if graph is not None else ()):
        kind = node.kind if node.kind in _KIND_MAP.values() else None

        if kind is None:
            if node.kind == "role":
                kind = "role"
            else:
                continue

        # Motor 02 models an implicit/default schema as a node with no name
        # (``schema None Namespace=None``). A unit without a name is not a
        # context unit; skipping it is why an unqualified history no longer
        # raises on corpus construction.
        if not isinstance(node.name, str) or not node.name:
            continue

        identity = ContextUnitIdentity(
            kind=kind,
            name=node.name,
            schema=node.schema,
            subobject=node.subobject,
            signature=node.signature,
            generation=_generation(collector.registry, node),
        )

        # The AST pass already produced the declared identity without a
        # generation. Upgrading it keeps one unit per object, with the
        # generation Motor 02 knows about, instead of two near-duplicates.
        existing = _resolve_existing(seen, identity)

        if existing is not None:
            units[existing] = _with_generation(
                units[existing], identity
            )
            continue

        seen[identity.identity_key()] = len(units)

        label = node.label()

        units.append(ContextUnit(
            identity=identity,
            knowledge="declared" if node in collector.registry.known()
            else "referenced",
            origin="dependency_graph",
            evidence=node_evidence.get(node, ()),
            search_text=label,
        ))

    units = _normalize(units)
    units = tuple(sorted(units, key=lambda item: item.identity_key()))

    limit = None if limits is None else limits.max_units

    truncated = tuple(budget_reasons) + tuple(local_reasons)

    if limit is not None and len(units) > limit:
        units = units[:limit]
        truncated = (*truncated, "units_limit")

    requirements = requirement_links(classification, units)

    return Corpus(
        units=units,
        graph=graph,
        migrations=tuple(filename for filename, _ in migrations),
        truncated=truncated,
        requirements_by_unit=requirements,
    )


def _node_evidence_index(graph):
    """First real edge evidence per graph node, as ``UnitEvidence``.

    Motor 02 attaches an ``Evidence`` record to every edge. When the AST pass
    reports an object without a usable location (a qualified policy node, for
    example), that edge evidence is the only truthful site available. It is
    taken verbatim — file, line, column, statement kind — and never merged
    from a *different* object by name similarity.
    """

    index = {}

    for edge in graph.edges:
        for node in (edge.source, edge.target):
            if node in index:
                continue

            for item in edge.evidence:
                line = getattr(item, "line", None)
                column = getattr(item, "column", None)
                file = getattr(item, "file", None)

                if not isinstance(file, str) or not file:
                    continue

                if type(line) is not int or line < 1:
                    continue

                if type(column) is not int or column < 1:
                    continue

                index[node] = (
                    UnitEvidence(
                        file=file,
                        line=line,
                        column=column,
                        statement_kind=getattr(item, "statement_kind", None),
                    ),
                )
                break

    return index


def _normalize(units):
    """Collapse an unqualified AST record into the qualified graph record.

    Motor 01 reports some objects without a schema while Motor 02 resolves the
    same object to a qualified identity. Keeping both would rank one object
    twice; the qualified record wins because it carries more identity.

    The unqualified record is dropped *only* when its facts are already
    carried by the qualified record: its evidence is merged into the survivor
    and any requirement links are kept. Dropping a record whose evidence the
    qualified one lacks would silently lose a declaration site.
    """

    qualified = {}

    for index, unit in enumerate(units):
        identity = unit.identity

        if identity.schema is not None:
            qualified.setdefault(
                (identity.kind, identity.name, identity.subobject), index
            )

    merged = {}

    for unit in units:
        identity = unit.identity

        if identity.schema is not None:
            continue

        survivor = qualified.get(
            (identity.kind, identity.name, identity.subobject)
        )

        if survivor is None:
            continue

        current = merged.get(survivor, units[survivor])

        merged[survivor] = _merge_unit(current, unit)

    result = []

    for index, unit in enumerate(units):
        if index in merged:
            # The qualified survivor, with every merged fact.
            result.append(merged[index])
            continue

        identity = unit.identity

        if identity.schema is None:
            survivor = qualified.get(
                (identity.kind, identity.name, identity.subobject)
            )

            if survivor is not None:
                # Its facts now live on the survivor.
                continue

        result.append(unit)

    return tuple(result)


def _merge_unit(primary, secondary):
    """Union evidence and requirement links, keeping ``primary``'s identity."""

    evidence = list(primary.evidence)

    for item in secondary.evidence:
        if item.identity_key() not in {
            existing.identity_key() for existing in evidence
        }:
            evidence.append(item)

    requirements = tuple(sorted(
        set(primary.requirement_ids) | set(secondary.requirement_ids)
    ))

    if (
        primary.evidence == tuple(evidence)
        and primary.requirement_ids == requirements
    ):
        return primary

    return ContextUnit(
        identity=primary.identity,
        knowledge=primary.knowledge,
        origin=primary.origin,
        evidence=tuple(evidence),
        requirement_ids=requirements,
        search_text=primary.search_text,
        searchable=primary.searchable,
    )


def _resolve_existing(seen, identity):
    """Index of the recorded unit that is the same object, or ``None``."""

    for candidate in (
        ContextUnitIdentity(
            kind=identity.kind,
            name=identity.name,
            schema=identity.schema,
            subobject=identity.subobject,
            signature=identity.signature,
        ),
        ContextUnitIdentity(
            kind=identity.kind,
            name=identity.name,
            schema=identity.schema,
            subobject=identity.subobject,
            signature=identity.signature,
            generation=identity.generation,
        ),
    ):
        key = candidate.identity_key()

        if key in seen:
            return seen[key]

    return None


def _with_generation(unit, identity):
    return ContextUnit(
        identity=identity,
        knowledge=unit.knowledge,
        origin=unit.origin,
        evidence=unit.evidence,
        requirement_ids=unit.requirement_ids,
        search_text=unit.search_text,
        searchable=unit.searchable,
    )


def _generation(registry, node):
    try:
        generation = registry.current_generation(node)
    except (AttributeError, TypeError, ValueError):
        return None

    if type(generation) is not int or generation < 1:
        return None

    return generation


def requirement_links(classification, units):
    """Attach requirement identifiers to the units that can satisfy them.

    The link is by category: a ``policies`` requirement points at every
    policy unit; an ``object_identity`` requirement points at the units whose
    identity matches a task target. A requirement that links to nothing is
    reported by the engine as unmet; it is never filled with an invented
    unit.
    """

    targets = classification.targets

    links = {}
    mandated = set()

    for requirement in classification.requirements:
        allowed = _REQUIREMENT_KINDS.get(requirement.category)

        if allowed is None:
            continue

        if requirement.priority is TaskPriority.MANDATORY:
            mandated.add(requirement.requirement_id)

        for unit in units:
            if unit.identity.kind not in allowed:
                continue

            if (
                requirement.category in (
                    "object_identity", "direct_dependencies",
                    "transitive_dependencies", "dependency_paths",
                    "table_definition", "object_definition",
                    "matching_objects", "error_target",
                )
                and not _matches_any_target(unit, targets)
            ):
                continue

            links.setdefault(unit.identity_key(), set()).add(
                requirement.requirement_id
            )

    return tuple(
        (key, tuple(sorted(values)))
        for key, values in sorted(links.items())
    )


def _matches_any_target(unit, targets):
    if not targets:
        return True

    identity = unit.identity

    for target in targets:
        if target.name != identity.name:
            continue

        if target.schema is not None and target.schema != identity.schema:
            continue

        if target.column is not None and (
            identity.kind != "column"
            or identity.subobject != target.name
            or identity.name != target.column
        ):
            continue

        allowed = _TARGET_KINDS.get(target.kind)

        if allowed is not None and identity.kind not in allowed:
            continue

        return True

    return False


def attach_requirements(units, links):
    """Return ``units`` with their requirement identifiers filled in."""

    mapping = dict(links)
    result = []

    for unit in units:
        identifiers = mapping.get(unit.identity_key(), ())

        if not identifiers:
            result.append(unit)
            continue

        result.append(ContextUnit(
            identity=unit.identity,
            knowledge=unit.knowledge,
            origin=unit.origin,
            evidence=unit.evidence,
            requirement_ids=identifiers,
            search_text=unit.search_text,
            searchable=unit.searchable,
        ))

    return tuple(result)


def is_security_task(classification):
    return any(
        item.intent in _SECURITY_INTENTS
        for item in classification.intents
    )


def is_structural_task(classification):
    return any(
        item.intent in _STRUCTURAL_INTENTS
        for item in classification.intents
    )


__all__ = [
    "Corpus",
    "attach_requirements",
    "build_corpus",
    "is_security_task",
    "is_structural_task",
    "requirement_links",
]
