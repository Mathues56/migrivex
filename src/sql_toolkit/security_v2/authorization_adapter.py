"""AST integration for historical authorization declarations."""


from .ast_adapter import SecurityAstAdapter
from .authorization import (
    AuthorizationRegistry,
    Principal,
    PrincipalKind,
    RoleAttributes,
)
from .privileges import (
    PrivilegeAction,
    PrivilegeDeclaration,
    PrivilegeRegistry,
)
from .state import StateStatus
from ..parser_backend import ast

ROLE_OPTIONS = {
    "canlogin": "can_login",
    "inherit": "inherit",
    "bypassrls": "bypass_rls",
    "superuser": "superuser",
}


class AuthorizationAstAdapter(SecurityAstAdapter):
    """Extend security state collection with authorization events."""

    def __init__(self, registry=None):
        super().__init__(registry)

        self.authorization = AuthorizationRegistry(
            self.budget
        )

        self.privileges = PrivilegeRegistry(
            self.budget
        )

    def _dispatch(self, stmt, evidence):
        if isinstance(stmt, ast.CreateRoleStmt):
            return self._create_role(stmt, evidence)

        if isinstance(stmt, ast.AlterRoleStmt):
            return self._alter_role(stmt, evidence)

        if isinstance(stmt, ast.DropRoleStmt):
            return self._drop_role(stmt, evidence)

        if isinstance(stmt, ast.GrantRoleStmt):
            return self._membership(stmt, evidence)

        if isinstance(stmt, ast.GrantStmt):
            return self._privilege(stmt, evidence)

        return super()._dispatch(stmt, evidence)

    def _principal(self, node):
        if not isinstance(node, ast.RoleSpec):
            return None

        kind = self._enum_name(node.roletype)

        if kind == "ROLESPEC_PUBLIC":
            return Principal(PrincipalKind.PUBLIC)

        if kind == "ROLESPEC_CSTRING" and node.rolename:
            return Principal(
                PrincipalKind.NAMED_ROLE,
                node.rolename,
            )

        return None

    def _named_role(self, node):
        principal = self._principal(node)

        if principal is None:
            return None

        if principal.kind != PrincipalKind.NAMED_ROLE:
            return None

        return principal.name

    @staticmethod
    def _attributes(options):
        result = {}

        for option in options or ():
            name = ROLE_OPTIONS.get(option.defname)

            if name is None or name in result:
                return None

            if not isinstance(option.arg, ast.Boolean):
                return None

            result[name] = option.arg.boolval

        return result

    def _create_role(self, stmt, evidence):
        if not stmt.role:
            return StateStatus.UNKNOWN

        kind = self._enum_name(stmt.stmt_type)

        if kind not in {
            "ROLESTMT_ROLE",
            "ROLESTMT_USER",
            "ROLESTMT_GROUP",
        }:
            return StateStatus.UNSUPPORTED

        attributes = self._attributes(stmt.options)

        if attributes is None:
            return StateStatus.UNSUPPORTED

        result = self.authorization.create_role(
            stmt.role,
            RoleAttributes(**attributes),
            evidence,
        )

        return result.status

    def _alter_role(self, stmt, evidence):
        name = self._named_role(stmt.role)

        if name is None:
            return StateStatus.UNKNOWN

        if stmt.action != 1:
            return StateStatus.UNSUPPORTED

        attributes = self._attributes(stmt.options)

        if not attributes:
            return StateStatus.UNSUPPORTED

        result = self.authorization.alter_role(
            name,
            evidence,
            **attributes,
        )

        return result.status

    def _drop_role(self, stmt, evidence):
        if stmt.missing_ok:
            return StateStatus.UNSUPPORTED

        roles = stmt.roles or ()

        if len(roles) != 1:
            return StateStatus.UNSUPPORTED

        name = self._named_role(roles[0])

        if name is None:
            return StateStatus.UNKNOWN

        result = self.authorization.drop_role(
            name,
            evidence,
        )

        return result.status

    def _membership(self, stmt, evidence):
        if getattr(stmt, "opt", None):
            return StateStatus.UNSUPPORTED

        if getattr(stmt, "grantor", None):
            return StateStatus.UNSUPPORTED

        if getattr(stmt, "admin_opt", False):
            return StateStatus.UNSUPPORTED

        if self._enum_name(stmt.behavior) != "DROP_RESTRICT":
            return StateStatus.UNSUPPORTED

        granted = stmt.granted_roles or ()
        members = stmt.grantee_roles or ()

        if len(granted) != 1 or len(members) != 1:
            return StateStatus.UNSUPPORTED

        role = granted[0]

        if not isinstance(role, ast.AccessPriv):
            return StateStatus.UNSUPPORTED

        if not role.priv_name or role.cols:
            return StateStatus.UNSUPPORTED

        member = self._named_role(members[0])

        if member is None:
            return StateStatus.UNKNOWN

        result = self.authorization.record_membership(
            role.priv_name,
            member,
            bool(stmt.is_grant),
            evidence,
        )

        return result.status

    def _privilege(self, stmt, evidence):
        if self._enum_name(stmt.targtype) != "ACL_TARGET_OBJECT":
            return StateStatus.UNSUPPORTED

        if self._enum_name(stmt.objtype) != "OBJECT_TABLE":
            return StateStatus.UNSUPPORTED

        if self._enum_name(stmt.behavior) != "DROP_RESTRICT":
            return StateStatus.UNSUPPORTED

        if getattr(stmt, "grantor", None):
            return StateStatus.UNSUPPORTED

        if stmt.grant_option:
            return StateStatus.UNSUPPORTED

        targets = stmt.objects or ()
        grantees = stmt.grantees or ()
        privileges = stmt.privileges or ()

        # Atomic multi-target expansion is deferred.
        if len(targets) != 1 or len(grantees) != 1:
            return StateStatus.UNSUPPORTED

        if len(privileges) > 1:
            return StateStatus.UNSUPPORTED

        relation = self._relation(targets[0])

        if relation is None:
            return StateStatus.UNKNOWN

        state = self.registry.lookup(*relation)

        if state is None:
            return StateStatus.UNKNOWN

        principal = self._principal(grantees[0])

        if principal is None:
            return StateStatus.UNKNOWN

        identity = None

        if principal.kind == PrincipalKind.NAMED_ROLE:
            role = self.authorization.lookup_role(
                principal.name
            )

            if role is None:
                return StateStatus.UNKNOWN

            identity = role.identity

        operation = "ALL"
        columns = None

        if privileges:
            privilege = privileges[0]

            if not isinstance(privilege, ast.AccessPriv):
                return StateStatus.UNSUPPORTED

            if privilege.priv_name:
                operation = privilege.priv_name.upper()

            if privilege.cols:
                if not all(
                    isinstance(column, ast.String)
                    for column in privilege.cols
                ):
                    return StateStatus.UNSUPPORTED

                columns = tuple(
                    column.sval
                    for column in privilege.cols
                )

                if len(set(columns)) != len(columns):
                    return StateStatus.UNSUPPORTED

        action = (
            PrivilegeAction.GRANT
            if stmt.is_grant
            else PrivilegeAction.REVOKE
        )

        declaration = PrivilegeDeclaration(
            target=state.identity,
            principal=principal,
            principal_identity=identity,
            action=action,
            operation=operation,
            columns=columns,
            evidence=evidence,
        )

        return self.privileges.record(declaration)

    def accounting(self):
        return {
            "scope": "historical_migrations",
            "active_relations": self.registry.active_count,
            "active_roles": (
                self.authorization.active_role_count
            ),
            "membership_declarations": (
                self.authorization.membership_count
            ),
            "privilege_declarations": self.privileges.count,
            "resources": self.budget.snapshot(),
            "stream_blocked": self._stream_blocked,
            "effective_permissions_verified": False,
            "live_database_verified": False,
            "sql_executed": False,
            "database_modified": False,
        }
