"""Structural normalization for Core 04.

Turning what the engines already established into :class:`SemanticFact`
records. This module derives **no** new structural knowledge:

- Column types, modifiers and array bounds come from Preflight's
  reconstructed ``SchemaState`` (the only place a declared type survives).
  When that state is absent the fact is recorded as *not available*, not as
  a guessed type.
- RLS state comes from Motor 02's ``rls_*`` edges.
- Key, constraint, index and view relationship facts come from Motor 02's
  typed edges.
- A policy's parent table comes from the AstAdapter's ``table`` field.

Quoted identifiers keep their exact spelling. A missing value stays missing:
this module never emits ``NOT NULL = false`` for an unknown nullability.
"""

from .compression_model import (
    CompressionEvidence,
    CompressionIdentity,
    FactOrigin,
    InformationClass,
    SemanticFact,
)

#: Relation name -> fact kind for the edges Motor 02 records.
_EDGE_FACTS = {
    "foreign_key": ("dependency", "foreign_key"),
    "foreign_key_column": ("dependency", "foreign_key_column"),
    "view_references": ("dependency", "view_references"),
    "materialized_view_references": ("dependency", "matview_references"),
    "policy_on": ("attachment", "policy_on"),
    "policy_role": ("authorization", "policy_role"),
    "acl_declaration": ("authorization", "acl"),
    "ownership": ("authorization", "ownership"),
    "role_reference": ("authorization", "role_reference"),
    "index_on": ("attachment", "index_on"),
    "index_column": ("index", "index_column"),
    "constraint_on": ("attachment", "constraint_on"),
    "constraint_reference": ("constraint", "constraint_reference"),
    "trigger_on": ("attachment", "trigger_on"),
    "trigger_calls": ("trigger", "trigger_calls"),
    "sequence_owned_by": ("attachment", "sequence_owned_by"),
    "sequence_reference": ("dependency", "sequence_reference"),
    "type_reference": ("dependency", "type_reference"),
    "function_reference": ("dependency", "function_reference"),
    "function_argument_type": ("signature", "argument_type"),
    "function_return_type": ("signature", "return_type"),
    "schema_membership": ("membership", "schema"),
    "partition_of": ("dependency", "partition_of"),
    "inherits_from": ("dependency", "inherits_from"),
    "extension_membership": ("membership", "extension"),
    "policy_expression_reference": ("expression", "policy_expression"),
    "index_expression_reference": ("expression", "index_expression"),
}

#: Relations that are facts about an object's own columns or schema. They are
#: rendered as part of the subject, not as a relationship to a foreign object.
_COLUMN_FACTS = ("column_reference",)

#: RLS facts: each is an affirmative declaration of one state.
_RLS_STATE = {
    "rls_enabled": "enabled",
    "rls_disabled": "disabled",
    "rls_forced": "forced",
    "rls_unforced": "unforced",
}

#: ``(kind, attribute)`` pairs that assert **one** value. Two different
#: values for the same subject are a genuine conflict only for these.
#:
#: Every other attribute is *set-valued*: a policy may be granted to several
#: roles, a table may have several foreign keys, a unit may reference several
#: objects. Those are several true statements at once, not a disagreement.
SINGLE_VALUED = frozenset({
    ("security", "rls"),
    ("column_type", "type"),
})


def conflicting_values(facts):
    """Groups of facts that disagree on a single-valued attribute.

    A group is returned only when its ``(kind, attribute)`` is in
    :data:`SINGLE_VALUED` and it carries more than one value. Set-valued
    attributes never produce a conflict, so a policy holding two roles is not
    mistaken for one that disagrees with itself.
    """

    groups = {}

    for item in facts:
        signature = (item.subject, item.kind, item.attribute, item.ordinal)
        groups.setdefault(signature, []).append(item)

    result = []

    for signature, items in sorted(groups.items()):
        if (signature[1], signature[2]) not in SINGLE_VALUED:
            continue

        if len({item.value for item in items}) > 1:
            result.append(tuple(items))

    return tuple(result)


