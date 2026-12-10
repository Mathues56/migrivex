"""Object security integration with the PostgreSQL AST."""


from .object_identity import (
    function_signature,
    qualified_identity,
    referenced_signature,
)
from .object_security import (
    ObjectKey,
    ObjectSecurityRegistry,
    SearchPathMode,
)
from .policy_adapter import PolicyAstAdapter
from .state import StateStatus
from ..parser_backend import ast

OBJECT_TYPES = {
    "OBJECT_FUNCTION": "function",
    "OBJECT_VIEW": "view",
    "OBJECT_MATVIEW": "materialized_view",
}


class ObjectSecurityAstAdapter(PolicyAstAdapter):

    def __init__(self, registry=None):
        super().__init__(registry)
        self.objects = ObjectSecurityRegistry(self.budget)

    def _dispatch(self, stmt, evidence):
        if isinstance(stmt, ast.CreateFunctionStmt):
            return self._create_function(stmt, evidence)

        if isinstance(stmt, ast.AlterFunctionStmt):
            return self._alter_function(stmt, evidence)

        if isinstance(stmt, ast.ViewStmt):
            return self._create_view(stmt, evidence)

        if isinstance(stmt, ast.CreateTableAsStmt):
            return self._create_materialized(stmt, evidence)

        if isinstance(stmt, ast.AlterOwnerStmt):
            return self._alter_owner(stmt, evidence)

        if (
            isinstance(stmt, ast.DropStmt)
            and self._enum_name(stmt.removeType) in OBJECT_TYPES
        ):
            return self._drop_object(stmt, evidence)

        return super()._dispatch(stmt, evidence)

    def _create(self, stmt, evidence):
        relation = self._relation(stmt.relation)

        if (
            relation is not None
            and self.objects.relation_exists(*relation)
        ):
            return StateStatus.CONFLICT

        return super()._create(stmt, evidence)

    def _path(self, node):
        if not isinstance(node, ast.VariableSetStmt):
            return None

        if node.name != "search_path":
            return None

        kind = self._enum_name(node.kind)

        if kind == "VAR_RESET":
            return {
                "search_path_mode": SearchPathMode.ABSENT,
                "search_path": (),
            }

        if kind != "VAR_SET_VALUE":
            return {
                "search_path_mode": SearchPathMode.UNKNOWN,
                "search_path": (),
            }

        values = []

        for argument in node.args or ():
            if not isinstance(argument, ast.A_Const):
                return None

            if not isinstance(argument.val, ast.String):
                return None

            values.append(argument.val.sval)

        return {
            "search_path_mode": SearchPathMode.EXPLICIT,
            "search_path": tuple(values),
        }

    def _function_options(self, options, creating=False):
        result = {}
        seen = set()

        if creating:
            result = {
                "security_definer": False,
                "search_path_mode": SearchPathMode.ABSENT,
                "search_path": (),
            }

        for option in options or ():
            name = option.defname

            if name == "security":
                if name in seen:
                    return None

                if not isinstance(option.arg, ast.Boolean):
                    return None

                result["security_definer"] = (
                    option.arg.boolval
                )

                seen.add(name)

            elif name == "set":
                arg = option.arg

                if not isinstance(arg, ast.VariableSetStmt):
                    return None

                if arg.name != "search_path":
                    if creating:
                        continue
                    return None

                if "search_path" in seen:
                    return None

                path = self._path(arg)

                if path is None:
                    return None

                result.update(path)
                seen.add("search_path")

            elif not creating:
                return None

        return result

    def _create_function(self, stmt, evidence):
        if stmt.is_procedure or stmt.replace:
            return StateStatus.UNSUPPORTED

        identity = qualified_identity(stmt.funcname)

        if identity is None:
            return StateStatus.UNKNOWN

        signature = function_signature(stmt.parameters)

        if signature is None:
            return StateStatus.UNSUPPORTED

        attributes = self._function_options(
            stmt.options, creating=True
        )

        if attributes is None:
            return StateStatus.UNSUPPORTED

        key = ObjectKey(
            "function", *identity, signature
        )

        return self.objects.create(
            key, evidence, **attributes
        )

    def _function_key(self, reference):
        if not isinstance(reference, ast.ObjectWithArgs):
            return None

        identity = qualified_identity(reference.objname)
        signature = referenced_signature(reference)

        if identity is None or signature is None:
            return None

        return ObjectKey(
            "function", *identity, signature
        )

    def _alter_function(self, stmt, evidence):
        if self._enum_name(stmt.objtype) != "OBJECT_FUNCTION":
            return StateStatus.UNSUPPORTED

        key = self._function_key(stmt.func)

        if key is None:
            return StateStatus.UNKNOWN

        attributes = self._function_options(stmt.actions)

        if not attributes:
            return StateStatus.UNSUPPORTED

        return self.objects.alter(
            key, evidence, **attributes
        )

    @staticmethod
    def _boolean_option(value):
        if isinstance(value, ast.Boolean):
            return value.boolval

        if isinstance(value, ast.String):
            normalized = value.sval.lower()

            if normalized in {"true", "on", "yes", "1"}:
                return True

            if normalized in {"false", "off", "no", "0"}:
                return False

        return None

    def _create_view(self, stmt, evidence):
        if stmt.replace:
            return StateStatus.UNSUPPORTED

        relation = self._relation(stmt.view)

        if relation is None:
            return StateStatus.UNKNOWN

        if stmt.view.relpersistence != "p":
            return StateStatus.UNSUPPORTED

        if (
            self.registry.lookup(*relation) is not None
            or self.objects.relation_exists(*relation)
        ):
            return StateStatus.CONFLICT

        attributes = {
            "security_invoker": False,
            "security_barrier": False,
        }

        seen = set()

        for option in stmt.options or ():
            name = option.defname

            if name not in attributes or name in seen:
                return StateStatus.UNSUPPORTED

            value = self._boolean_option(option.arg)

            if value is None:
                return StateStatus.UNSUPPORTED

            attributes[name] = value
            seen.add(name)

        return self.objects.create(
            ObjectKey("view", *relation),
            evidence,
            **attributes,
        )

    def _create_materialized(self, stmt, evidence):
        if (
            self._enum_name(stmt.objtype)
            != "OBJECT_MATVIEW"
        ):
            return StateStatus.UNSUPPORTED

        if stmt.if_not_exists:
            return StateStatus.UNSUPPORTED

        relation = self._relation(stmt.into.rel)

        if relation is None:
            return StateStatus.UNKNOWN

        if (
            self.registry.lookup(*relation) is not None
            or self.objects.relation_exists(*relation)
        ):
            return StateStatus.CONFLICT

        return self.objects.create(
            ObjectKey("materialized_view", *relation),
            evidence,
        )

    def _alter_owner(self, stmt, evidence):
        kind = OBJECT_TYPES.get(
            self._enum_name(stmt.objectType)
        )

        if kind is None:
            return StateStatus.UNSUPPORTED

        owner = self._named_role(stmt.newowner)

        if owner is None:
            return StateStatus.UNKNOWN

        if kind == "function":
            key = self._function_key(stmt.object)
        else:
            relation = self._relation(stmt.relation)

            if relation is None:
                return StateStatus.UNKNOWN

            key = ObjectKey(kind, *relation)

        if key is None:
            return StateStatus.UNKNOWN

        return self.objects.alter(
            key, evidence, owner=owner
        )

    def _alter(self, stmt, evidence):
        kind = OBJECT_TYPES.get(
            self._enum_name(stmt.objtype)
        )

        if kind not in {"view", "materialized_view"}:
            return super()._alter(stmt, evidence)

        relation = self._relation(stmt.relation)

        if relation is None:
            return StateStatus.UNKNOWN

        commands = stmt.cmds or ()

        if stmt.missing_ok or len(commands) != 1:
            return StateStatus.UNSUPPORTED

        command = commands[0]

        if (
            self._enum_name(command.subtype)
            != "AT_ChangeOwner"
        ):
            return StateStatus.UNSUPPORTED

        owner = self._named_role(command.newowner)

        if owner is None:
            return StateStatus.UNKNOWN

        return self.objects.alter(
            ObjectKey(kind, *relation),
            evidence,
            owner=owner,
        )

    def _drop_object(self, stmt, evidence):
        if stmt.missing_ok:
            return StateStatus.UNSUPPORTED

        if self._enum_name(stmt.behavior) != "DROP_RESTRICT":
            return StateStatus.UNSUPPORTED

        objects = stmt.objects or ()

        if len(objects) != 1:
            return StateStatus.UNSUPPORTED

        kind = OBJECT_TYPES[
            self._enum_name(stmt.removeType)
        ]

        if kind == "function":
            key = self._function_key(objects[0])
        else:
            identity = qualified_identity(objects[0])

            if identity is None:
                return StateStatus.UNKNOWN

            key = ObjectKey(kind, *identity)

        if key is None:
            return StateStatus.UNKNOWN

        return self.objects.drop(key, evidence)

    def accounting(self):
        result = super().accounting()

        result.update({
            "active_security_objects": (
                self.objects.active_count
            ),
            "object_security_transitions": (
                self.objects.history_count
            ),
            "object_dependencies_verified": False,
            "object_ownership_verified": False,
            "function_body_analyzed": False,
        })

        return result
