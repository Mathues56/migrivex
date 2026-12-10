"""AST adapter for default privilege declarations."""


from ..parser_backend import ast
from .authorization_adapter import AuthorizationAstAdapter
from .default_privileges import (
    DefaultPrivilegeDeclaration,
    DefaultPrivilegeRegistry,
)
from .privileges import PrivilegeAction
from .state import StateStatus

OBJECT_KINDS = {
    "OBJECT_TABLE": "table",
    "OBJECT_FUNCTION": "function",
}


class DefaultPrivilegeAstAdapter(AuthorizationAstAdapter):

    def __init__(self, registry=None):
        super().__init__(registry)

        self.defaults = DefaultPrivilegeRegistry(
            self.budget
        )

    def _dispatch(self, stmt, evidence):
        if isinstance(
            stmt, ast.AlterDefaultPrivilegesStmt
        ):
            return self._default_privilege(
                stmt, evidence
            )

        return super()._dispatch(stmt, evidence)

    def _default_privilege(self, stmt, evidence):
        schema = None
        creator_role = None
        seen_options = set()

        for option in stmt.options or ():
            name = option.defname

            if name in seen_options:
                return StateStatus.UNSUPPORTED

            seen_options.add(name)

            values = option.arg or ()

            if not isinstance(values, tuple):
                return StateStatus.UNSUPPORTED

            if len(values) != 1:
                return StateStatus.UNSUPPORTED

            value = values[0]

            if name == "schemas":
                if not isinstance(value, ast.String):
                    return StateStatus.UNSUPPORTED

                schema = value.sval

            elif name == "roles":
                creator_role = self._named_role(value)

                if creator_role is None:
                    return StateStatus.UNKNOWN

            else:
                return StateStatus.UNSUPPORTED

        action = stmt.action

        if not isinstance(action, ast.GrantStmt):
            return StateStatus.UNSUPPORTED

        if self._enum_name(
            action.targtype
        ) != "ACL_TARGET_DEFAULTS":
            return StateStatus.UNSUPPORTED

        if self._enum_name(
            action.behavior
        ) != "DROP_RESTRICT":
            return StateStatus.UNSUPPORTED

        if action.grant_option:
            return StateStatus.UNSUPPORTED

        if getattr(action, "grantor", None):
            return StateStatus.UNSUPPORTED

        kind = OBJECT_KINDS.get(
            self._enum_name(action.objtype)
        )

        if kind is None:
            return StateStatus.UNSUPPORTED

        grantees = action.grantees or ()
        privileges = action.privileges or ()

        if len(grantees) != 1:
            return StateStatus.UNSUPPORTED

        if len(privileges) > 1:
            return StateStatus.UNSUPPORTED

        principal = self._principal(grantees[0])

        if principal is None:
            return StateStatus.UNKNOWN

        operation = "ALL"

        if privileges:
            privilege = privileges[0]

            if not isinstance(privilege, ast.AccessPriv):
                return StateStatus.UNSUPPORTED

            if privilege.cols:
                return StateStatus.UNSUPPORTED

            if privilege.priv_name:
                operation = privilege.priv_name.upper()

        declaration = DefaultPrivilegeDeclaration(
            object_kind=kind,
            schema=schema,
            creator_role=creator_role,
            principal=principal,
            operation=operation,
            action=(
                PrivilegeAction.GRANT
                if action.is_grant
                else PrivilegeAction.REVOKE
            ),
            evidence=evidence,
        )

        return self.defaults.record(declaration)

    def accounting(self):
        result = super().accounting()

        result.update({
            "default_privilege_declarations": (
                self.defaults.count
            ),
            "defaults_applied_to_objects": False,
        })

        return result
