"""BM25 lexical ranking for Context Optimizer V3, Core 02.

The implementation is a plain BM25 with the standard Robertson/Sparck Jones
IDF variant:

    IDF(t) = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))

    BM25(D, Q) = sum over t in Q of
        IDF(t) * f(t, D) * (k1 + 1)
        / (f(t, D) + k1 * (1 - b + b * len(D) / avgdl))

``k1 = 1.2`` and ``b = 0.75`` are experimental defaults, not proven optima.
A BM25 score is a relevance score, never a probability.

Tokenization here is *lexical only*. It is deliberately separate from SQL
identity resolution: it folds case and splits identifiers, which is right for
matching words and wrong for deciding whether two objects are the same. A
quoted identifier's exact spelling is still recorded in the unit identity by
Core 01 and by the corpus; this module never rewrites it.
"""

import math
import re

from .relevance_model import RelevanceLimits
from .task_model import TaskIntent

#: A linear lexical scanner: word characters, plus the dot and underscore that
#: appear inside PostgreSQL identifiers.
_TERM = re.compile(r"[^\W_]+(?:[._$][^\W_]+)*")

#: Very common words that carry no ranking signal. Kept small on purpose: an
#: aggressive stop list hides real object names.
_STOPWORDS = frozenset({
    "a", "an", "the", "of", "for", "to", "in", "on", "at", "by", "with",
    "from", "and", "or", "is", "are", "be", "this", "that", "these",
    "those", "it", "its", "as", "about",
    "o", "os", "um", "uma", "de", "do", "da", "dos", "das",
    "em", "no", "na", "nos", "nas", "para", "por", "com", "sem", "e",
    "ou", "que", "qual", "quais", "como",
})

#: Task intent words are query terms, but they describe the *task*, not any
#: object, so they are dropped from the query bag to avoid ranking every
#: table equally just because the request said "review".
_INTENT_WORDS = frozenset({
    "review", "revise", "analyze", "analyse", "investigate", "investigue",
    "find", "encontre", "explain", "explique", "check", "verifique",
    "show", "mostre", "describe", "descreva", "list", "liste",
    "policies", "policy", "politicas", "politica", "rls", "grants",
    "grant", "dependencies", "dependency", "dependencias", "impact",
    "impacto", "security", "seguranca", "migration", "migrations",
    "migracao", "migracoes", "latest", "ultima", "history", "historico",
    "context", "contexto", "constraints", "constraint", "restricoes",
    "lock", "locks", "error", "erro", "erros", "what", "which", "quais",
    "wrong", "errado", "related", "relacionadas", "table", "tabela",
    "column", "coluna", "columns", "colunas", "view", "function",
})


class LexicalRankerError(ValueError):
    """A BM25 parameter or input violated the contract."""