def evidence_from(candidates):
    """Convert engine evidence records to ``CompressionEvidence``.

    Only records with a real file and a positive line/column are kept. A
    record that cannot be located is dropped rather than invented.
    """

    result = []
    seen = set()

    for item in candidates or ():
        file = getattr(item, "file", None)
        line = getattr(item, "line", None)
        column = getattr(item, "column", None)
        statement = getattr(item, "statement_kind", None)

        if statement is None:
            statement = getattr(item, "statement_type", None)

        if not isinstance(file, str) or not file:
            continue

        if type(line) is not int or line < 1:
            continue

        if type(column) is not int or column < 1:
            continue

        key = (file, line, column)

        if key in seen:
            continue

        seen.add(key)
        result.append(CompressionEvidence(
            file=file, line=line, column=column, statement_kind=statement,
        ))

    return tuple(result)


def fact(subject, kind, attribute, value, *, ordinal=-1,
         origin=FactOrigin.AST,
         classification=InformationClass.COMPRESSIBLE, evidence=()):
    """Build one fact, normalizing ``value`` to a stable string."""

    if isinstance(value, bool):
        value = "true" if value else "false"
    elif value is None:
        value = "unknown"
    else:
        value = str(value)

    return SemanticFact(
        subject=subject,
        kind=kind,
        attribute=attribute,
        value=value,
        ordinal=ordinal,
        origin=origin,
        classification=classification,
        evidence=tuple(evidence),
    )


def identity_facts(identity, knowledge, *, origin=FactOrigin.AST,
                   evidence=()):
    """Identity facts every representation carries."""

    subject = identity.label()

    facts = [
        fact(
            subject, "identity", "kind", identity.kind,
            origin=origin, classification=InformationClass.PROTECTED,
            evidence=evidence,
        ),
        fact(
            subject, "identity", "name", identity.name,
            origin=origin, classification=InformationClass.PROTECTED,
            evidence=evidence,
        ),
    ]

    if identity.schema is not None:
        facts.append(fact(
            subject, "identity", "schema", identity.schema,
            origin=origin, classification=InformationClass.PROTECTED,
            evidence=evidence,
        ))

    if identity.subobject is not None:
        facts.append(fact(
            subject, "identity", "subobject", identity.subobject,
            origin=origin, classification=InformationClass.PROTECTED,
            evidence=evidence,
        ))

    if identity.signature is not None:
        facts.append(fact(
            subject, "identity", "signature",
            f"({','.join(identity.signature)})",
            origin=origin, classification=InformationClass.PROTECTED,
            evidence=evidence,
        ))

    if identity.generation is not None:
        facts.append(fact(
            subject, "identity", "generation", identity.generation,
            origin=origin, classification=InformationClass.PROTECTED,
            evidence=evidence,
        ))

    if identity.quoted:
        facts.append(fact(
            subject, "identity", "quoted", True,
            origin=origin, classification=InformationClass.PROTECTED,
            evidence=evidence,
        ))

    facts.append(fact(
        subject, "identity", "knowledge", knowledge,
        origin=FactOrigin.TASK, classification=InformationClass.PROTECTED,
        evidence=evidence,
    ))

    return tuple(facts)


