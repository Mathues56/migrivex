"""Shared source-location intelligence for the pglast-based engines.

Empirical contract (verified against the installed pglast / PostgreSQL
server parser, see tests/test_regressions.py):

- ``RawStmt.stmt_location`` is a *character* offset into the decoded
  Python string, not a byte offset. A multibyte character before a
  statement shifts byte positions but not this offset.
- ``stmt_location`` points at the first character consumed by the
  parser, which is normally the whitespace and/or comment run that
  precedes the statement. Turning it straight into a line therefore
  yields the line of the preceding trivia, not of the statement.
- ``pglast.parser.scan()`` returns real lexer tokens with character
  ``start``/``end`` offsets (``end`` is inclusive). Comments appear as
  ``SQL_COMMENT`` (``--``) and ``C_COMMENT`` (``/* */``), including
  nested block comments and dollar-quoted bodies.

The engines must not guess SQL structure with regular expressions; they
use the parser for structure and the lexer for trivia. This module only
resolves *where* a statement begins.
"""

from .parser_backend import ParseError, get_backend

COMMENT_TOKENS = frozenset({"SQL_COMMENT", "C_COMMENT"})

MAX_TOKEN_COUNT = 500000


def line_column(source, offset):
    """Return 1-based (line, column) for a character offset.

    Columns count characters, not display columns: tabs count as one
    character, and a CRLF pair is treated as the single newline that
    starts the next line.
    """

    offset = max(0, min(offset, len(source)))
    line = source.count("\n", 0, offset) + 1
    line_start = source.rfind("\n", 0, offset) + 1

    return line, offset - line_start + 1


class SourceLocator:
    """Resolve statement positions in one source string.

    Tokenization is performed once; statements are located with a
    forward-only cursor because the parser emits them in source order.
    """

    def __init__(self, source):

        self.source = source
        self._tokens = None
        self._cursor = 0

        backend = get_backend()
        try:
            if backend.capabilities.scan:
                tokens = list(backend.scan(source))
            else:
                tokens = []
        except (ParseError, ValueError):
            tokens = []

        if len(tokens) > MAX_TOKEN_COUNT:
            tokens = []

        self._tokens = tokens

    def _first_significant(self, offset):

        tokens = self._tokens

        index = self._cursor

        while index < len(tokens) and tokens[index].start < offset:
            index += 1

        self._cursor = index

        probe = index

        while probe < len(tokens):

            token = tokens[probe]

            if token.name not in COMMENT_TOKENS:
                return token.start

            probe += 1

        return None

    def for_statement(self, raw):
        """Return the observed start of one ``RawStmt``.

        ``offset`` is the first significant token position when the
        lexer can find it, otherwise the parser's own ``stmt_location``
        (a documented, explicit fallback rather than invented precision).
        """

        reported = max(0, int(getattr(raw, "stmt_location", 0) or 0))

        resolved = self._first_significant(reported)

        if resolved is None:
            resolved = reported
            source = "stmt_location"

        else:
            source = "lexer_token"

        offset = max(0, min(resolved, len(self.source)))
        line, column = line_column(self.source, offset)

        return {
            "line": line,
            "column": column,
            "offset": offset,
            "reported_offset": reported,
            "location_source": source,
        }


def locate_statements(source):
    """Return one location dict per parsed statement, in source order."""

    locator = SourceLocator(source)

    return [
        locator.for_statement(raw)
        for raw in get_backend().parse(source)
    ]
