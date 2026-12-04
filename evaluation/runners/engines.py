"""Engine runners for evaluation.

Each runner calls one existing engine API against a project directory and
returns an :class:`~evaluation.model.EngineObservation` with structured facts
the metric layer consumes. Runners never modify engines and never execute SQL.

A runner that fails records the error and a :class:`DefectClass`; it never
silently reports success.
"""

import time
import traceback

from ..model import DefectClass, EngineObservation


def _observe(engine, dataset, call):
    start = time.perf_counter()

    try:
        facts = call()
        elapsed = (time.perf_counter() - start) * 1000
        return EngineObservation(
            engine=engine, dataset=dataset, ok=True, facts=facts,
            elapsed_ms=round(elapsed, 3),
        )
    except Exception as error:
        elapsed = (time.perf_counter() - start) * 1000
        return EngineObservation(
            engine=engine,
            dataset=dataset,
            ok=False,
            error=f"{type(error).__name__}: {error}",
            defect_class=_classify(error),
            elapsed_ms=round(elapsed, 3),
            facts={"traceback": traceback.format_exc(limit=2)},
        )


def _classify(error):
    name = type(error).__name__

    if name in ("ParseError", "ValueError", "RiskV2Error", "TaskV3Error"):
        return DefectClass.DATASET
    if name in ("OSError", "FileNotFoundError", "PermissionError"):
        return DefectClass.ENVIRONMENT
    return DefectClass.ENGINE


# -- Engine 01: PostgreSQL AST ----------------------------------------------


def run_ast(project_dir, dataset):
    """Extract structural objects from every migration file."""

    from sql_toolkit.postgres_ast import extract

    migrations = _migration_files(project_dir)

    def call():
        objects = []
        statement_types = {}
        coverage_full = set()
        coverage_limited = set()

        for path in migrations:
            source = path.read_text(
                encoding="utf-8-sig", errors="surrogateescape",
            )
            result = extract(source, path.name)

            objects.extend(result.get("objects", []))

            for kind in result.get("statement_types", {}):
                statement_types[kind] = statement_types.get(kind, 0) + 1

            coverage_full.update(result.get("coverage", {}).get("full", []))
            coverage_limited.update(
                result.get("coverage", {}).get("limited", [])
            )

        return {
            "objects": [
                {
                    "kind": item.get("kind"),
                    "name": item.get("name"),
                    "file": item.get("file"),
                    "line": item.get("line"),
                    "column": item.get("column"),
                }
                for item in objects
            ],
            "object_count": len(objects),
            "statement_types": statement_types,
            "coverage_full": sorted(coverage_full),
            "coverage_limited": sorted(coverage_limited),
            "files": len(migrations),
        }

    return _observe("ast", dataset, call)


def run_ast_malformed(project_dir, dataset, source, filename="malformed.sql"):
    """Feed malformed SQL and record whether the parser raises cleanly."""

    from sql_toolkit.postgres_ast import extract

    def call():
        try:
            extract(source, filename)
        except Exception as error:  # the raise itself is the observation
            return {
                "raised": True,
                "error_type": type(error).__name__,
                "clean": isinstance(error, ValueError) or "ParseError" in (
                    type(error).__name__
                ),
            }
        return {"raised": False, "clean": False}

    return _observe("ast", dataset, call)


# -- Engine 02: Dependency Graph --------------------------------------------


def run_graph(project_dir, dataset):
    """Build the structural dependency graph and report nodes and edges."""

    from sql_toolkit.dependency_graph_v2 import build_structured_graph

    project = str(project_dir)

    def call():
        graph, _registry, report = build_structured_graph(project)

        nodes = [
            {
                "kind": identity.kind,
                "schema": identity.schema,
                "name": identity.name,
                "subobject": identity.subobject,
            }
            for identity in graph.nodes
        ]
        edges = [
            {
                "source": _identity_key(edge.source),
                "target": _identity_key(edge.target),
                "relation": getattr(edge, "relation", None),
            }
            for edge in graph.edges
        ]

        return {
            "nodes": nodes,
            "node_count": len(nodes),
            "edges": edges,
            "edge_count": len(edges),
            "isolated": len(graph.isolated_nodes),
            "report": report,
        }

    return _observe("graph", dataset, call)


def _identity_key(identity):
    return (
        f"{identity.kind}:{identity.schema or ''}."
        f"{identity.name}"
        + (f".{identity.subobject}" if identity.subobject else "")
    )


# -- Engine 03: Security Intelligence ---------------------------------------


