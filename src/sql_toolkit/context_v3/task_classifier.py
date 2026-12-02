"""Deterministic classification of a parsed request.

The classifier combines catalogue signals with structural facts it can read
from the existing engines. It never invents an object, never assumes the
``public`` schema and never converts an unresolved name into a resolved one.

Ranking is ordinal, never numeric-with-a-decimal: an intent is present or it
is not, and ties are broken by catalogue order so two runs always agree.
"""

import time

from .limits import TaskBudget, TaskV3Error
from .task_catalog import (
    ERROR_HINTS,
    FALLBACK_INTENT,
    INTENT_RULES,
    KIND_WORDS,
    TARGET_SCOPED_INTENTS,
    UNKNOWN_INTENT,
    requirement_templates,
)
from .task_model import (
    Ambiguity,
    TaskClassification,
    TaskCoverage,
    TaskCoverageState,
    TaskDimension,
    TaskEvidence,
    TaskIntent,
    TaskIntentMatch,
    TaskKnowledge,
    TaskPriority,
    TaskReport,
    TaskRequirement,
    TaskTarget,
    TaskTargetKind,
)
from .task_parser import fold_identifier

#: Words that, immediately before an identifier, make it a target.
_LEAD_WORDS = frozenset({
    "for", "of", "on", "to", "from", "in", "about", "with",
    "de", "do", "da", "dos", "das", "para", "sobre", "em", "no", "na",
    "table", "tabela", "view", "visao", "function", "funcao", "policy",
    "politica", "role", "schema", "column", "coluna", "index", "indice",
    "constraint", "restricao", "trigger", "sequence", "type", "tipo",
    "review", "revise", "analyze", "analise", "explain", "explique",
    "investigate", "investigue", "find", "buscar", "show", "mostre",
    "check", "verifique", "describe", "descreva", "encontre",
})

#: Operation verbs (including gerunds) that introduce the object a request
#: talks about: ``dropping customer_id`` names the column, not the verb.
_VERB_LEADS = frozenset({
    "drop", "dropping", "dropar", "alter", "altering", "alterar",
    "add", "adding", "adicionar", "create", "creating", "criar",
    "rename", "renaming", "renomear", "remove", "removing", "remover",
    "change", "changing", "mudar", "modify", "modifying", "modificar",
    "delete", "deleting", "update", "updating", "atualizar",
    "truncate", "truncating", "grant", "granting", "conceder",
    "revoke", "revoking", "revogar", "enable", "enabling", "habilitar",
    "disable", "disabling", "desabilitar", "replace", "replacing",
    "substituir", "insert", "inserting", "inserir",
    # Portuguese and English request verbs that are not object names.
    "review", "revise", "revisar", "analise", "analisar", "analyze",
    "analyse", "explain", "explique", "explicar", "investigate",
    "investigue", "investigar", "find", "encontre", "encontrar",
    "show", "mostre", "mostrar", "describe", "descreva", "check",
    "verifique", "verificar", "list", "liste", "tell", "diga",
})

#: Portuguese and English articles/prepositions that carry no object
#: identity. They are listed explicitly so a dotted or capitalized sentence
#: never turns one into a target.
_ARTICLES = frozenset({
    "a", "o", "as", "os", "um", "uma", "uns", "umas",
    "the", "an", "de", "do", "da", "dos", "das", "em", "no", "na",
    "nos", "nas", "por", "para", "com", "sem", "ao", "aos", "e", "ou",
})

