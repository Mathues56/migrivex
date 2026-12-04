"""Migrivex Evaluation Framework.

Measures the six existing engines against pinned real datasets and synthetic
scenarios. This package is *evaluation only*: it calls the engines, it never
modifies them, never adds a seventh engine, never executes SQL and never
contacts a database.

Layout:

- ``model`` — immutable records (dataset, scenario, ground truth, observation)
- ``registry`` — loads manifests, ground truth and scenarios from disk
- ``metrics`` — correctness, evidence and performance metrics
- ``runners`` — one runner per engine plus the CI action
- ``report`` — JSON, Markdown and CSV generation
"""

__all__ = ["__version__"]

__version__ = "1.0"
