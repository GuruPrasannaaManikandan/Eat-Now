"""Configuration for the CampusEats AI Agent module."""

from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CAMPUS_AGENT_",
        env_file=".env",
        extra="ignore",
    )

    # Anthropic API configuration
    anthropic_api_key: str = Field(default="", description="Anthropic API key")
    anthropic_model: str = Field(
        default="claude-3-5-sonnet-20241022",
        description="Claude model identifier",
    )
    max_tokens: int = Field(default=1024, ge=1, le=4096)
    max_tool_iterations: int = Field(
        default=6,
        ge=1,
        le=12,
        description="Maximum tool-use round trips per user message",
    )

    # Shared backend service URLs (Member 2 Auth, Member 3 Catalog, Member 4 Orders)
    auth_service_url: str = Field(
        default="http://localhost:8001",
        description="Base URL for Member 2 authentication service",
    )
    catalog_service_url: str = Field(
        default="http://localhost:8002",
        description="Base URL for Member 3 food catalog and inventory service",
    )
    order_service_url: str = Field(
        default="http://localhost:8003",
        description="Base URL for Member 4 cart and order management service",
    )
    backend_timeout_seconds: float = Field(default=10.0, gt=0)

    # Conversation & confirmation settings
    conversation_max_messages: int = Field(default=30, ge=2, le=200)
    conversation_ttl_seconds: int = Field(default=3600, ge=60)
    confirmation_ttl_seconds: int = Field(default=300, ge=30, le=900)

    # Security / auth verification mode
    # In production, set to "remote" or configure JWT secret/JWKS from Member 2.
    jwt_secret: str = Field(default="change-me-in-production")
    jwt_algorithm: str = Field(default="HS256")
    allow_unverified_dev_jwt: bool = Field(
        default=False,
        description="Allow unsigned dev tokens only when explicitly enabled locally",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