def ast_facts(item, identity):
    """Facts AST V2 reported for one object.

    Only fields present in the AST record are read. A field the AST did not
    report produces no fact, so nothing downstream can mistake absence for a
    false value.
    """

    origin = FactOrigin.AST
    evidence = evidence_from((item,))
    subject = identity.label()
    kind = identity.kind

    facts = list(identity_facts(identity, "declared", evidence=evidence))

    if kind in ("table", "view", "materialized_view"):
        for index, column in enumerate(item.get("columns") or ()):
            facts.append(fact(
                subject, "column", "column", column, ordinal=index,
                origin=origin,
                classification=InformationClass.REFERENCEABLE,
                evidence=evidence,
            ))

        for number, constraint in enumerate(item.get("constraints") or ()):
            if not isinstance(constraint, dict):
                continue

            name = constraint.get("type") or "CONSTRAINT"
            label = constraint.get("name")

            columns = constraint.get("columns") or ()

            # The constraint's own ordinal is its declaration position, so two
            # constraints of one type on one table stay distinct.
            if label:
                facts.append(fact(
                    subject, "constraint", "constraint_name", label,
                    ordinal=number,
                    origin=origin,
                    classification=InformationClass.PROTECTED,
                    evidence=evidence,
                ))

            facts.append(fact(
                subject, "constraint", "constraint", name,
                ordinal=number,
                origin=origin,
                classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

            for index, column in enumerate(columns):
                facts.append(fact(
                    subject, "constraint",
                    f"{name}.column", column,
                    ordinal=index,
                    origin=origin,
                    classification=InformationClass.PROTECTED,
                    evidence=evidence,
                ))

            if constraint.get("expression_present"):
                facts.append(fact(
                    subject, "constraint",
                    f"{name}.expression", "present",
                    origin=origin,
                    classification=InformationClass.PROTECTED,
                    evidence=evidence,
                ))

        if item.get("partition_present"):
            facts.append(fact(
                subject, "structure", "partition", "present",
                origin=origin,
                classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

        if item.get("inheritance_present"):
            facts.append(fact(
                subject, "structure", "inheritance", "present",
                origin=origin,
                classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

    elif kind == "index":
        if isinstance(item.get("table"), str):
            facts.append(fact(
                subject, "index", "table", item["table"],
                origin=origin, classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

        if item.get("unique") is not None:
            facts.append(fact(
                subject, "index", "unique", item["unique"],
                origin=origin, classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

        if isinstance(item.get("method"), str):
            facts.append(fact(
                subject, "index", "method", item["method"],
                origin=origin, classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

        for index, column in enumerate(item.get("columns") or ()):
            facts.append(fact(
                subject, "index", "column", column, ordinal=index,
                origin=origin, classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

        if item.get("expression_index"):
            facts.append(fact(
                subject, "index", "expression_index", True,
                origin=origin, classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

        # A partial index's predicate is not optional context: dropping it
        # would describe a different index.
        if item.get("predicate_present"):
            facts.append(fact(
                subject, "index", "predicate", "present",
                origin=origin, classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

    elif kind == "policy":
        if isinstance(item.get("table"), str):
            facts.append(fact(
                subject, "policy", "on_table", item["table"],
                origin=origin, classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

        for key, attribute in (
            ("cmd", "command"),
            ("permissive", "permissive"),
            ("roles", "role"),
            ("using_present", "using"),
            ("with_check_present", "with_check"),
        ):
            value = item.get(key)

            if value is None:
                continue

            if isinstance(value, (list, tuple)):
                for index, entry in enumerate(value):
                    facts.append(fact(
                        subject, "policy", attribute, entry,
                        ordinal=index, origin=origin,
                        classification=InformationClass.PROTECTED,
                        evidence=evidence,
                    ))
                continue

            facts.append(fact(
                subject, "policy", attribute, value,
                origin=origin, classification=InformationClass.PROTECTED,
                evidence=evidence,
            ))

    elif kind == "function":
        for key, attribute in (
            ("returns", "returns"),
            ("security", "security"),
            ("language", "language"),
            ("search_path", "search_path"),
        ):
            value = item.get(key)

            if isinstance(value, str):
                facts.append(fact(
                    subject, "function", attribute, value,
                    origin=origin,
                    classification=InformationClass.PROTECTED,
                    evidence=evidence,
                ))

    elif kind == "sequence":
        for key, attribute in (
            ("data_type", "type"),
            ("owned_by", "owned_by"),
        ):
            value = item.get(key)

            if isinstance(value, str):
                facts.append(fact(
                    subject, "sequence", attribute, value,
                    origin=origin,
                    classification=InformationClass.PROTECTED,
                    evidence=evidence,
                ))

    elif kind == "schema":
        pass

    elif kind == "trigger" and isinstance(item.get("table"), str):
        facts.append(fact(
            subject, "trigger", "on_table", item["table"],
            origin=origin, classification=InformationClass.PROTECTED,
            evidence=evidence,
        ))

    return tuple(facts)


def column_type_facts(identity, column_state):
    """Type facts for one column, from Preflight's declared state.

    ``column_state.type`` is the only expression of a declared type available
    without re-parsing SQL. Its ``label()`` is used verbatim: modifiers,
    precision, scale and array bounds are preserved.
    """

    subject = identity.label()
    evidence = evidence_from((column_state.evidence,))
    facts = []

    if column_state.type is not None:
        facts.append(fact(
            subject, "column_type", "type", column_state.type.label(),
            origin=FactOrigin.PREFLIGHT,
            classification=InformationClass.PROTECTED,
            evidence=evidence,
        ))
    else:
        facts.append(fact(
            subject, "column_type", "type", "unknown",
            origin=FactOrigin.PREFLIGHT,
            classification=InformationClass.UNKNOWN,
            evidence=evidence,
        ))

    # None means "not established". It is reported as unknown, never as
    # FALSE: an absent NOT NULL in the reconstruction is not a nullable
    # column.
    facts.append(fact(
        subject, "column_type", "not_null",
        "unknown" if column_state.not_null is None
        else column_state.not_null,
        origin=FactOrigin.PREFLIGHT,
        classification=(
            InformationClass.PROTECTED
            if column_state.not_null is not None
            else InformationClass.UNKNOWN
        ),
        evidence=evidence,
    ))

    if column_state.default is not None:
        facts.append(fact(
            subject, "column_type", "default", column_state.default,
            origin=FactOrigin.PREFLIGHT,
            classification=InformationClass.PROTECTED,
            evidence=evidence,
        ))

    return tuple(facts)


def edge_facts(edge, source_label):
    """Facts one Motor 02 edge establishes about its source.

    The relation's own name is kept verbatim. A relation this table does not
    know produces no fact: guessing what it means would be inventing
    structure.
    """

    entry = _EDGE_FACTS.get(edge.relation)

    if entry is None:
        return ()

    kind, attribute = entry
    evidence = evidence_from(edge.evidence)
    target_label = _target_label(edge.target)

    classification = InformationClass.PROTECTED

    if kind == "dependency":
        classification = InformationClass.REFERENCEABLE

    return (
        fact(
            source_label, kind, attribute, target_label,
            origin=FactOrigin.GRAPH,
            classification=classification,
            evidence=evidence,
        ),
    )


def _target_label(target):
    """Render a graph node as an unambiguous, non-quoted-ambiguous label."""

    parts = []

    if target.schema is not None:
        parts.append(target.schema)

    parts.append(target.name)

    if target.subobject is not None:
        parts.append(target.subobject)

    text = ".".join(parts)

    if target.kind not in (
        "table", "view", "materialized_view", "sequence", "index", "column",
    ):
        text = f"{target.kind}:{text}"

    if target.signature is not None:
        text = f"{text}({','.join(target.signature)})"

    return text


def rls_fact(edge, source_label):
    """One RLS state fact, only for an affirmative ``rls_*`` edge."""

    state = _RLS_STATE.get(edge.relation)

    if state is None:
        return None

    return fact(
        source_label, "security", "rls", state,
        origin=FactOrigin.GRAPH,
        classification=InformationClass.PROTECTED,
        evidence=evidence_from(edge.evidence),
    )


def facts_from_unit(unit):
    """Identity facts for a unit with no richer source."""

    return identity_facts(
        CompressionIdentity.from_unit(unit.identity),
        unit.knowledge,
        evidence=evidence_from(unit.evidence),
    )


__all__ = [
    "ast_facts",
    "column_type_facts",
    "edge_facts",
    "evidence_from",
    "fact",
    "facts_from_unit",
    "identity_facts",
    "rls_fact",
]