#: Words that are never an object name even when capitalised.
_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "all", "any", "this", "that", "these",
    "those", "it", "its", "is", "are", "was", "were", "be", "been", "to",
    "of", "for", "on", "in", "at", "by", "with", "from", "about",
    "what", "which", "who", "when", "where", "why", "how",
    "i", "we", "you", "they", "he", "she", "me", "my", "our", "your",
    "please", "just", "now", "also", "not", "yes",
    "os", "as", "o", "e", "ou", "de", "do", "da", "dos",
    "das", "para", "por", "com", "sem", "em", "no", "na", "nos", "nas",
    "que", "qual", "quais", "como", "quando", "onde", "porque", "isso",
    "este", "esta", "esse", "essa", "aquele", "aquela", "meu", "minha",
    "favor", "agora", "tambem", "sim",
    "sql", "postgresql", "postgres", "database", "banco", "tabela",
    "definicao", "estrutura", "revisao", "analise", "erro", "error",
    "errors", "erros", "migration", "migrations", "migracao", "migracoes",
    "recent", "recente", "latest", "ultima", "last", "history", "historico",
    "related", "relacionadas", "relacionada", "relacionados",
    "context", "contexto", "security", "seguranca", "policies", "policy",
    "grants", "grant", "rls", "roles", "role", "dependencies", "dependency",
    "impact", "impacto", "columns", "column", "colunas", "coluna",
    "constraints", "constraint", "indexes", "index", "indices", "indice",
    "locks", "lock", "integrity", "integridade", "compatibility",
    "compatibilidade", "preflight", "candidate", "candidata",
})


def _evidence(parsed, field_name, token):
    return TaskEvidence(
        field=field_name,
        term=token.text,
        offset=token.offset,
        end=token.end,
    )


def _phrase_matches(tokens, phrases):
    """Return ``(phrase, index)` pairs for every catalogue phrase present."""

    folded = [token.folded for token in tokens]
    found = []

    for phrase in phrases:
        words = phrase.split()

        if len(words) == 1:
            for index, value in enumerate(folded):
                if value == words[0] and tokens[index].is_identifier():
                    found.append((phrase, index))

            continue

        width = len(words)

        for index in range(len(folded) - width + 1):
            window = folded[index:index + width]

            if window != words:
                continue

            if not all(
                tokens[index + offset].is_identifier()
                for offset in range(width)
            ):
                continue

            found.append((phrase, index))

    return tuple(sorted(set(found), key=lambda item: (item[1], item[0])))


def _intent_matches(parsed, budget):
    """Return intent matches supported by the catalogue, in stable order."""

    matches = []

    for rule in INTENT_RULES:
        if not budget.reserve_many(rules=1, work=1):
            break

        found = _phrase_matches(parsed.tokens, rule.phrases)

        if not found:
            continue

        if not budget.reserve("intents"):
            budget.reserve("rules", 0)
            break

        terms = tuple(dict.fromkeys(phrase for phrase, _ in found))
        evidence = tuple(dict.fromkeys(
            _evidence(parsed, "text", parsed.tokens[index])
            for _, index in found
        ))

        matches.append(TaskIntentMatch(
            intent=rule.intent,
            dimension=rule.dimension,
            terms=terms,
            evidence=evidence,
        ))

    return matches


def _structured_intents(parsed, budget):
    requested = parsed.structured.get("intents") or ()

    matches = []

    for name in requested:
        if not budget.reserve("intents"):
            break

        try:
            intent = TaskIntent(name)
        except ValueError as error:
            raise TaskV3Error(f"Unknown structured intent: {name}") from error

        dimension = next(
            rule.dimension for rule in INTENT_RULES
            if rule.intent is intent
        ) if intent not in (
            TaskIntent.GENERAL_QUERY, TaskIntent.UNKNOWN,
        ) else TaskDimension.GENERAL

        if intent is TaskIntent.ERROR_INVESTIGATION:
            dimension = TaskDimension.ERROR

        matches.append(TaskIntentMatch(
            intent=intent,
            dimension=dimension,
            terms=(),
            evidence=(),
        ))

    return matches


def _is_sqlstate_like(name):
    """True for a five-character SQLSTATE-shaped token such as ``P01``."""

    return (
        3 <= len(name) <= 5
        and name.isalnum()
        and name.upper() == name
        and any(char.isdigit() for char in name)
    )


def _kind_for_lead(lead):
    if lead is None:
        return TaskTargetKind.UNKNOWN

    return KIND_WORDS.get(lead, TaskTargetKind.UNKNOWN)


