"""Konfiguracja aplikacji — wszystkie sekrety i parametry z pliku .env."""
from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/
PROJECT_DIR = BASE_DIR.parent                      # perfo-daily/


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(PROJECT_DIR / ".env", BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Perfo Daily"
    env: str = Field(default="dev", description="dev | prod")
    debug: bool = False

    # Baza danych — SQLite w F0, podmienialna na Postgres przez DATABASE_URL
    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'perfo.db').as_posix()}"

    # Sesje i bezpieczeństwo
    secret_key: str = Field(default="CHANGE-ME-generate-with-python-secrets", min_length=16)
    session_cookie_name: str = "perfo_session"
    session_ttl_hours: int = 12
    session_idle_minutes: int = 120
    cookie_secure: bool = False           # w prod ustaw True (HTTPS)
    cookie_samesite: str = "lax"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    trusted_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173",
                                  "http://localhost:8000", "http://127.0.0.1:8000"]

    # Ochrona logowania
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    login_rate_limit_per_minute: int = 10
    password_min_length: int = 12

    # Pipeline
    data_dir: Path = BASE_DIR / "data"
    imports_dir: Path = BASE_DIR / "data" / "imports"
    rules_catalog: Path = BASE_DIR / "app" / "rules" / "catalog.yaml"
    accounts_config: Path = BASE_DIR / "app" / "rules" / "accounts.yaml"
    shortlist_limit: int = 10
    per_category_limit: int = 4

    @field_validator("cors_origins", "trusted_origins", mode="before")
    @classmethod
    def _split_csv(cls, v):
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    @property
    def is_prod(self) -> bool:
        return self.env.lower() == "prod"


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.imports_dir.mkdir(parents=True, exist_ok=True)

if settings.is_prod and settings.secret_key.startswith("CHANGE-ME"):
    raise RuntimeError("SECRET_KEY musi być ustawiony w .env w środowisku prod")
