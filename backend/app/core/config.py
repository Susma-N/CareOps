# app/core/config.py
import secrets
from functools import lru_cache
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "CareOps"
    VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"

    # Database: PostgreSQL in Docker/production, SQLite async file for zero-config local dev
    DATABASE_URL: str = "sqlite+aiosqlite:///./careops.db"

    # Redis (optional for local dev without Docker)
    REDIS_URL: str = ""

    # Security — override SECRET_KEY via environment variable in production
    SECRET_KEY: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24h
    ALGORITHM: str = "HS256"

    # Authenticated encryption key(s) for integration secrets stored in DB (Fernet / MultiFernet).
    # Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    # Supports rotation via comma-separated keys: "<new_key>,<old_key>"
    INTEGRATION_ENCRYPTION_KEY: str = ""

    # CORS — comma-separated string or JSON list via ALLOWED_ORIGINS env var
    ALLOWED_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3001",
    ]
    # Opt-in only: set a tightly scoped regex for project-specific preview deployments.
    # Leave empty in production unless strictly needed.
    ALLOWED_ORIGIN_REGEX: str = ""

    # Email (SendGrid) — optional; never simulated if unset
    SENDGRID_API_KEY: str = ""
    SENDGRID_FROM_EMAIL: str = ""
    SENDGRID_FROM_NAME: str = "CareOps"

    # SMS (Twilio) — optional; never simulated if unset
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_PHONE_NUMBER: str = ""

    # AI (Google Gemini) — optional; server-side only, never exposed to frontend
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-1.5-flash"

    # Public app URL (for links in emails/SMS)
    PUBLIC_APP_URL: str = "http://localhost:3000"

    # Optional Storage (AWS S3)
    AWS_ACCESS_KEY_ID: str = ""
    AWS_SECRET_ACCESS_KEY: str = ""
    AWS_REGION: str = "us-east-1"
    S3_BUCKET: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def parse_origins(cls, v):
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                import json
                return json.loads(v)
            return [item.strip() for item in v.split(",") if item.strip()]
        return v

    @field_validator("SECRET_KEY", mode="after")
    @classmethod
    def ensure_secret_key(cls, v: str, info):
        env = (info.data.get("ENVIRONMENT") or "development").lower()
        if env == "production":
            lower = (v or "").strip().lower()
            weak_markers = ("change-this", "replace-with", "generate-32", "example", "changeme")
            if not lower or len(v) < 32 or any(m in lower for m in weak_markers):
                raise ValueError(
                    "SECRET_KEY must be a non-placeholder random string of at least 32 characters in production"
                )
        elif not v:
            # Ephemeral strong secret for local dev when .env is not yet configured
            return secrets.token_urlsafe(48)
        return v

    @property
    def is_sqlite(self) -> bool:
        return self.DATABASE_URL.startswith("sqlite")

    @property
    def email_configured(self) -> bool:
        return bool(self.SENDGRID_API_KEY and self.SENDGRID_FROM_EMAIL)

    @property
    def sms_configured(self) -> bool:
        return bool(self.TWILIO_ACCOUNT_SID and self.TWILIO_AUTH_TOKEN and self.TWILIO_PHONE_NUMBER)

    @property
    def ai_configured(self) -> bool:
        return bool(self.GEMINI_API_KEY)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
