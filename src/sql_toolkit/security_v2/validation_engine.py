"""Orchestrate historical security analysis without SQL execution."""

from dataclasses import replace

from .change_engine import SecurityChangeEngine
from .change_model import ChangeLimits
from .diagnostic_model import (
    DiagnosticBatch,
    DiagnosticLimits,
    DiagnosticSource,
)
from .diagnostic_serialization import (
    DiagnosticResponseLimitError,
    serialize_report,
)
from .diagnostics import DiagnosticCollector, batch_from_report
from .limits import ResourceBudget, SecurityLimits
from .object_adapter import ObjectSecurityAstAdapter
from .object_rules import ObjectSecurityValidator
from .rls_validation import RlsSemanticValidator, ValidationLimits
from .state import SecurityStateRegistry
from .supabase_context import SupabaseContext
from .supabase_security import (
    SupabaseReviewLimits,
    SupabaseSecurityEngine,
)
from .validation_contract import validate_response
from .validation_model import (
    MigrationSource,
    SecurityValidationResult,
    ValidationCoverage,
    ValidationOptions,
    ValidationStatus,
)


class SecurityValidationEngine:
    """Each review owns an independent historical state."""

    def __init__(
        self,
        options=None,
        security_limits=None,
        context=None,
    ):
        self.options = (
            ValidationOptions()
            if options is None
            else options
        )

        self.security_limits = (
            SecurityLimits()
            if security_limits is None
            else security_limits
        )

        self.context = (
            SupabaseContext()
            if context is None
            else context
        )

        if not isinstance(self.options, ValidationOptions):
            raise TypeError("ValidationOptions required")

        if not isinstance(self.security_limits, SecurityLimits):
            raise TypeError("SecurityLimits required")

        if not isinstance(self.context, SupabaseContext):
            raise TypeError("SupabaseContext required")

    def review(self, migrations):
        if not isinstance(migrations, tuple):
            raise TypeError("Immutable migration sources required")

        budget = ResourceBudget(self.security_limits)

        diagnostic_budget = ResourceBudget(
            replace(
                self.security_limits,
                max_findings=min(
                    self.security_limits.max_findings,
                    self.options.max_findings,
                ),
            )
        )

        adapter = ObjectSecurityAstAdapter(
            SecurityStateRegistry(budget)
        )

        reasons = set()
        filenames = set()
        batches = []

        attempted = 0
        analyzed = 0
        statements_seen = 0
        statements_applied = 0
        work_reserved = 0

        remaining_work = self.options.max_analysis_work

        for migration in migrations:
            if attempted >= self.security_limits.max_files:
                reasons.add("migration_file_limit")
                break

            if not isinstance(migration, MigrationSource):
                raise TypeError("MigrationSource required")

            if migration.filename in filenames:
                reasons.add("duplicate_migration_filename")
                break

            filenames.add(migration.filename)
            attempted += 1

            if len(migration.source) > budget.remaining("bytes"):
                reasons.add("migration_byte_limit")
                break

            report = adapter.ingest(
                migration.source,
                migration.filename,
            )

            statements_seen += report.statements_seen
            statements_applied += report.statements_applied

            if not report.coverage_complete:
                reasons.update(report.reasons)
                reasons.add("ingestion_incomplete")
                break

            analyzed += 1

        if not migrations:
            reasons.add("no_migrations")

        if migrations and statements_seen == 0:
            reasons.add("no_statements")

        if analyzed != len(migrations):
            reasons.add("migration_coverage_incomplete")

        reasons.update(budget.truncation_reasons)

        ingestion_complete = not reasons

        def skip(source, reason):
            batches.append(
                DiagnosticBatch(
                    source=source,
                    entries=(),
                    complete=False,
                    reasons=(reason,),
                )
            )

        def reserve_work(amount):
            nonlocal remaining_work, work_reserved

            if amount > remaining_work:
                reasons.add("analysis_work_limit")
                return False

            remaining_work -= amount
            work_reserved += amount
            return True

        if ingestion_complete:
            relation_count = adapter.registry.active_count
            policy_count = adapter.policies.active_count

            # The existing RLS validator scans the entire
            # policy registry for each relation.
            rls_work = relation_count * (1 + policy_count)

            if reserve_work(rls_work):
                validator = RlsSemanticValidator(
                    adapter,
                    diagnostic_budget=diagnostic_budget,
                )

                for relation in (
                    adapter.registry.active_relations()
                ):
                    report = validator.validate(
                        relation.identity.schema,
                        relation.identity.name,
                        ValidationLimits(
                            max_examined=policy_count,
                            max_findings=self.options.max_findings,
                        ),
                    )

                    batches.append(
                        batch_from_report(
                            DiagnosticSource.RLS,
                            report,
                        )
                    )

                    if not diagnostic_budget.complete:
                        break

                if relation_count == 0:
                    batches.append(
                        DiagnosticBatch(
                            DiagnosticSource.RLS,
                            (),
                            True,
                        )
                    )

            else:
                skip(
                    DiagnosticSource.RLS,
                    "analysis_work_limit",
                )

            object_work = adapter.objects.active_count

            if reserve_work(object_work):
                report = ObjectSecurityValidator(
                    adapter,
                    diagnostic_budget=diagnostic_budget,
                ).validate(
                    max_examined=object_work,
                    max_findings=self.options.max_findings,
                )

                batches.append(
                    batch_from_report(
                        DiagnosticSource.OBJECT,
                        report,
                    )
                )

            else:
                skip(
                    DiagnosticSource.OBJECT,
                    "analysis_work_limit",
                )

            if self.context.is_supabase:
                supabase_work = (
                    relation_count
                    + adapter.authorization.active_role_count
                    + policy_count
                    + object_work
                    + adapter.privileges.count
                )

                if reserve_work(supabase_work):
                    report = SupabaseSecurityEngine(
                        adapter,
                        self.context,
                        diagnostic_budget=diagnostic_budget,
                    ).review(
                        SupabaseReviewLimits(
                            max_examined=supabase_work + 1,
                            max_findings=self.options.max_findings,
                        )
                    )

                    batches.append(
                        batch_from_report(
                            DiagnosticSource.SUPABASE,
                            report,
                        )
                    )

                else:
                    skip(
                        DiagnosticSource.SUPABASE,
                        "analysis_work_limit",
                    )

            change_work = (
                adapter.registry.history_count
                + len(adapter.authorization._role_history)
                + adapter.authorization.membership_count
                + adapter.privileges.count
                + adapter.policies.history_count
                + adapter.objects.history_count
            )

            if reserve_work(change_work):
                report = SecurityChangeEngine(
                    adapter,
                    diagnostic_budget=diagnostic_budget,
                ).review(
                    ChangeLimits(
                        max_examined=change_work,
                        max_findings=self.options.max_findings,
                    )
                )

                batches.append(
                    batch_from_report(
                        DiagnosticSource.CHANGE,
                        report,
                    )
                )

            else:
                skip(
                    DiagnosticSource.CHANGE,
                    "analysis_work_limit",
                )

        required = (
            DiagnosticSource.RLS,
            DiagnosticSource.OBJECT,
            DiagnosticSource.CHANGE,
        )

        if self.context.is_supabase:
            required += (DiagnosticSource.SUPABASE,)

        limits = DiagnosticLimits(
            max_examined=remaining_work,
            max_findings=min(
                self.options.max_findings,
                self.security_limits.max_findings,
            ),
            max_response_bytes=min(
                self.options.max_response_bytes,
                self.security_limits.max_response_bytes,
            ),
        )

        diagnostics = DiagnosticCollector(limits).collect(
            tuple(batches),
            required_sources=required,
        )

        reasons.update(diagnostics.reasons)
        reasons.update(
            diagnostic_budget.truncation_reasons
        )

        work_reserved += diagnostics.examined
        reasons.update(budget.truncation_reasons)

        if reasons:
            diagnostics = replace(
                diagnostics,
                complete=False,
                reasons=tuple(sorted(reasons)),
            )

        response = None
        contract_valid = False

        try:
            candidate = serialize_report(
                diagnostics,
                limits,
            )

            violations = validate_response(
                candidate,
                limits.max_response_bytes,
            )

            if violations:
                reasons.update(violations)

            else:
                response = candidate
                contract_valid = True

        except DiagnosticResponseLimitError:
            reasons.add("response_metadata_limit")

        if response is not None:
            import json

            payload = json.loads(response)
            reasons.update(payload["reasons"])

        if not migrations:
            status = ValidationStatus.EMPTY

        elif reasons:
            status = ValidationStatus.PARTIAL

        else:
            status = ValidationStatus.ANALYZED

        coverage = ValidationCoverage(
            files_received=len(migrations),
            files_attempted=attempted,
            files_analyzed=analyzed,
            statements_seen=statements_seen,
            statements_applied=statements_applied,
            analysis_work_reserved=work_reserved,
            reasons=tuple(sorted(reasons)),
        )

        return SecurityValidationResult(
            status=status,
            coverage=coverage,
            diagnostics=diagnostics,
            response=response,
            contract_valid=contract_valid,
        )
