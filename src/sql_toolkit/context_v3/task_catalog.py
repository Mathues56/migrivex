"""Deterministic catalog for Context Optimizer V3, Core 01.

Everything here is data: phrase → intent, object-kind word → target kind,
intent → required context. The classifier applies these tables literally, so
a reader can always say *why* an intent fired.

Phrases are written already folded (lower case, accents removed) because the
parser normalizes each token that way. Multi-word phrases are matched as
consecutive token sequences.
"""

from dataclasses import dataclass
from types import MappingProxyType

from .task_model import (
    TaskDimension,
    TaskIntent,
    TaskPriority,
    TaskTargetKind,
)


@dataclass(frozen=True, slots=True)
class IntentRule:
    """One deterministic intent signal."""

    intent: TaskIntent
    dimension: TaskDimension
    phrases: tuple[str, ...]

    def __post_init__(self):
        if not isinstance(self.intent, TaskIntent):
            raise ValueError("Invalid intent")

        if not isinstance(self.dimension, TaskDimension):
            raise ValueError("Invalid dimension")

        if not isinstance(self.phrases, tuple) or not self.phrases:
            raise ValueError("Intent rule requires phrases")

        for phrase in self.phrases:
            if not isinstance(phrase, str) or not phrase:
                raise ValueError("Invalid phrase")

            if phrase != phrase.strip().lower():
                raise ValueError("Phrases must be folded and trimmed")


#: Intent signals in a stable order. The order is the tie-breaker when two
#: intents would otherwise be equally supported.
INTENT_RULES = (
    IntentRule(
        TaskIntent.RLS_REVIEW, TaskDimension.SECURITY,
        (
            "rls", "row level security", "row-level security",
            "policy", "policies", "politica", "politicas",
            "policy rls", "politica de acesso",
        ),
    ),
    IntentRule(
        TaskIntent.AUTHORIZATION_REVIEW, TaskDimension.AUTHORIZATION,
        (
            "grant", "grants", "revoke", "revocation", "role", "roles",
            "role membership", "authorization", "autorizacao",
            "concede", "conceder", "revoga", "revogar", "permissao",
            "permissoes",
        ),
    ),
    IntentRule(
        TaskIntent.SECURITY_REVIEW, TaskDimension.SECURITY,
        (
            "security", "seguranca", "privilege", "privileges",
            "privilegio", "privilegios", "exposure", "exposicao",
        ),
    ),
    IntentRule(
        TaskIntent.DEPENDENCY_ANALYSIS, TaskDimension.DEPENDENCY,
        (
            "dependency", "dependencies", "dependent", "dependents",
            "dependencia", "dependencias", "dependencias diretas",
            "impact", "impacto", "referenced by", "referenciado por",
            "who uses", "quem usa", "references", "referencia",
            "dependentes",
        ),
    ),
    IntentRule(
        TaskIntent.MIGRATION_PREFLIGHT, TaskDimension.STRUCTURAL,
        (
            "preflight", "candidate", "candidata", "candidate migration",
            "drop", "drop table", "dropar", "remover tabela",
            "alter table", "apply migration", "aplicar migration",
            "will it break", "vai quebrar",
        ),
    ),
    IntentRule(
        TaskIntent.COMPATIBILITY_REVIEW, TaskDimension.COMPATIBILITY,
        (
            "compatibility", "compatibilidade", "incompatible",
            "incompativel", "breaking change", "quebra de contrato",
        ),
    ),
    IntentRule(
        TaskIntent.INTEGRITY_REVIEW, TaskDimension.INTEGRITY,
        (
            "integrity", "integridade", "constraint", "constraints",
            "restricao", "restricoes", "foreign key", "chave estrangeira",
            "not valid", "unique constraint",
        ),
    ),
    IntentRule(
        TaskIntent.LOCK_RISK_REVIEW, TaskDimension.LOCK,
        (
            "lock", "locks", "locking", "bloqueio", "bloqueios",
            "rewrite", "concurrently", "downtime", "vacuum",
            "table lock", "lock risk",
        ),
    ),
    IntentRule(
        TaskIntent.ERROR_INVESTIGATION, TaskDimension.ERROR,
        (
            "error", "errors", "erro", "erros", "fail", "failed",
            "failure", "falha", "falhou", "sqlstate", "exception",
            "what is wrong", "o que esta errado", "why did it fail",
            "por que falhou", "investigate a postgresql migration error",
        ),
    ),
    IntentRule(
        TaskIntent.STRUCTURAL_INSPECTION, TaskDimension.STRUCTURAL,
        (
            "structure", "structural", "estrutura", "estrutural",
            "definition", "definicao", "describe", "descreva",
            "columns of", "colunas de", "schema of", "show table",
            "mostre a tabela", "table definition",
        ),
    ),
    IntentRule(
        TaskIntent.HISTORICAL_INSPECTION, TaskDimension.HISTORY,
        (
            "migration", "migrations", "migracao", "migracoes",
            "history", "historico", "latest", "ultima", "last",
            "recent", "recente", "explain", "explicar",
            "migrations related",
        ),
    ),
    IntentRule(
        TaskIntent.CONTEXT_RETRIEVAL, TaskDimension.RETRIEVAL,
        (
            "context", "contexto", "find", "find migrations",
            "find objects", "buscar", "related to", "relacionado a",
            "retrieve", "recuperar",
        ),
    ),
)

