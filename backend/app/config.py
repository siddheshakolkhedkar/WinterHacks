from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    database_url: SecretStr | None = None
    jwt_secret_key: SecretStr | None = None
    invitation_hash_key: SecretStr | None = None
    auth_session_minutes: int = Field(default=480, ge=5, le=10080)
    auth_cookie_samesite: Literal["lax", "strict"] = "lax"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    aws_region: str | None = None
    aws_access_key_id: SecretStr | None = None
    aws_secret_access_key: SecretStr | None = None
    aws_session_token: SecretStr | None = None
    s3_bucket_name: str | None = None
    frontend_url: str | None = None
    app_timezone: str = "Asia/Kolkata"
    demo_mode: bool = False
    scheduler_secret: SecretStr | None = None
    vapid_public_key: str | None = None
    vapid_private_key: SecretStr | None = None
    vapid_subject: str | None = None

    @property
    def cors_origins(self) -> list[str]:
        origins = [self.frontend_url.rstrip("/")] if self.frontend_url else []
        if self.app_env == "development":
            origins.extend(["http://localhost:5173", "http://127.0.0.1:5173"])
        return list(dict.fromkeys(origins))


@lru_cache
def get_settings() -> Settings:
    return Settings()
