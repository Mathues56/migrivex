"""Bounded, deterministic parsing of one task request.

Two input modes share one tokenizer:

- free text (natural language, possibly with embedded SQL), and
- a structured request (a mapping), which takes priority over any textual
  inference when it is well formed.

The tokenizer is a small, linear scanner. It exists to separate identifiers
from words so the classifier never has to guess with a giant regular
expression. It is *not* a SQL parser: when the request embeds SQL, the SQL
itself is handed to the existing AST engine (Motor 01) so no second parser
is created.
"""

import re
import unicodedata
from dataclasses import dataclass, field

from ..parser_backend import ParseError, get_backend
from .limits import TaskV3Error
from .task_catalog import (
    SQL_STATEMENT_KEYWORDS,
    UNTRUSTED_INSTRUCTION_MARKERS,
)

#: A request larger than this is refused outright rather than truncated:
#: classification of half a sentence is not a smaller answer, it is a wrong
#: one. Larger, structured inputs are accepted up to the byte limit.
MAX_REQUEST_CHARACTERS = 16384
MAX_REQUEST_BYTES = 65536

#: Linear scanner: quoted identifier, qualified identifier, plain word,
#: number and punctuation. Every alternative is a fixed-width or possessive
#: class, so the scan is linear in the input length.
_TOKEN = re.compile(
    r'"(?P<quoted>(?:[^"]|"")*)"'
    r"|(?P<word>[^\W\d]\w*)"
    r"|(?P<number>\d+(?:\.\d+)?)"
    r"|(?P<dot>\.)"
    r"|(?P<other>[^\s])"
)

_IDENT_TAIL = re.compile(r"(?:_\$|\$)?\w+")

#: A PostgreSQL SQLSTATE is five characters: a digit or letter, then four
#: more. It is matched on the raw text because a class like ``42P01`` is not
#: a single word token.
_SQLSTATE_TOKEN = re.compile(r"\b(?=[0-9A-Z]*\d)[0-9A-Z]{5}\b")

_SQLSTATE_LEADS = frozenset({"sqlstate", "error", "erro", "code", "codigo"})

_STATEMENT_START = re.compile(
    r"(?:^|;)\s*(?:create|alter|drop|select|insert|update|delete|grant|"
    r"revoke|truncate|comment|reindex|vacuum)\b",
    re.IGNORECASE,
)

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_PT_MARKERS = frozenset({
    "para", "da", "do", "das", "dos", "uma", "com", "como", "qual",
    "quais", "relacionadas", "relacionados", "migracoes", "migracao",
    "tabela", "coluna", "traga", "mostre", "mostrar", "explicar",
    "explique", "analise", "analisar", "impacto", "seguranca",
    "investigue", "investigar", "sobre", "ultima", "ultimo", "verifique",
    "verificar", "politicas", "politica", "conceda", "revogue", "erro",
    "erros", "posso", "quero", "preciso", "esta", "estao",
})

_EN_MARKERS = frozenset({
    "the", "of", "for", "with", "and", "which", "what", "find", "show",
    "review", "analyze", "analyse", "investigate", "migration", "migrations",
    "table", "column", "policies", "grants", "errors", "error",
})


@dataclass(frozen=True, slots=True)
class Token:
    """One lexical unit with its exact position in the original request."""

    text: str
    folded: str
    offset: int
    end: int
    quoted: bool = False
    kind: str = "word"

    def is_identifier(self):
        return self.kind in ("word", "quoted")

    def is_sqlstate(self):
        return (
            self.kind == "word"
            and bool(_SQLSTATE_TOKEN.fullmatch(self.text))
            and any(char.isdigit() for char in self.text)
        )