def validate_parameters(k1=1.2, b=0.75):
    """Validate BM25 parameters. Returns ``(k1, b)`` as floats."""

    for name, value in (("k1", k1), ("b", b)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise LexicalRankerError(f"{name} must be a number")

        if not math.isfinite(value):
            raise LexicalRankerError(f"{name} must be finite")

    if k1 < 0:
        raise LexicalRankerError("k1 must be non-negative")

    if not 0.0 <= b <= 1.0:
        raise LexicalRankerError("b must be between 0 and 1")

    return float(k1), float(b)


def tokenize(text):
    """Return folded lexical tokens for ``text``.

    ``snake_case`` and qualified names yield both the whole token and its
    parts, so ``public.orders`` matches a request that says ``orders``.
    """

    if not isinstance(text, str):
        return ()

    tokens = []

    for match in _TERM.finditer(text.lower()):
        token = match.group(0).strip("._$")

        if not token:
            continue

        tokens.append(token)

        for part in re.split(r"[._$]+", token):
            if part and part != token:
                tokens.append(part)

    return tuple(tokens)


def query_terms(text_or_classification, *, drop_intent_words=True):
    """Return the query bag for one request.

    Accepts either raw text or a Core 01 classification. Duplicated terms
    collapse: BM25 treats the query as a set of terms, and the *document*
    frequency already rewards repetition where it matters.
    """

    if isinstance(text_or_classification, str):
        source = text_or_classification
    else:
        source = text_or_classification.normalized or ""

    terms = []

    for token in tokenize(source):
        if token in _STOPWORDS:
            continue

        if drop_intent_words and token in _INTENT_WORDS:
            continue

        if token not in terms:
            terms.append(token)

    return tuple(terms)


def target_terms(classification):
    """Terms that name an object explicitly, taken from Core 01 targets."""

    terms = []

    for target in classification.targets:
        if target.schema is not None:
            terms.append(f"{target.schema}.{target.name}".lower())

        terms.append(target.name.lower())

        if target.column is not None:
            terms.append(target.column.lower())
            terms.append(
                f"{target.name}.{target.column}".lower()
            )

    return tuple(dict.fromkeys(terms))


class LexicalRanker:
    """BM25 over the candidate corpus."""

    def __init__(self, k1=1.2, b=0.75):
        self.k1, self.b = validate_parameters(k1, b)

    # -- public API -----------------------------------------------------

    def rank(self, units, query, *, limits=None, intent_terms=()):
        """Return ``(ranking, scores, statistics)``.

        ``ranking`` is a tuple of identity keys, best first. ``scores`` is a
        tuple of ``(key, score)`` pairs. ``statistics`` carries the corpus
        size, average length and the reason the run was truncated, if it was.
        """

        limits = RelevanceLimits() if limits is None else limits

        if not isinstance(limits, RelevanceLimits):
            raise TypeError("RelevanceLimits required")

        documents = []
        document_terms = []

        for unit in units:
            if not unit.searchable:
                continue

            tokens = tokenize(unit.search_text)

            if not tokens:
                continue

            documents.append(unit)
            document_terms.append(tokens)

        if not documents:
            return (), (), {
                "documents": 0,
                "average_length": 0.0,
                "truncated": bool(units),
            }

        total_length = sum(len(tokens) for tokens in document_terms)
        average_length = total_length / len(documents)

        all_terms = tuple(
            dict.fromkeys(
                term for tokens in document_terms for term in tokens
            )
        )

        if len(all_terms) > limits.max_terms:
            all_terms = all_terms[:limits.max_terms]
            truncated = True
        else:
            truncated = False

        postings = {}

        for term in all_terms:
            entries = []

            for index, tokens in enumerate(document_terms):
                frequency = tokens.count(term)

                if frequency:
                    entries.append((index, frequency))

            postings[term] = tuple(entries)

        terms = tuple(dict.fromkeys(
            (*query, *intent_terms)
        ))

        scores = [0.0] * len(documents)
        document_count = len(documents)
        postings_examined = 0

        for term in terms:
            entries = postings.get(term)

            if not entries:
                continue

            postings_examined += len(entries)

            document_frequency = len(entries)
            idf = math.log(
                1.0
                + (document_count - document_frequency + 0.5)
                / (document_frequency + 0.5)
            )

            for index, frequency in entries:
                length = len(document_terms[index])
                normalizer = self.k1 * (
                    1.0 - self.b
                    + self.b * length / average_length
                )

                scores[index] += (
                    idf
                    * frequency
                    * (self.k1 + 1.0)
                    / (frequency + normalizer)
                )

        ranked = [
            (documents[index].identity_key(), score)
            for index, score in enumerate(scores)
            if score > 0.0
        ]

        # Highest score first; ties break on the identity key so two runs
        # always agree.
        ranked.sort(key=lambda item: (-item[1], item[0]))

        ranking = tuple(key for key, _ in ranked)
        score_pairs = tuple(
            (key, float(score)) for key, score in ranked
        )

        return ranking, score_pairs, {
            "documents": document_count,
            "average_length": average_length,
            "terms_indexed": len(all_terms),
            "postings_examined": postings_examined,
            "truncated": truncated or postings_examined > limits.max_postings,
            "parameters": {"k1": self.k1, "b": self.b},
        }


def is_security_intent(intent):
    """Small helper kept here so the corpus and the engine agree."""

    return intent in (
        TaskIntent.RLS_REVIEW,
        TaskIntent.SECURITY_REVIEW,
        TaskIntent.AUTHORIZATION_REVIEW,
    )


__all__ = [
    "LexicalRanker",
    "LexicalRankerError",
    "query_terms",
    "target_terms",
    "tokenize",
    "validate_parameters",
]