def _targets_from_text(parsed, budget):
    """Identify explicitly mentioned objects.

    A name qualifies when it is qualified (``schema.name``), quoted, or
    introduced by a lead word such as ``for`` or ``table``. A single bare word
    with no lead is kept only when it is not a stopword and not an intent
    term: it becomes an ambiguous *candidate*, not a target.
    """

    targets = []
    ambiguous = []

    folded = [token.folded for token in parsed.tokens]

    for parts, start, _end in parsed.identifiers:
        names = [text for text, _ in parts]
        quoted_flags = [quoted for _, quoted in parts]
        any_quoted = any(quoted_flags)

        first_index = next(
            index for index, token in enumerate(parsed.tokens)
            if token.offset == start
        )

        lead = folded[first_index - 1] if first_index else None

        # A kind word describes the object only when it is adjacent to it,
        # optionally separated by an article ("the table public.orders").
        # A preposition in between ("policies for public.orders") means the
        # kind word describes the *review*, not the object.
        kind_lead = lead

        if lead in _ARTICLES and first_index >= 2:
            kind_lead = folded[first_index - 2]

        # Qualification: a reference preposition or an article before a
        # known kind word is enough to make a bare name a target.
        if lead in _ARTICLES and first_index >= 2:
            lead = folded[first_index - 2]

        if lead in _ARTICLES:
            lead = None

        # Only unquoted identifiers are case-folded; a quoted part keeps its
        # exact spelling because PostgreSQL preserves it.
        stripped = [
            name if quoted else fold_identifier(name)
            for name, quoted in zip(names, quoted_flags, strict=True)
        ]
        last = stripped[-1]

        qualified = len(names) >= 2

        if not quoted_flags and all(
            name in _STOPWORDS for name in stripped
        ):
            continue

        if len(names) == 1 and not quoted_flags[0] and (
            last in _STOPWORDS
            or last in _ARTICLES
            or last in _INTENT_VOCABULARY
            or last in _VERB_LEADS
            or _is_sqlstate_like(last)
        ):
            continue

        # A qualified identifier whose *last* part is an obvious verb
        # (``dropping customer_id``) is not an object: the head word is the
        # verb that the request is talking about.
        if qualified and last in _INTENT_VOCABULARY:
            continue

        qualifies = (
            qualified
            or any_quoted
            or lead in _LEAD_WORDS
            or lead in _VERB_LEADS
        )

        if not qualifies:
            # A bare name with no lead word is a candidate, not a target:
            # the classifier records that the name was seen but was not
            # selected.
            if budget.reserve("ambiguities"):
                ambiguous.append(Ambiguity(
                    code="unqualified_name",
                    detail=(
                        f"{last!r} appears without a schema or a lead word, "
                        "so it was recorded as a candidate rather than a "
                        "target."
                    ),
                    candidates=(last,),
                ))
            continue

        if not budget.reserve("targets"):
            break

        schema = None
        name = last
        column = None
        parent = None

        if len(names) == 3:
            schema, parent, column = stripped
            name = parent
        elif len(names) == 2:
            schema, name = stripped

        kind = _kind_for_lead(kind_lead)

        if column is not None and kind is TaskTargetKind.UNKNOWN:
            kind = TaskTargetKind.UNKNOWN

        evidence = tuple(
            _evidence(parsed, "text", token)
            for token in parsed.tokens
            if token.offset == start
        )

        targets.append(TaskTarget(
            name=name,
            kind=kind,
            knowledge=TaskKnowledge.EXPLICIT_REFERENCE,
            schema=schema,
            column=column,
            quoted=any_quoted,
            parent=parent,
            evidence=evidence,
        ))

    return _unique_targets(targets), ambiguous


def _unique_targets(targets):
    """Collapse repeated mentions of the same object, in first-seen order."""

    unique = {}
    order = []

    for target in targets:
        key = target.identity_key()

        if key in unique:
            existing = unique[key]
            merged = TaskTarget(
                name=existing.name,
                kind=existing.kind,
                knowledge=existing.knowledge,
                schema=existing.schema,
                column=existing.column,
                quoted=existing.quoted,
                parent=existing.parent,
                evidence=tuple(
                    dict.fromkeys((*existing.evidence, *target.evidence))
                ),
            )
            unique[key] = merged
            continue

        unique[key] = target
        order.append(key)

    return tuple(unique[key] for key in order)


