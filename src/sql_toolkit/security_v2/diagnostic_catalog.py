"""Central catalog of security diagnostic identifiers."""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class RuleDefinition:
    rule_id: str
    category: str
    title: str
    historical: bool = False


GROUPS = {
    "RLS": (
        "RLS disabled",
        "RLS without registered policies",
        "Policies with RLS disabled",
        "Public permissive true predicate",
        "Unclassified policy expression",
        "Incomplete historical coverage",
        "Restrictive policies only",
        "Unknown RLS state",
    ),
    "FUNC": (
        "Security definer declaration",
        "Unresolved explicit search path",
        "Explicit search path review",
    ),
    "VIEW": (
        "View security invoker review",
        "Materialized view access review",
    ),
    "API": (
        "API schema RLS review",
    ),
    "ROLE": (
        "Platform role review",
    ),
    "STORAGE": (
        "Storage configuration review",
        "Storage policy review",
    ),
    "RT": (
        "Realtime configuration review",
        "Realtime policy review",
    ),
    "MANAGED": (
        "Managed schema review",
        "Managed object review",
        "Managed privilege review",
    ),
    "TENANT": (
        "Tenant isolation review",
    ),
    "CHANGE": (
        "RLS disabled transition",
        "RLS enabled transition",
        "Forced RLS removed",
        "Restrictive policy removed",
        "Permissive policy removed",
        "Policy principal changed",
        "Policy predicate changed",
        "Policy configuration changed",
        "Unclassified policy alteration",
        "Bypass RLS enabled",
        "Superuser enabled",
        "Login enabled",
        "Membership declaration",
        "Privilege revoke",
        "Public privilege grant",
        "Named privilege grant",
        "Security definer transition",
        "Explicit search path removed",
        "Security invoker transition",
        "Object ownership changed",
        "Search path changed",
    ),
}


def build_catalog():
    result = {}

    for category, titles in GROUPS.items():
        for number, title in enumerate(titles, 1):
            rule_id = f"SEC-{category}-{number:03d}"

            result[rule_id] = RuleDefinition(
                rule_id=rule_id,
                category=category.lower(),
                title=title,
                historical=category == "CHANGE",
            )

    return MappingProxyType(result)


RULE_CATALOG = build_catalog()


def get_rule(rule_id):
    return RULE_CATALOG.get(rule_id)


def registered_rules():
    return tuple(
        RULE_CATALOG[key]
        for key in sorted(RULE_CATALOG)
    )


def expected_rule_source(rule):
    """Return the canonical source for a registered rule."""

    category = rule.category

    if rule.historical:
        return "change" if category == "change" else None

    if category == "rls":
        return "rls"

    if category in ("func", "view"):
        return "object"

    if category in (
        "api",
        "role",
        "storage",
        "rt",
        "managed",
        "tenant",
    ):
        return "supabase"

    return None