def run_security(project_dir, dataset, profile="unknown"):
    """Review declared security configuration."""

    from sql_toolkit.security_v2.mcp_adapter import security_review_v2

    project = str(project_dir)

    def call():
        payload = security_review_v2(project, profile=profile)
        findings = payload.get("findings") or []
        return {
            "status": payload.get("status"),
            "findings": [
                {
                    "rule_id": item.get("rule_id"),
                    "severity": item.get("severity"),
                    "subject": item.get("subject"),
                }
                for item in findings
                if isinstance(item, dict)
            ],
            "finding_count": len(findings),
            "limitations": payload.get("limitations") or [],
        }

    return _observe("security", dataset, call)


# -- Engine 04: Migration Preflight -----------------------------------------


def run_preflight(project_dir, dataset):
    """Run the consolidated preflight over the project's migrations."""

    from sql_toolkit.preflight_v2.mcp_adapter import preflight_v2

    project = str(project_dir)

    def call():
        payload = preflight_v2(project)
        return {
            "status": payload.get("status"),
            "candidate": payload.get("candidate"),
            "summary": payload.get("summary") or {},
            "findings": [
                {
                    "rule_id": item.get("rule_id"),
                    "severity": item.get("severity"),
                    "dimension": item.get("dimension"),
                    "subject": item.get("subject"),
                }
                for item in (payload.get("findings") or [])
                if isinstance(item, dict)
            ],
            "coverage_complete": payload.get("coverage_complete"),
        }

    return _observe("preflight", dataset, call)


# -- Engine 05: Context Optimizer -------------------------------------------


def run_context(project_dir, dataset, query, token_budget=2048):
    """Assemble a bounded context for a query and report size and evidence."""

    from sql_toolkit.context_v3 import ContextOptimizerV3, ContextOptions

    project = str(project_dir)
    options = ContextOptions(token_budget=token_budget)

    def call():
        text, document = ContextOptimizerV3().optimize_document(
            project, query, options=options,
        )
        return {
            "query": query,
            "bytes": len(text.encode("utf-8")),
            "status": document.get("status"),
            "evidence": _context_evidence(document),
            "requirements": document.get("requirements") or {},
            "budget": document.get("budget") or {},
            "cache": document.get("cache") or {},
            "text": text,
        }

    return _observe("context", dataset, call)


def _context_evidence(document):
    evidence = document.get("evidence") or []
    if isinstance(evidence, dict):
        return list(evidence.get("items") or evidence.keys())

    result = []
    for item in evidence:
        if isinstance(item, dict):
            result.append(item.get("id") or item.get("object") or str(item))
        else:
            result.append(str(item))
    return result


# -- Engine 06: Error Intelligence ------------------------------------------


def run_error(project_dir, dataset, message, sqlstate=None):
    """Diagnose one error message with project context.

    The engine accepts a structured mapping (``sqlstate`` + ``message``) or
    plain text. When ``sqlstate`` is supplied the mapping form is used, which
    is what the SQLSTATE catalog classifies; otherwise the text is passed
    verbatim. ``project_dir`` is accepted for signature symmetry but the
    engine diagnoses the message alone — it never opens the project's files
    for this call, so no context is fabricated.
    """

    from sql_toolkit.error_v2 import ErrorIntelligenceV2

    def call():
        error = (
            message if sqlstate is None
            else {"sqlstate": sqlstate, "message": message}
        )
        _text, document = ErrorIntelligenceV2().diagnose_document(error)
        return {
            "status": document.get("status"),
            "classification": document.get("classification"),
            "hypotheses": len(document.get("hypotheses") or []),
            "evidence": len(document.get("evidence") or []),
            "contradictions": len(document.get("contradictions") or []),
            "root_cause_verified": document.get("root_cause_verified"),
            "required_information": document.get("required_information") or [],
            "unknowns": list(document.get("limitations") or []),
        }

    return _observe("error", dataset, call)


def _migration_files(project_dir):
    from pathlib import Path

    root = Path(project_dir)

    for candidate in ("db/migrations", "supabase/migrations", "migrations"):
        directory = root / candidate
        if directory.is_dir():
            return sorted(
                path for path in directory.glob("*.sql")
                if path.is_file() and not path.is_symlink()
            )

    # Fall back to any *.sql under the project.
    return sorted(
        path for path in root.rglob("*.sql")
        if path.is_file() and not path.is_symlink()
    )


__all__ = [
    "run_ast",
    "run_ast_malformed",
    "run_context",
    "run_error",
    "run_graph",
    "run_preflight",
    "run_security",
]