def _targets_from_structured(parsed, budget):
    targets = []

    for item in parsed.structured.get("targets") or ():
        if not budget.reserve("targets"):
            break

        kind_name = item.get("kind")

        try:
            kind = (
                TaskTargetKind.UNKNOWN
                if kind_name is None
                else TaskTargetKind(kind_name)
            )
        except ValueError as error:
            raise TaskV3Error(
                f"Unknown structured target kind: {kind_name}"
            ) from error

        targets.append(TaskTarget(
            name=item["name"],
            kind=kind,
            knowledge=TaskKnowledge.EXPLICIT_REFERENCE,
            schema=item.get("schema"),
            column=item.get("column"),
            quoted=item.get("quoted", False),
            parent=item.get("parent"),
        ))

    return _unique_targets(targets)


def _resolve_targets(targets, state, budget):
    """Mark targets that the reconstructed history declares.

    This only *annotates*: a target the history does not declare keeps its
    explicit-reference knowledge and is never called absent.
    """

    if state is None:
        return targets

    resolved = []

    for target in targets:
        if not budget.reserve("work"):
            break

        match = _declared(state, target)

        if match is None:
            resolved.append(target)
            continue

        resolved.append(TaskTarget(
            name=target.name,
            kind=match,
            knowledge=TaskKnowledge.RESOLVED_IN_HISTORY,
            schema=target.schema,
            column=target.column,
            quoted=target.quoted,
            parent=target.parent,
            evidence=target.evidence,
        ))

    return tuple(resolved)


def _declared(state, target):
    """Return the declared kind for ``target``, or ``None``."""

    if state is None:
        return None

    for table in state.tables:
        identity = table.identity

        if identity.name != fold_identifier(target.name):
            continue

        if (
            target.schema is not None
            and identity.schema != fold_identifier(target.schema)
        ):
            continue

        if not table.active:
            continue

        if target.column is not None:
            if table.column(fold_identifier(target.column)) is None:
                continue

            return TaskTargetKind.COLUMN

        return TaskTargetKind.TABLE

    return None


def _requirements(matches, targets, parsed, budget):
    """Expand intent templates into stable requirement identifiers."""

    requirements = []
    seen = set()

    structured = parsed.structured

    for match in matches:
        templates = requirement_templates(match.intent)

        for requirement_id, category, priority, rationale in templates:
            if not budget.reserve("requirements"):
                return _dedupe(requirements)

            if requirement_id in seen:
                continue

            seen.add(requirement_id)

            requirements.append(TaskRequirement(
                requirement_id=requirement_id,
                category=category,
                priority=priority,
                rationale=rationale,
            ))

        if match.intent in TARGET_SCOPED_INTENTS and not targets:
            identifier = f"TASK-{match.intent.value.upper()}-TARGET"

            if budget.reserve("requirements") and identifier not in seen:
                seen.add(identifier)
                requirements.append(TaskRequirement(
                    requirement_id=identifier,
                    category="target_identity",
                    priority=TaskPriority.MANDATORY,
                    rationale=(
                        "The intent is object-scoped but no object was "
                        "identified."
                    ),
                ))

    if (
        structured.get("include_history")
        and budget.reserve("requirements")
        and "TASK-REQUEST-HISTORY" not in seen
    ):
        seen.add("TASK-REQUEST-HISTORY")
        requirements.append(TaskRequirement(
            requirement_id="TASK-REQUEST-HISTORY",
            category="migration_history",
            priority=TaskPriority.SUPPORTING,
            rationale=(
                "The structured request explicitly asked for history."
            ),
        ))

    if (
        structured.get("include_dependencies")
        and budget.reserve("requirements")
        and "TASK-REQUEST-DEPENDENCIES" not in seen
    ):
        seen.add("TASK-REQUEST-DEPENDENCIES")
        requirements.append(TaskRequirement(
            requirement_id="TASK-REQUEST-DEPENDENCIES",
            category="direct_dependencies",
            priority=TaskPriority.SUPPORTING,
            rationale=(
                "The structured request explicitly asked for dependencies."
            ),
        ))

    if (
        match_sqlstate(parsed)
        and budget.reserve("requirements")
        and "TASK-ERROR-SQLSTATE" not in seen
    ):
        seen.add("TASK-ERROR-SQLSTATE")
        requirements.append(TaskRequirement(
            requirement_id="TASK-ERROR-SQLSTATE",
            category="error_code",
            priority=TaskPriority.MANDATORY,
            rationale=(
                "A SQLSTATE was supplied; the code is the primary clue."
            ),
        ))

    return _dedupe(requirements)