@dataclass(frozen=True, slots=True)
class ParsedRequest:
    """A validated request, ready for classification."""

    mode: str
    text: str
    normalized: str
    language: str
    tokens: tuple[Token, ...]
    identifiers: tuple[tuple[str, ...], ...] = ()
    sqlstate: str | None = None
    embedded_sql: str | None = None
    embedded_sql_tokens: int = 0
    untrusted_markers: tuple[str, ...] = ()
    structured: dict = field(default_factory=dict)
    reasons: tuple[str, ...] = ()
    terms_examined: int = 0

    def __post_init__(self):
        if self.mode not in ("text", "structured"):
            raise TaskV3Error("Invalid request mode")

        if not isinstance(self.text, str):
            raise TaskV3Error("Request text must be a string")

        for name in ("tokens", "identifiers", "untrusted_markers", "reasons"):
            if not isinstance(getattr(self, name), tuple):
                raise TaskV3Error(f"{name} must be immutable")

        if self.language not in ("en", "pt", "unknown"):
            raise TaskV3Error("Invalid request language")


def fold_identifier(value):
    """PostgreSQL folding rule: unquoted identifiers are lower-cased."""

    return value.lower()


def strip_accents(value):
    decomposed = unicodedata.normalize("NFKD", value)

    return "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )


def _validate_text(text):
    if not isinstance(text, str):
        raise ValueError("Request must be a string")

    if _CONTROL.search(text):
        raise ValueError("Request contains control characters")

    if len(text) > MAX_REQUEST_CHARACTERS:
        raise ValueError("Request exceeds the character limit")

    encoded = text.encode("utf-8", errors="strict")

    if len(encoded) > MAX_REQUEST_BYTES:
        raise ValueError("Request exceeds the byte limit")

    if not text.strip():
        raise ValueError("Request is empty")

    return encoded


def tokenize(text):
    """Return the tokens of ``text`` in order.

    Quoted identifiers keep their exact spelling; plain words are folded for
    keyword matching. Positions refer to the original string, so evidence is
    always traceable.
    """

    tokens = []

    for match in _TOKEN.finditer(text):
        if match.group("quoted") is not None:
            inner = match.group("quoted").replace('""', '"')

            tokens.append(Token(
                text=inner,
                folded=inner,
                offset=match.start(),
                end=match.end(),
                quoted=True,
                kind="quoted",
            ))
            continue

        word = match.group("word")

        if word is not None:
            # ``customer_id`` is one PostgreSQL identifier. The word pattern
            # consumes ``customer``; absorbing an adjacent ``_``/``$`` run
            # keeps it whole without inventing a second tokenizer.
            end = match.end()

            while end < len(text) and text[end] in "_$":
                following = _IDENT_TAIL.match(text, end)

                if following is None:
                    break

                end = following.end()

            tokens.append(Token(
                text=text[match.start():end],
                folded=strip_accents(text[match.start():end]).lower(),
                offset=match.start(),
                end=end,
                kind="word",
            ))
            continue

        number = match.group("number")

        if number is not None:
            tokens.append(Token(
                text=number,
                folded=number,
                offset=match.start(),
                end=match.end(),
                kind="number",
            ))
            continue

        symbol = match.group("dot") or match.group("other")

        tokens.append(Token(
            text=symbol,
            folded=symbol,
            offset=match.start(),
            end=match.end(),
            kind="dot" if symbol == "." else "other",
        ))

    return tuple(tokens)


def _qualified_groups(tokens):
    """Group ``a.b.c`` runs into one identifier.

    Returns ``((parts), start, end)`` where ``parts`` is a tuple of
    ``(text, quoted)`` pairs. A dot is only absorbed when both neighbours are
    identifiers, so a sentence-ending period never joins a name.
    """

    groups = []
    index = 0

    while index < len(tokens):
        token = tokens[index]

        if not token.is_identifier():
            index += 1
            continue

        parts = [(token.text, token.quoted)]
        end = token.end
        cursor = index

        while (
            cursor + 2 < len(tokens)
            and tokens[cursor + 1].kind == "dot"
            and tokens[cursor + 2].is_identifier()
        ):
            following = tokens[cursor + 2]
            parts.append((following.text, following.quoted))
            end = following.end
            cursor += 2

        groups.append((tuple(parts), token.offset, end))
        index = cursor + 1

    return tuple(groups)


