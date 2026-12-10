"""PostgreSQL AST integration for historical RLS policies."""


from ..parser_backend import ast
from .authorization import Principal, PrincipalKind
from .default_adapter import DefaultPrivilegeAstAdapter
from .expressions import classify_expression
from .rls import (
    PolicyCommand,
    PolicyMode,
    PolicyRegistry,
)
from .state import StateStatus


class PolicyAstAdapter(DefaultPrivilegeAstAdapter):
    """Collect declared policy state without executing SQL."""

    def __init__(self, registry=None):
        super().__init__(registry)

        self.policies = PolicyRegistry(self.budget)

    def _dispatch(self, stmt, evidence):
        if isinstance(stmt, ast.CreatePolicyStmt):
            return self._create_policy(stmt, evidence)

        if isinstance(stmt, ast.AlterPolicyStmt):
            return self._alter_policy(stmt, evidence)

        if (
            isinstance(stmt, ast.DropStmt)
            and self._enum_name(stmt.removeType) == "OBJECT_POLICY"
        ):
            return self._drop_policy(stmt, evidence)

        if (
            isinstance(stmt, ast.DropStmt)
            and self._enum_name(stmt.removeType) == "OBJECT_TABLE"
        ):
            objects = stmt.objects or ()
            relation = None

            if len(objects) == 1:
                parts = objects[0]

                if (
                    isinstance(parts, tuple)
                    and len(parts) == 2
                    and all(
                        isinstance(part, ast.String)
                        for part in parts
                    )
                ):
                    relation = self.registry.lookup(
                        parts[0].sval,
                        parts[1].sval,
                    )

            status = super()._dispatch(
                stmt, evidence
            )

            if (
                status == StateStatus.APPLIED
                and relation is not None
            ):
                self.policies.retire_relation(
                    relation.identity
                )

            return status

        return super()._dispatch(stmt, evidence)

    def _policy_principals(self, nodes):
        principals = []

        for node in nodes or ():
            principal = self._principal(node)

            if principal is None:
                return None

            principals.append(principal)

        if not principals:
            return None

        if len(set(principals)) != len(principals):
            return None

        return tuple(principals)

    def _policy_relation(self, node):
        relation = self._relation(node)

        if relation is None:
            return None

        return self.registry.lookup(*relation)

    def _create_policy(self, stmt, evidence):
        relation = self._policy_relation(stmt.table)

        if relation is None:
            return StateStatus.UNKNOWN

        if not stmt.policy_name:
            return StateStatus.UNKNOWN

        try:
            command = PolicyCommand(stmt.cmd_name.lower())
        except (ValueError, AttributeError):
            return StateStatus.UNSUPPORTED

        mode = (
            PolicyMode.PERMISSIVE
            if stmt.permissive
            else PolicyMode.RESTRICTIVE
        )

        if stmt.roles:
            principals = self._policy_principals(
                stmt.roles
            )

            if principals is None:
                return StateStatus.UNSUPPORTED
        else:
            principals = (
                Principal(PrincipalKind.PUBLIC),
            )

        using = classify_expression(stmt.qual)
        with_check = classify_expression(stmt.with_check)

        result = self.policies.create(
            relation=relation.identity,
            name=stmt.policy_name,
            command=command,
            mode=mode,
            principals=principals,
            using=using.kind,
            with_check=with_check.kind,
            evidence=evidence,
        )

        return result.status

    def _alter_policy(self, stmt, evidence):
        relation = self._policy_relation(stmt.table)

        if relation is None:
            return StateStatus.UNKNOWN

        changes = {}

        if stmt.roles is not None:
            principals = self._policy_principals(
                stmt.roles
            )

            if principals is None:
                return StateStatus.UNSUPPORTED

            changes["principals"] = principals

        if stmt.qual is not None:
            changes["using"] = (
                classify_expression(stmt.qual).kind
            )

        if stmt.with_check is not None:
            changes["with_check"] = (
                classify_expression(stmt.with_check).kind
            )

        if not changes:
            return StateStatus.UNSUPPORTED

        result = self.policies.alter(
            relation.identity,
            stmt.policy_name,
            evidence,
            **changes,
        )

        return result.status

    def _drop_policy(self, stmt, evidence):
        if stmt.missing_ok:
            return StateStatus.UNSUPPORTED

        if self._enum_name(stmt.behavior) != "DROP_RESTRICT":
            return StateStatus.UNSUPPORTED

        objects = stmt.objects or ()

        if len(objects) != 1:
            return StateStatus.UNSUPPORTED

        parts = objects[0]

        if not isinstance(parts, tuple):
            return StateStatus.UNSUPPORTED

        if len(parts) != 3:
            return StateStatus.UNKNOWN

        if not all(
            isinstance(part, ast.String)
            for part in parts
        ):
            return StateStatus.UNSUPPORTED

        schema, table, name = (
            part.sval for part in parts
        )

        relation = self.registry.lookup(schema, table)

        if relation is None:
            return StateStatus.UNKNOWN

        result = self.policies.drop(
            relation.identity,
            name,
            evidence,
        )

        return result.status

    def current_policy(self, schema, table, name):
        """Resolve a policy only against an active table generation."""

        relation = self.registry.lookup(schema, table)

        if relation is None:
            return None

        return self.policies.lookup(
            relation.identity,
            name,
        )

    def accounting(self):
        result = super().accounting()

        result.update({
            "registered_active_policies": (
                self.policies.active_count
            ),
            "policy_transitions": (
                self.policies.history_count
            ),
            "policy_effectiveness_verified": False,
            "policy_role_applicability_verified": False,
            "tenant_isolation_verified": False,
            "expression_execution": False,
        })

        return result
