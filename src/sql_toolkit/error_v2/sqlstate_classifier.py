"""SQLSTATE classification (Engine 06, Core 02).

Turns a parsed SQLSTATE into a catalogued condition, a class, or an honest
"unknown". It never infers a code that was not present, and it never presents
a code as a confirmed root cause.
"""

import re

from .error_model import ErrorField, ErrorRecord
from .sqlstate_catalog import (
    CATALOG_VERSION,
    EXTENSION_CLASSES,
    build_catalog,
)
from .sqlstate_model import (
    SQLStateClassification,
    SQLStateCondition,
    SQLStateKnowledge,
    SQLStateReport,
)

_FIVE = re.compile(r"^[0-9A-Z]{5}$")

#: Classes that are reserved for user/extension-defined codes.
_USER_CLASSES = frozenset({"P0"})


class SQLStateClassifier:
    """Classify a SQLSTATE against the verified catalog."""

    def __init__(self, catalog=None):
        if catalog is None:
            codes, classes = build_catalog()
        else:
            codes, classes = catalog

        self._codes = codes
        self._classes = classes

    @property
    def size(self):
        return len(self._codes)

    def classify_code(self, code):
        """Return a :class:`SQLStateCondition` for a raw code (or None)."""

        if not isinstance(code, str):
            return None

        normalized = code.strip().upper()

        if not _FIVE.match(normalized):
            # Preserve the offending text in a padded form that is clearly not
            # a real code, so the INVALID knowledge carries the raw input.
            padded = re.sub(r"[^0-9A-Z]", "", normalized)[:5].ljust(5, "?")

            return SQLStateCondition(
                sqlstate=padded,
                class_code=padded[:2],
                condition=None,
                category=None,
                knowledge=SQLStateKnowledge.INVALID,
            )

        class_code = normalized[:2]

        entry = self._codes.get(normalized)

        if entry is not None:
            return SQLStateCondition(
                sqlstate=normalized,
                class_code=class_code,
                condition=entry.condition,
                category=entry.category,
                knowledge=SQLStateKnowledge.KNOWN_CODE,
                specialized_support=entry.supported,
            )

        if class_code in _USER_CLASSES:
            return SQLStateCondition(
                sqlstate=normalized,
                class_code=class_code,
                condition=None,
                category=self._classes[class_code].category,
                knowledge=SQLStateKnowledge.USER_DEFINED,
            )

        if class_code in EXTENSION_CLASSES:
            return SQLStateCondition(
                sqlstate=normalized,
                class_code=class_code,
                condition=None,
                category=self._classes.get(
                    class_code,
                ).category if class_code in self._classes else None,
                knowledge=SQLStateKnowledge.EXTENSION,
            )

        if class_code in self._classes:
            return SQLStateCondition(
                sqlstate=normalized,
                class_code=class_code,
                condition=None,
                category=self._classes[class_code].category,
                knowledge=SQLStateKnowledge.KNOWN_CLASS,
            )

        return SQLStateCondition(
            sqlstate=normalized,
            class_code=class_code,
            condition=None,
            category=None,
            knowledge=SQLStateKnowledge.UNKNOWN,
        )

    def classify_record(self, record):
        """Return a :class:`SQLStateReport` for a parsed record, or None."""

        if not isinstance(record, ErrorRecord):
            raise TypeError("ErrorRecord required")

        raw = record.text_of(ErrorField.SQLSTATE)

        if raw is None:
            return SQLStateReport(
                classification=SQLStateClassification(condition=None),
                catalog_version=CATALOG_VERSION,
                catalog_size=len(self._codes),
                limitations=("no_sqlstate_present",),
            )

        condition = self.classify_code(raw)

        the_class = self._classes.get(condition.class_code)

        return SQLStateReport(
            classification=SQLStateClassification(
                condition=condition,
                the_class=the_class,
            ),
            catalog_version=CATALOG_VERSION,
            catalog_size=len(self._codes),
            limitations=(),
            resources={"codes_examined": 1},
        )


def classify_code(code, catalog=None):
    """Module-level convenience wrapper."""

    return SQLStateClassifier(catalog).classify_code(code)


__all__ = [
    "SQLStateClassifier",
    "classify_code",
]