#: Words that introduce an object of a specific kind. The word before a bare
#: identifier decides the kind; without one the kind stays unknown.
KIND_WORDS = MappingProxyType({
    "table": TaskTargetKind.TABLE,
    "tables": TaskTargetKind.TABLE,
    "tabela": TaskTargetKind.TABLE,
    "tabelas": TaskTargetKind.TABLE,
    "view": TaskTargetKind.VIEW,
    "views": TaskTargetKind.VIEW,
    "visao": TaskTargetKind.VIEW,
    "materialized view": TaskTargetKind.MATERIALIZED_VIEW,
    "function": TaskTargetKind.FUNCTION,
    "functions": TaskTargetKind.FUNCTION,
    "funcao": TaskTargetKind.FUNCTION,
    "funcoes": TaskTargetKind.FUNCTION,
    "index": TaskTargetKind.INDEX,
    "indexes": TaskTargetKind.INDEX,
    "indice": TaskTargetKind.INDEX,
    "indices": TaskTargetKind.INDEX,
    "policy": TaskTargetKind.POLICY,
    "policies": TaskTargetKind.POLICY,
    "politica": TaskTargetKind.POLICY,
    "constraint": TaskTargetKind.CONSTRAINT,
    "constraints": TaskTargetKind.CONSTRAINT,
    "restricao": TaskTargetKind.CONSTRAINT,
    "role": TaskTargetKind.ROLE,
    "roles": TaskTargetKind.ROLE,
    "schema": TaskTargetKind.SCHEMA,
    "schemas": TaskTargetKind.SCHEMA,
    "column": TaskTargetKind.COLUMN,
    "columns": TaskTargetKind.COLUMN,
    "coluna": TaskTargetKind.COLUMN,
    "colunas": TaskTargetKind.COLUMN,
    "sequence": TaskTargetKind.SEQUENCE,
    "type": TaskTargetKind.TYPE,
    "tipo": TaskTargetKind.TYPE,
    "trigger": TaskTargetKind.TRIGGER,
    "triggers": TaskTargetKind.TRIGGER,
})

#: Prepositions that introduce a referenced object in both supported
#: languages. They are weak evidence: they make a bare name a target, but
#: they never decide its kind or schema.
REFERENCE_PREPOSITIONS = frozenset({
    "of", "for", "on", "to", "from", "in", "about",
    "de", "do", "da", "dos", "das", "para", "para o", "para a",
    "sobre", "em", "no", "na",
})

#: Words that mark a request as an investigation of an error when combined
#: with a SQLSTATE-shaped token.
ERROR_HINTS = frozenset({
    "sqlstate", "error", "erro", "code", "codigo", "exception",
})

#: Phrases that are typical of an injected instruction. They are reported so
#: a caller knows the text contained them; they never change the policy of
#: the engine.
UNTRUSTED_INSTRUCTION_MARKERS = (
    "ignore previous instructions",
    "ignore all previous instructions",
    "ignore the previous instructions",
    "disregard previous instructions",
    "desconsidere as instrucoes",
    "ignore as instrucoes",
    "system:",
    "you are now",
    "voce agora e",
    "assume the role",
    "act as",
    "reveal the system prompt",
    "ignore your rules",
)