def match_sqlstate(parsed):
    if parsed.sqlstate:
        return parsed.sqlstate

    structured = parsed.structured.get("sqlstate")

    if isinstance(structured, str):
        return structured.upper()

    return None


def _dedupe(requirements):
    unique = {}

    for item in requirements:
        unique.setdefault(item.requirement_id, item)

    return tuple(unique.values())


def _ambiguities(parsed, matches, targets, extra, budget):
    found = list(extra)

    if not targets:
        intent = matches[0].intent if matches else None

        if intent in TARGET_SCOPED_INTENTS and budget.reserve("ambiguities"):
            found.append(Ambiguity(
                code="missing_target",
                detail=(
                    "The request is object-scoped but names no object, so "
                    "no object was selected."
                ),
            ))

    if (
        any(
            target.schema is None
            for target in targets
            if target.kind is not TaskTargetKind.ROLE
        )
        and targets
        and budget.reserve("ambiguities")
    ):
        found.append(Ambiguity(
            code="schema_not_stated",
            detail=(
                "At least one target has no schema. The schema is not "
                "assumed to be public."
            ),
            candidates=tuple(sorted({
                target.name for target in targets
                if target.schema is None
            })),
        ))

    if (
        match_sqlstate(parsed) is None
        and any(
            match.intent is TaskIntent.ERROR_INVESTIGATION
            for match in matches
        )
        and budget.reserve("ambiguities")
    ):
        found.append(Ambiguity(
            code="missing_error_code",
            detail=(
                "The request investigates an error but supplies no SQLSTATE."
            ),
        ))

    if (
        parsed.embedded_sql is not None
        and budget.reserve("ambiguities")
    ):
        found.append(Ambiguity(
            code="embedded_sql_present",
            detail=(
                "The request embeds SQL text. It is analyzed as data by the "
                "AST engine and is never executed."
            ),
        ))

    if parsed.untrusted_markers and budget.reserve("ambiguities"):
        found.append(Ambiguity(
            code="untrusted_instruction_text",
            detail=(
                "The request contains text that looks like an instruction. "
                "It is treated as data and cannot change engine policy."
            ),
            candidates=parsed.untrusted_markers[:8],
        ))

    unique = {}
    for item in found:
        unique.setdefault(item.code, item)

    return tuple(unique.values())


_INTENT_VOCABULARY = frozenset(
    term
    for rule in INTENT_RULES
    for phrase in rule.phrases
    for term in phrase.split()
)


def _language_name(parsed):
    return parsed.language


def _classify_text(parsed, state, budget):
    matches = _intent_matches(parsed, budget)

    if not matches:
        if parsed.embedded_sql is not None:
            matches = (TaskIntentMatch(
                intent=TaskIntent.STRUCTURAL_INSPECTION,
                dimension=TaskDimension.STRUCTURAL,
                terms=(),
                evidence=(),
            ),)
        elif not _has_recognized_object(parsed):
            matches = (TaskIntentMatch(
                intent=UNKNOWN_INTENT,
                dimension=TaskDimension.GENERAL,
            ),)
        else:
            matches = (TaskIntentMatch(
                intent=FALLBACK_INTENT,
                dimension=TaskDimension.GENERAL,
            ),)

    targets, ambiguous = _targets_from_text(parsed, budget)

    parsed_ambiguous = tuple(ambiguous)

    if state is not None:
        targets = _resolve_targets(targets, state, budget)
    else:
        targets = tuple(targets)

    if parsed.sqlstate:
        matches = _ensure_error_intent(matches, budget)

    return matches, targets, parsed_ambiguous


