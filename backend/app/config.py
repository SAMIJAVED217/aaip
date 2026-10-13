"""Application configuration.

All configuration comes from environment variables (prefix ``AAIP_``) or a
``.env`` file. Separate demo / staging / production profiles live in
``deploy/env/``. The product name is a single setting so a rename is a
one-line change (see docs/LIMITATIONS_AND_SECURITY.md, "Naming").
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEV_SECRET = "dev-only-insecure-secret-change-me"  # noqa: S105 - sentinel; rejected outside development


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="AAIP_", extra="ignore")

    # Branding (rename the product here)
    app_name: str = "Aegis Aerial Intelligence Platform"
    app_short_name: str = "Aegis AAIP"
    app_version: str = "0.1.0"

    environment: Literal["demo", "development", "staging", "production", "test"] = "development"

    database_url: str = "postgresql+psycopg://aaip:aaip_dev_password@localhost:5432/aaip"

    secret_key: str = DEV_SECRET
    access_token_minutes: int = 480
    cookie_name: str = "aaip_session"
    cookie_secure: bool = False
    # comma-separated in env files (e.g. "https://a.example.com,https://b.example.com")
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    storage_backend: Literal["local", "s3"] = "local"
    storage_dir: str = "./storage"
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_region: str | None = None

    max_upload_mb: int = 15
    max_image_megapixels: int = 40

    # Synthetic data simulator (mock adapters). Never enable against real customer data.
    simulator_enabled: bool = True
    simulator_interval_s: int = 15

    # Optional language-model provider. "none" = deterministic rules-based assistant only.
    llm_provider: Literal["none", "anthropic", "openai_compatible"] = "none"
    llm_api_key: str | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_timeout_s: float = 20.0
    llm_max_requests_per_hour: int = 30

    rate_limit_enabled: bool = True
    log_level: str = "INFO"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                return json.loads(v)
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        if self.environment in ("staging", "production"):
            if self.secret_key == DEV_SECRET or len(self.secret_key) < 32:
                raise ValueError("AAIP_SECRET_KEY must be set to a random value of 32+ characters outside development")
            if not self.cookie_secure:
                raise ValueError("AAIP_COOKIE_SECURE must be true outside development (HTTPS only)")
        if self.environment == "production" and self.simulator_enabled:
            raise ValueError("The synthetic-data simulator must be disabled in production")
        return self

    @property
    def is_demo_like(self) -> bool:
        return self.environment in ("demo", "development", "test")


@lru_cache
def get_settings() -> Settings:
    return Settings()