def _detect_sql(text):
    """Return the embedded SQL substring, or ``None``.

    Detection is lexical (a statement keyword at a statement boundary) and
    then confirmed by the real parser from Motor 01. If the parser rejects the
    text, the request is treated as natural language: a sentence that merely
    starts with ``drop`` is not claimed to be SQL.
    """

    if not _STATEMENT_START.search(text):
        return None

    try:
        get_backend()
    except ImportError:  # pragma: no cover - the package is a dependency
        return None

    try:
        statements = get_backend().parse(text)
    except (ParseError, ValueError, TypeError):
        return None

    count = len(statements)

    if not count:
        return None

    return text, count


def _detect_language(tokens):
    words = {token.folded for token in tokens if token.kind == "word"}

    portuguese = len(words & _PT_MARKERS)
    english = len(words & _EN_MARKERS)

    if portuguese > english:
        return "pt"

    if english > portuguese:
        return "en"

    if portuguese and english:
        return "unknown"

    return "unknown"


def _markers(tokens):
    normalized = " ".join(
        token.folded for token in tokens if token.is_identifier()
    )

    return tuple(
        marker for marker in UNTRUSTED_INSTRUCTION_MARKERS
        if marker in normalized
    )


def _looks_like_sql_state(text, tokens):
    """Return the declared SQLSTATE, or ``None``.

    The code is accepted when it directly follows a lead word such as
    ``SQLSTATE`` or ``error``, so a random five-character token in prose is
    not mistaken for one.
    """

    for match in _SQLSTATE_TOKEN.finditer(text):
        prefix = text[:match.start()].rstrip()
        previous = ""

        if prefix:
            previous = prefix.split()[-1].strip(".,;:()[]\"'").lower()
            previous = strip_accents(previous)

        if previous in _SQLSTATE_LEADS:
            return match.group(0).upper()

        if match.group(0).upper().startswith("P0"):
            return match.group(0).upper()

    return None


def parse_text(text):
    """Parse free-text request. Raises ``ValueError`` when unusable."""

    _validate_text(text)

    tokens = tokenize(text)
    statements = _detect_sql(text)

    embedded = None
    embedded_tokens = 0

    if statements is not None:
        embedded, embedded_tokens = statements
        sql_tokens = {
            token.folded for token in tokens
            if token.folded in SQL_STATEMENT_KEYWORDS
        }

        if sql_tokens and not _has_prose_around(text):
            # A request that is entirely SQL classifies nothing; keep it as
            # embedded SQL and let the classifier report it.
            pass

    return ParsedRequest(
        mode="text",
        text=text,
        normalized=" ".join(token.folded for token in tokens),
        language=_detect_language(tokens),
        tokens=tokens,
        identifiers=_qualified_groups(tokens),
        sqlstate=_looks_like_sql_state(text, tokens),
        embedded_sql=embedded,
        embedded_sql_tokens=embedded_tokens,
        untrusted_markers=_markers(tokens),
        terms_examined=sum(
            1 for token in tokens if token.is_identifier()
        ),
    )


def _has_prose_around(text):
    """True when the text contains words outside SQL statements."""

    return len(_STATEMENT_START.findall(text)) < len(
        [token for token in tokenize(text) if token.kind == "word"]
    )


_STRUCTURED_FIELDS = frozenset({
    "intent", "intents", "targets", "include_history",
    "include_dependencies", "sqlstate", "candidate", "migration",
    "postgres_version", "query", "text",
})

_TARGET_FIELDS = frozenset({
    "schema", "name", "kind", "column", "quoted", "parent",
})


def _require_optional_text(mapping, name):
    value = mapping.get(name)

    if value is None:
        return None

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid structured field: {name}")

    return value.strip()


