"""Application settings and configurable provisional database mappings."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _parse_csv(value: str | list[str]) -> list[str]:
    if isinstance(value, list):
        return [item.strip() for item in value if item and item.strip()]
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


class Settings(BaseSettings):
    """Central configuration loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "CampusEats AI - Authentication Service"
    app_env: str = "development"
    app_debug: bool = False
    api_v1_prefix: str = "/api/v1"
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )

    # College email verification
    allowed_email_domains: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["university.edu", "campus.edu", "college.ac.in"]
    )
    require_email_verification: bool = True
    enforce_allowed_email_domains: bool = True
    email_redirect_url: str | None = None
    password_reset_redirect_url: str | None = None

    # Supabase Auth
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str | None = None

    # JWT verification
    supabase_jwt_secret: str = ""
    supabase_jwt_algorithms: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["HS256"]
    )
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_issuer: str | None = None
    supabase_jwks_url: str | None = None
    jwt_leeway_seconds: int = 10

    # PostgreSQL connection
    database_url: str = ""
    db_connect_timeout_seconds: int = 10
    db_use_postgres: bool = True

    # Provisional database contract mappings (configurable until finalized)
    db_schema: str = "public"
    db_profiles_table: str = "user_profiles"
    db_user_id_column: str = "id"
    db_email_column: str = "email"
    db_full_name_column: str = "full_name"
    db_role_column: str = "role"
    db_student_id_column: str = "student_id"
    db_phone_column: str = "phone"
    db_department_column: str = "department"
    db_is_active_column: str = "is_active"
    db_email_verified_column: str = "email_verified"
    db_created_at_column: str = "created_at"
    db_updated_at_column: str = "updated_at"

    # Optional separate role-mapping table (empty string means role is on profiles table)
    db_roles_table: str | None = None
    db_roles_user_id_column: str = "user_id"
    db_roles_name_column: str = "role_name"

    # Default role assigned during public student registration
    default_registration_role: str = "student"

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _validate_cors_origins(cls, value: str | list[str]) -> list[str]:
        return _parse_csv(value)

    @field_validator("allowed_email_domains", mode="before")
    @classmethod
    def _validate_domains(cls, value: str | list[str]) -> list[str]:
        return [domain.lower().lstrip("@") for domain in _parse_csv(value)]

    @field_validator("supabase_jwt_algorithms", mode="before")
    @classmethod
    def _validate_algorithms(cls, value: str | list[str]) -> list[str]:
        parsed = [alg.upper() for alg in _parse_csv(value)]
        return parsed or ["HS256"]

    @field_validator("db_roles_table", "supabase_jwt_issuer", "supabase_jwks_url", "supabase_service_role_key", "email_redirect_url", "password_reset_redirect_url", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: str | None) -> str | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def effective_jwt_issuer(self) -> str | None:
        """Return configured JWT issuer, or derive from SUPABASE_URL."""
        if self.supabase_jwt_issuer:
            return self.supabase_jwt_issuer.rstrip("/")
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1"
        return None

    @property
    def effective_jwks_url(self) -> str | None:
        """Return configured JWKS URL, or derive from SUPABASE_URL."""
        if self.supabase_jwks_url:
            return self.supabase_jwks_url
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        return None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
