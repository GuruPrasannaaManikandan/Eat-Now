"""Application settings, read from environment variables (or a local .env file)."""
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str  # required, no default on purpose: never hardcode credentials
    environment: str = "development"
    auth_mode: str = "dev"  # "dev" = mock header auth, "external" = team's real auth

    reservation_minutes: int = 10
    min_pickup_lead_minutes: int = 15
    max_pickup_advance_hours: int = 48
    campus_timezone: str = "Asia/Kolkata"
    max_item_quantity: int = 20
    student_can_cancel_confirmed: bool = True

    @model_validator(mode="after")
    def _no_dev_auth_in_production(self) -> "Settings":
        if self.environment == "production" and self.auth_mode == "dev":
            raise ValueError("AUTH_MODE=dev is not allowed when ENVIRONMENT=production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