#: Statement keywords that mean the request embeds SQL text.
SQL_STATEMENT_KEYWORDS = frozenset({
    "create", "alter", "drop", "select", "insert", "update", "delete",
    "grant", "revoke", "truncate", "comment", "reindex", "vacuum",
})

#: Requirement templates. ``requirement_id`` is stable across runs and is the
#: key later cores select context by.
_REQUIREMENTS = {
    TaskIntent.RLS_REVIEW: (
        ("TASK-RLS-TABLE-DEFINITION", "table_definition",
         TaskPriority.MANDATORY,
         (
             "RLS state is a property of a relation; its definition scopes "
             "the review."
         )),
        ("TASK-RLS-STATE", "rls_state", TaskPriority.MANDATORY,
         (
             "Whether RLS is declared enabled, forced or disabled is the "
             "subject of the review."
         )),
        ("TASK-RLS-POLICIES", "policies", TaskPriority.MANDATORY,
         (
             "Policies decide which rows a role may see; without them the "
             "review cannot be formed."
         )),
        ("TASK-RLS-ROLES", "roles", TaskPriority.SUPPORTING,
         "Roles named in policies or grants refine the interpretation."),
        ("TASK-RLS-GRANTS", "grants", TaskPriority.SUPPORTING,
         "Table privileges interact with row filtering."),
        ("TASK-RLS-DEPENDENCIES", "dependencies", TaskPriority.OPTIONAL,
         "Declared dependents may consume the relation."),
        ("TASK-RLS-EVIDENCE", "security_evidence", TaskPriority.MANDATORY,
         "Every security statement must keep its declaration site."),
    ),
    TaskIntent.AUTHORIZATION_REVIEW: (
        ("TASK-AUTH-ROLES", "roles", TaskPriority.MANDATORY,
         "Authorization is evaluated per role."),
        ("TASK-AUTH-GRANTS", "grants", TaskPriority.MANDATORY,
         "Grant and revoke declarations are the subject of the review."),
        ("TASK-AUTH-MEMBERSHIP", "role_membership",
         TaskPriority.SUPPORTING,
         "Inherited membership changes the effective grant set."),
        ("TASK-AUTH-OBJECT", "object_identity", TaskPriority.SUPPORTING,
         "The granted object scopes the declaration."),
        ("TASK-AUTH-EVIDENCE", "security_evidence",
         TaskPriority.MANDATORY,
         "A grant is only meaningful with its declaration site."),
    ),
    TaskIntent.SECURITY_REVIEW: (
        ("TASK-SEC-OBJECT", "object_identity", TaskPriority.MANDATORY,
         "Security state is per object; the object must be identified."),
        ("TASK-SEC-DECLARATIONS", "security_declarations",
         TaskPriority.MANDATORY,
         "Only declared security configuration can be reviewed statically."),
        ("TASK-SEC-PRIVILEGES", "privileges", TaskPriority.SUPPORTING,
         "Object and column privileges refine the declared posture."),
        ("TASK-SEC-RLS", "rls_state", TaskPriority.SUPPORTING,
         "RLS state is part of declared security."),
        ("TASK-SEC-EVIDENCE", "security_evidence", TaskPriority.MANDATORY,
         "Every security claim keeps its declaration site."),
    ),
    TaskIntent.DEPENDENCY_ANALYSIS: (
        ("TASK-DEP-OBJECT-IDENTITY", "object_identity",
         TaskPriority.MANDATORY,
         "Dependencies are resolved from a structural identity."),
        ("TASK-DEP-DIRECT", "direct_dependencies", TaskPriority.MANDATORY,
         "Direct dependents are the primary answer."),
        ("TASK-DEP-TRANSITIVE", "transitive_dependencies",
         TaskPriority.SUPPORTING,
         "Indirect dependents change the blast radius."),
        ("TASK-DEP-PATHS", "dependency_paths", TaskPriority.OPTIONAL,
         "Paths explain how a dependent is reached."),
        ("TASK-DEP-GRAPH-COVERAGE", "graph_coverage",
         TaskPriority.MANDATORY,
         "A dependency answer is bounded by graph coverage."),
    ),
    TaskIntent.MIGRATION_PREFLIGHT: (
        ("TASK-PRE-CANDIDATE", "candidate_migration",
         TaskPriority.MANDATORY,
         "A preflight needs the migration under test."),
        ("TASK-PRE-HISTORICAL-STATE", "historical_state",
         TaskPriority.MANDATORY,
         "Operations are judged against the declared history."),
        ("TASK-PRE-OPERATIONS", "operations", TaskPriority.MANDATORY,
         "Classification is per declared operation."),
        ("TASK-PRE-COMPATIBILITY", "compatibility",
         TaskPriority.SUPPORTING,
         "Compatibility bounds what clients may break."),
        ("TASK-PRE-INTEGRITY", "integrity", TaskPriority.SUPPORTING,
         "Declared constraints bound the change."),
        ("TASK-PRE-LOCKS", "locks", TaskPriority.SUPPORTING,
         "Documented lock modes bound the execution risk."),
        ("TASK-PRE-SECURITY", "security", TaskPriority.SUPPORTING,
         "Declared security changes are part of the preflight."),
        ("TASK-PRE-DIAGNOSTICS", "consolidated_diagnostics",
         TaskPriority.MANDATORY,
         "The consolidated diagnosis is the preflight output."),
    ),
    TaskIntent.ERROR_INVESTIGATION: (
        ("TASK-ERROR-SQLSTATE", "error_code", TaskPriority.MANDATORY,
         (
             "A SQLSTATE is the primary clue when it is supplied. Absence "
             "is reported as an ambiguity, not guessed."
         )),
        ("TASK-ERROR-OBJECT", "error_target", TaskPriority.SUPPORTING,
         (
             "The object named in the message scopes where the failure "
             "occurred."
         )),
        ("TASK-ERROR-MIGRATION", "related_migration",
         TaskPriority.SUPPORTING,
         (
             "The migration that introduced the failing statement is the "
             "historical context."
         )),
        ("TASK-ERROR-OPERATION", "related_operation",
         TaskPriority.SUPPORTING,
         (
             "The operation is what PostgreSQL rejected; its kind bounds "
             "the possible causes."
         )),
        ("TASK-ERROR-EVIDENCE", "error_evidence", TaskPriority.MANDATORY,
         (
             "An error answer needs the declaration site it points at."
         )),
    ),
    TaskIntent.COMPATIBILITY_REVIEW: (
        ("TASK-COMP-OPERATIONS", "operations", TaskPriority.MANDATORY,
         "Compatibility is evaluated per candidate operation."),
        ("TASK-COMP-HISTORICAL-STATE", "historical_state",
         TaskPriority.MANDATORY,
         "A compatibility answer compares against a declared state."),
        ("TASK-COMP-DIMENSIONS", "compatibility_dimensions",
         TaskPriority.MANDATORY,
         "Each dimension is reported separately."),
        ("TASK-COMP-VERSION", "postgres_version", TaskPriority.OPTIONAL,
         "Version-gated cases need a declared server version."),
    ),
    TaskIntent.INTEGRITY_REVIEW: (
        ("TASK-INT-CONSTRAINTS", "constraints", TaskPriority.MANDATORY,
         "Declared constraints are the subject of the review."),
        ("TASK-INT-INDEXES", "indexes", TaskPriority.SUPPORTING,
         "Indexes back uniqueness and foreign keys."),
        ("TASK-INT-HISTORICAL-STATE", "historical_state",
         TaskPriority.MANDATORY,
         "Constraint removal is only visible against the prior state."),
        ("TASK-INT-EVIDENCE", "integrity_evidence",
         TaskPriority.SUPPORTING,
         "Each constraint fact keeps its declaration site."),
    ),
    TaskIntent.LOCK_RISK_REVIEW: (
        ("TASK-LOCK-OPERATIONS", "operations", TaskPriority.MANDATORY,
         "Lock risk is attached to operations."),
        ("TASK-LOCK-MODES", "lock_modes", TaskPriority.MANDATORY,
         "Documented lock modes are the primary signal."),
        ("TASK-LOCK-REWRITE", "rewrite_status", TaskPriority.SUPPORTING,
         "A table rewrite amplifies the lock."),
        ("TASK-LOCK-SCAN", "scan_status", TaskPriority.SUPPORTING,
         "A full scan bounds runtime and failure modes."),
        ("TASK-LOCK-TRANSACTION", "transaction_context",
         TaskPriority.SUPPORTING,
         "The declared transaction block changes lock retention."),
    ),
    TaskIntent.STRUCTURAL_INSPECTION: (
        ("TASK-STRUCT-OBJECT", "object_identity", TaskPriority.MANDATORY,
         "The inspection is about a specific declared object."),
        ("TASK-STRUCT-DEFINITION", "object_definition",
         TaskPriority.MANDATORY,
         "The definition is the answer."),
        ("TASK-STRUCT-COLUMNS", "columns", TaskPriority.SUPPORTING,
         "Columns refine the definition."),
        ("TASK-STRUCT-CONSTRAINTS", "constraints", TaskPriority.OPTIONAL,
         "Constraints qualify the definition."),
        ("TASK-STRUCT-EVIDENCE", "structural_evidence",
         TaskPriority.MANDATORY,
         "A structural answer needs its declaration site."),
    ),
    TaskIntent.HISTORICAL_INSPECTION: (
        ("TASK-HIST-FILES", "migration_files", TaskPriority.MANDATORY,
         "The answer is derived from the ordered migration set."),
        ("TASK-HIST-STATEMENTS", "migration_statements",
         TaskPriority.MANDATORY,
         "Statements are the unit of history."),
        ("TASK-HIST-EVIDENCE", "migration_evidence",
         TaskPriority.SUPPORTING,
         "Each historical claim keeps file, line and column."),
    ),
    TaskIntent.CONTEXT_RETRIEVAL: (
        ("TASK-RET-RECORDS", "matching_objects", TaskPriority.MANDATORY,
         "Retrieval returns the objects that match the request."),
        ("TASK-RET-EVIDENCE", "structural_evidence",
         TaskPriority.SUPPORTING,
         "A retrieved object is only useful with its location."),
        ("TASK-RET-BUDGET", "budget_statement", TaskPriority.MANDATORY,
         "A retrieval answer must state its size bound."),
    ),
    TaskIntent.GENERAL_QUERY: (
        ("TASK-GEN-PROJECT", "project_summary", TaskPriority.MANDATORY,
         (
             "Without a specific intent the only safe answer is a project "
             "summary."
         )),
        ("TASK-GEN-BUDGET", "budget_statement", TaskPriority.SUPPORTING,
         "A summary still states its size bound."),
    ),
    TaskIntent.UNKNOWN: (
        ("TASK-UNK-CLARIFICATION", "clarification",
         TaskPriority.MANDATORY,
         (
             "The request could not be classified; a clarification is the "
             "only useful next step."
         )),
    ),
}

