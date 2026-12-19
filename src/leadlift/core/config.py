"""Settings read from environment variables (and the repo's .env file).

Secrets are typed as SecretStr so they never show up in logs or reprs.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # Contains a password once set in .env, so never print these two.
    database_url: str = "postgresql+psycopg://leadlift@localhost:5432/leadlift"
    test_database_url: str = ""
    hubspot_token: SecretStr = SecretStr("")
    hubspot_app_secret: SecretStr = SecretStr("")
    gemini_api_key: SecretStr = SecretStr("")
    # Public base URL HubSpot calls (needed to rebuild the URI for v3 signatures).
    public_base_url: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