def _require_optional_bool(mapping, name):
    value = mapping.get(name)

    if value is None:
        return None

    if type(value) is not bool:
        raise ValueError(f"Invalid structured field: {name}")

    return value


def parse_structured(request):
    """Validate and normalize a structured request.

    Unknown keys are rejected rather than ignored, so a client cannot smuggle
    a directive through an extra field. The mapping is never mutated and
    never executed.
    """

    if not isinstance(request, dict):
        raise ValueError("Structured request must be an object")

    unknown = set(request) - _STRUCTURED_FIELDS

    if unknown:
        raise ValueError(
            "Unknown structured field: " + sorted(unknown)[0]
        )

    if not request:
        raise ValueError("Structured request is empty")

    intents = request.get("intents")
    intent = request.get("intent")

    if intents is None and intent is None:
        intents = None
    elif intents is not None:
        if not isinstance(intents, (list, tuple)) or not intents:
            raise ValueError("Invalid structured field: intents")

        for item in intents:
            if not isinstance(item, str) or not item:
                raise ValueError("Invalid structured intent")

        intents = tuple(intents)
    else:
        if not isinstance(intent, str) or not intent:
            raise ValueError("Invalid structured field: intent")

        intents = (intent,)

    targets = request.get("targets")

    if targets is not None:
        if not isinstance(targets, (list, tuple)):
            raise ValueError("Invalid structured field: targets")

        normalized = []

        for item in targets:
            if not isinstance(item, dict):
                raise ValueError("Structured targets must be objects")

            extra = set(item) - _TARGET_FIELDS

            if extra:
                raise ValueError(
                    "Unknown target field: " + sorted(extra)[0]
                )

            name = item.get("name")

            if not isinstance(name, str) or not name.strip():
                raise ValueError("Structured target requires a name")

            schema = item.get("schema")

            if schema is not None and (
                not isinstance(schema, str) or not schema.strip()
            ):
                raise ValueError("Invalid structured target schema")

            kind = item.get("kind")

            if kind is not None and (
                not isinstance(kind, str) or not kind
            ):
                raise ValueError("Invalid structured target kind")

            column = item.get("column")

            if column is not None and (
                not isinstance(column, str) or not column
            ):
                raise ValueError("Invalid structured target column")

            quoted = item.get("quoted", False)

            if type(quoted) is not bool:
                raise ValueError("Invalid structured target quoting")

            parent = item.get("parent")

            if parent is not None and (
                not isinstance(parent, str) or not parent
            ):
                raise ValueError("Invalid structured target parent")

            normalized.append({
                "name": name.strip(),
                "schema": None if schema is None else schema.strip(),
                "kind": kind,
                "column": column,
                "quoted": quoted,
                "parent": parent,
            })

        targets = tuple(normalized)

    version = request.get("postgres_version")

    if version is not None and (
        type(version) is not int or not 90000 <= version <= 999999
    ):
        raise ValueError("Invalid structured field: postgres_version")

    return ParsedRequest(
        mode="structured",
        text="",
        normalized="",
        language="unknown",
        tokens=(),
        identifiers=(),
        sqlstate=(
            request.get("sqlstate").upper()
            if isinstance(request.get("sqlstate"), str)
            else None
        ),
        structured={
            "intents": intents,
            "targets": targets,
            "include_history": _require_optional_bool(
                request, "include_history"
            ),
            "include_dependencies": _require_optional_bool(
                request, "include_dependencies"
            ),
            "candidate": _require_optional_text(request, "candidate"),
            "migration": _require_optional_text(request, "migration"),
            "postgres_version": version,
        },
        terms_examined=len(targets or ()),
    )


__all__ = [
    "MAX_REQUEST_BYTES",
    "MAX_REQUEST_CHARACTERS",
    "ParsedRequest",
    "Token",
    "fold_identifier",
    "parse_structured",
    "parse_text",
    "strip_accents",
    "tokenize",
]
