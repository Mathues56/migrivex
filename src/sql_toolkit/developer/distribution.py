"""Installed distribution metadata (Phase 01).

Reads only what the installed distribution declares — no network, no PyPI
query. A missing or partial metadata set is reported as such rather than
guessed. PyPI availability is deliberately out of scope here; publishing is a
later, separately authorised step.
"""

import importlib.metadata

from .model import DistributionInfo


def _metadata(name="migrivex"):
    try:
        return importlib.metadata.metadata(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    except (OSError, ValueError):
        return None


def _entry_points(name="migrivex"):
    try:
        entries = importlib.metadata.entry_points()
    except (OSError, ValueError):
        return ()

    try:
        selected = entries.select(group="console_scripts", name=None)
    except AttributeError:
        selected = [
            item for item in entries
            if getattr(item, "group", None) == "console_scripts"
        ]

    results = []

    for item in selected:
        if item.name in ("migrivex", "migrivex-mcp"):
            results.append((item.name, item.value))

    return tuple(sorted(results))


def build_distribution_info(name="migrivex"):
    """Return :class:`DistributionInfo` from installed metadata."""

    meta = _metadata(name)

    if meta is None:
        import sql_toolkit

        return DistributionInfo(
            name=name,
            version=getattr(sql_toolkit, "__version__", "unknown"),
            metadata_ok=False,
            reasons=(
                (
                    "No installed distribution metadata; running from a "
                    "source checkout."
                ),
            ),
        )

    requires_python = meta.get("Requires-Python")
    license_value = meta.get("License")

    if not license_value:
        classifiers = meta.get_all("Classifier") or ()

        for classifier in classifiers:
            if classifier.startswith("License ::"):
                license_value = classifier.split("::")[-1].strip()
                break

    dependencies = tuple(sorted(
        requirement
        for requirement in (meta.get_all("Requires-Dist") or ())
        if "extra ==" not in requirement
    ))

    optional = tuple(sorted(
        requirement
        for requirement in (meta.get_all("Requires-Dist") or ())
        if "extra ==" in requirement
    ))

    reasons = []

    if not requires_python:
        reasons.append("Requires-Python is not declared")

    return DistributionInfo(
        name=meta.get("Name", name),
        version=meta.get("Version", "unknown"),
        requires_python=requires_python,
        entry_points=_entry_points(name),
        dependencies=dependencies,
        optional_dependencies=optional,
        license=license_value,
        metadata_ok=not reasons,
        reasons=tuple(reasons),
    )


__all__ = [
    "build_distribution_info",
]