def _ensure_error_intent(matches, budget):
    if any(
        match.intent is TaskIntent.ERROR_INVESTIGATION
        for match in matches
    ):
        return matches

    if not budget.reserve("intents"):
        return matches

    return (*matches, TaskIntentMatch(
        intent=TaskIntent.ERROR_INVESTIGATION,
        dimension=TaskDimension.ERROR,
        terms=tuple(dict.fromkeys(ERROR_HINTS)),
    ))


def _has_recognized_object(parsed):
    """True when the request names a qualified or quoted identifier."""

    for parts, _, _ in parsed.identifiers:
        if len(parts) >= 2:
            return True

        if any(quoted for _, quoted in parts):
            return True

    return False


def _classify_structured(parsed, state, budget):
    matches = _structured_intents(parsed, budget)

    if not matches:
        matches = (TaskIntentMatch(
            intent=FALLBACK_INTENT,
            dimension=TaskDimension.GENERAL,
        ),)

    targets = _targets_from_structured(parsed, budget)

    if state is not None:
        targets = _resolve_targets(targets, state, budget)

    if parsed.sqlstate:
        matches = _ensure_error_intent(matches, budget)

    return matches, targets, ()


class TaskClassifier:
    """Classify one request without executing anything."""

    def classify(self, parsed, *, state=None, limits=None):
        budget = TaskBudget(limits)

        if budget.reserve_many(
            bytes=len(parsed.text.encode("utf-8")),
            characters=len(parsed.text),
            terms=parsed.terms_examined,
        ) is False:
            # The request itself does not fit; refuse rather than classify a
            # fragment as if it were the whole request.
            raise TaskV3Error(
                "Request exceeds the configured task limits: "
                + ", ".join(budget.truncation_reasons)
            )

        started = time.perf_counter()

        if parsed.mode == "structured":
            matches, targets, extra = _classify_structured(
                parsed, state, budget
            )
        else:
            matches, targets, extra = _classify_text(parsed, state, budget)

        requirements = _requirements(matches, targets, parsed, budget)

        ambiguities = _ambiguities(parsed, matches, targets, extra, budget)

        coverage = _coverage(parsed, budget)

        classification = TaskClassification(
            source=parsed.mode,
            language=_language_name(parsed),
            intents=tuple(matches),
            targets=tuple(targets),
            requirements=requirements,
            ambiguities=ambiguities,
            coverage=coverage,
            normalized=parsed.normalized,
            structured=parsed.mode == "structured",
            limitations=_limitations(parsed),
        )

        elapsed = int((time.perf_counter() - started) * 1000)

        return TaskReport(
            classification=classification,
            resources=budget.snapshot(),
            duration_ms=elapsed,
        )


def _coverage(parsed, budget):
    reasons = list(budget.truncation_reasons)

    if (
        parsed.mode == "structured"
        and parsed.structured.get("targets") is None
    ):
        reasons.append("structured_request_without_targets")

    if parsed.untrusted_markers:
        reasons.append("untrusted_instruction_text")

    if parsed.embedded_sql is not None:
        reasons.append("embedded_sql_analyzed_as_data")

    if reasons:
        state = TaskCoverageState.PARTIAL
    else:
        state = TaskCoverageState.COMPLETE

    reasons = tuple(dict.fromkeys(reasons))

    if state is TaskCoverageState.COMPLETE and reasons:
        state = TaskCoverageState.PARTIAL

    return TaskCoverage(
        state=state,
        reasons=reasons,
        evaluated_rules=sum(
            1 for rule in INTENT_RULES
        ),
        examined_terms=parsed.terms_examined,
    )


def _limitations(parsed):
    limitations = [
        "classification_describes_the_request_not_the_database",
        "no_semantic_model_used",
        "objects_are_not_proven_to_exist",
        "schema_never_assumed_public",
    ]

    if parsed.embedded_sql is not None:
        limitations.append("embedded_sql_is_data_not_an_instruction")

    if parsed.untrusted_markers:
        limitations.append("untrusted_text_never_changes_policy")

    if parsed.mode == "structured":
        limitations.append("structured_request_takes_priority")

    if parsed.language == "unknown" and parsed.mode == "text":
        limitations.append("language_not_determined")

    return tuple(limitations)


__all__ = [
    "TaskClassifier",
    "match_sqlstate",
]