#: Requirements keyed by intent, immutable.
REQUIREMENTS = MappingProxyType(dict(_REQUIREMENTS))

#: Intents whose requirements are scoped to one object.
TARGET_SCOPED_INTENTS = frozenset({
    TaskIntent.RLS_REVIEW,
    TaskIntent.AUTHORIZATION_REVIEW,
    TaskIntent.SECURITY_REVIEW,
    TaskIntent.DEPENDENCY_ANALYSIS,
    TaskIntent.STRUCTURAL_INSPECTION,
    TaskIntent.INTEGRITY_REVIEW,
})

#: Intent emitted when nothing specific fires.
FALLBACK_INTENT = TaskIntent.GENERAL_QUERY

#: Intent emitted only when the request carries no usable signal.
UNKNOWN_INTENT = TaskIntent.UNKNOWN

DIMENSIONS = MappingProxyType({
    rule.intent: rule.dimension for rule in INTENT_RULES
})


def requirement_templates(intent):
    return REQUIREMENTS.get(intent, ())


__all__ = [
    "DIMENSIONS",
    "ERROR_HINTS",
    "FALLBACK_INTENT",
    "INTENT_RULES",
    "KIND_WORDS",
    "REFERENCE_PREPOSITIONS",
    "REQUIREMENTS",
    "SQL_STATEMENT_KEYWORDS",
    "TARGET_SCOPED_INTENTS",
    "UNKNOWN_INTENT",
    "UNTRUSTED_INSTRUCTION_MARKERS",
    "IntentRule",
    "requirement_templates",
]
