"""Provenance tracking across the Core 01-05 pipeline (Core 06).

For every object that appeared at some stage, this module records at which
stage it was first visible and at which stage it disappeared. That lets a
loss be attributed to the stage that actually caused it, instead of blaming
the last stage that happened to run.

Nothing here re-derives facts. It reads the reports the earlier cores
produced and compares their membership.
"""

from .evidence_model import Stage


class ProvenanceError(ValueError):
    """Invalid provenance input."""


class ProvenanceTracker:
    """Which stage each identity reached, and where it left the pipeline."""

    def __init__(self):
        self._first_seen = {}
        self._last_seen = {}
        self._stages = {}

    def observe(self, stage, identity_keys):
        """Record that ``identity_keys`` were present at ``stage``."""

        if not isinstance(stage, Stage):
            raise ProvenanceError("Stage required")

        keys = tuple(identity_keys)

        for key in keys:
            if not isinstance(key, tuple):
                raise ProvenanceError("Identity keys must be tuples")

            self._first_seen.setdefault(key, stage)
            self._last_seen[key] = stage
            self._stages.setdefault(key, []).append(stage)

    def first_seen(self, key):
        return self._first_seen.get(key)

    def last_seen(self, key):
        return self._last_seen.get(key)

    def stages(self, key):
        return tuple(self._stages.get(key, ()))

    def disappeared_at(self, key, final_keys):
        """The stage after which ``key`` was no longer present.

        If the key is in the final set, returns ``None``. Otherwise returns
        the stage following its last observation — where it was dropped.
        """

        if key in final_keys:
            return None

        last = self._last_seen.get(key)

        if last is None:
            return Stage.TASK

        return last

    def all_keys(self):
        return tuple(sorted(self._first_seen))

    def as_report(self):
        return {
            key: {
                "first": str(self._first_seen[key]),
                "last": str(self._last_seen[key]),
                "stages": [str(stage) for stage in self._stages[key]],
            }
            for key in sorted(self._first_seen)
        }


def stages_between(first, last):
    """Stages from ``first`` to ``last`` inclusive, in pipeline order."""

    order = list(Stage)

    try:
        start = order.index(first)
        end = order.index(last)
    except ValueError as error:
        raise ProvenanceError("Unknown stage") from error

    if start > end:
        return ()

    return tuple(order[start:end + 1])


__all__ = [
    "ProvenanceError",
    "ProvenanceTracker",
    "stages_between",
]
