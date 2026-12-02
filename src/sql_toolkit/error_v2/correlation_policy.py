"""Correlation policy (Engine 06, Core 04).

Which sources a correlation examines depends on the reported condition. This
is data, not a rule that runs everything for every error: a specialized error
consults only the sources that can inform it.
"""

from .correlation_model import CorrelationSource

#: SQLSTATE -> the sources worth consulting. Anything omitted is deliberately
#: not consulted for that code.
POLICIES = {
    "42P01": ("ast", "graph", "context"),          # undefined_table
    "42703": ("ast", "graph", "context"),          # undefined_column
    "42883": ("ast", "graph", "context"),          # undefined_function
    "3F000": ("ast", "context"),                   # invalid_schema_name
    "42P07": ("ast", "preflight"),                 # duplicate_table
    "42701": ("ast", "preflight"),                 # duplicate_column
    "42710": ("ast", "preflight"),                 # duplicate_object
    "23502": ("ast", "graph"),                     # not_null_violation
    "23503": ("ast", "graph"),                     # foreign_key_violation
    "23505": ("ast", "graph"),                     # unique_violation
    "23514": ("ast", "graph"),                     # check_violation
    "23P01": ("ast", "graph"),                     # exclusion_violation
    "2BP01": ("graph",),                           # dependent_objects_still_exist
    "42501": ("security", "ast", "context"),       # insufficient_privilege
    "42804": ("ast", "preflight"),                 # datatype_mismatch
    "42846": ("ast", "preflight"),                 # cannot_coerce
    "22P02": ("ast",),                             # invalid_text_representation
    "22001": ("ast",),                             # string_data_right_truncation
    "22003": ("ast",),                             # numeric_value_out_of_range
    "42601": ("preflight",),                       # syntax_error
    "40001": (),                                   # serialization_failure
    "40P01": (),                                   # deadlock_detected
    "25P02": (),                                   # in_failed_sql_transaction
    "25001": (),                                   # active_sql_transaction
    "55P03": (),                                   # lock_not_available
    "57014": (),                                   # query_canceled
}

#: Class-level fallbacks when a code has no specific policy.
CLASS_POLICIES = {
    "42": ("ast", "graph", "context"),
    "23": ("ast", "graph"),
    "22": ("ast",),
    "3F": ("ast", "context"),
    "2B": ("graph",),
}


class CorrelationPolicy:
    """Select sources for a code, and report what stays unrun."""

    def sources_for(self, sqlstate):
        """Return the source names worth consulting for ``sqlstate``."""

        if sqlstate is None:
            return ()

        if sqlstate in POLICIES:
            return POLICIES[sqlstate]

        return CLASS_POLICIES.get(sqlstate[:2], ())

    def not_run(self, sqlstate, available):
        """Return ``(skipped, unavailable)``.

        ``skipped`` are sources the policy deliberately does not consult for
        this code. ``unavailable`` are sources the policy *would* consult but
        that the caller did not supply — an honest gap, not a silent skip.
        """

        wanted = set(self.sources_for(sqlstate))
        provided = set(available)

        skipped = tuple(
            name for name in (
                "ast", "graph", "security", "preflight", "context",
            )
            if name not in wanted
        )

        unavailable = tuple(
            name for name in (
                "ast", "graph", "security", "preflight", "context",
            )
            if name in wanted and name not in provided
        )

        return skipped, unavailable


def source_enum(name):
    return CorrelationSource(name)


__all__ = [
    "CLASS_POLICIES",
    "POLICIES",
    "CorrelationPolicy",
    "source_enum",
]
