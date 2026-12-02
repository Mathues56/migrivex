"""Explicit environment configuration for Supabase analysis."""

from dataclasses import dataclass

from .model import EnvironmentProfile

MANAGED_SCHEMAS = frozenset({
    "auth",
    "storage",
    "realtime",
})

API_ROLES = frozenset({
    "anon",
    "authenticated",
    "service_role",
})


@dataclass(frozen=True, slots=True)
class SupabaseContext:
    profile: EnvironmentProfile = EnvironmentProfile.UNKNOWN
    api_enabled: bool | None = None
    exposed_schemas: tuple[str, ...] | None = None

    def __post_init__(self):
        if not isinstance(
            self.profile, EnvironmentProfile
        ):
            raise ValueError("Invalid environment profile")

        if (
            self.api_enabled is not None
            and type(self.api_enabled) is not bool
        ):
            raise ValueError("Invalid API state")

        if self.exposed_schemas is not None:
            if not isinstance(
                self.exposed_schemas, tuple
            ):
                raise ValueError("Immutable schemas required")

            if not all(
                isinstance(item, str) and item
                for item in self.exposed_schemas
            ):
                raise ValueError("Invalid schema")

            if len(set(self.exposed_schemas)) != len(
                self.exposed_schemas
            ):
                raise ValueError("Duplicate schema")

    @property
    def is_supabase(self):
        return self.profile in {
            EnvironmentProfile.SUPABASE_MANAGED,
            EnvironmentProfile.SUPABASE_SELF_HOSTED,
        }

    def schema_exposed(self, schema):
        if not self.is_supabase:
            return None

        if self.api_enabled is False:
            return False

        if (
            self.api_enabled is not True
            or self.exposed_schemas is None
        ):
            return None

        return schema in self.exposed_schemas

    def accounting(self):
        return {
            "profile": str(self.profile),
            "api_enabled": self.api_enabled,
            "exposed_schemas": self.exposed_schemas,
            "environment_declared": True,
            "environment_verified": False,
            "api_configuration_verified": False,
        }
