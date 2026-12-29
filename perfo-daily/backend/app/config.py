"""Konfiguracja aplikacji — sekrety i parametry z pliku .env lub zmiennych środowiskowych.

Dwa tryby pracy:
- deweloperski (uruchomienie z repo): dane w backend/data/, .env w perfo-daily/.env
- zainstalowany (PyInstaller, Windows): dane w %LOCALAPPDATA%\\PerfoDaily (lub ~/.perfodaily),
  SECRET_KEY generowany automatycznie do pliku secret.key, pliki aplikacji w katalogu instalacji.
"""
from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))  # pliki aplikacji
BASE_DIR = Path(__file__).resolve().parent.parent if not FROZEN else BUNDLE_DIR       # backend/
PROJECT_DIR = BASE_DIR.parent


def default_data_dir() -> Path:
    if env := os.environ.get("PERFO_DATA_DIR"):
        return Path(env)
    if FROZEN:
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / "PerfoDaily"
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        return Path(base) / "PerfoDaily"
    return BASE_DIR / "data"


_DATA_DIR = default_data_dir()
_DATA_DIR.mkdir(parents=True, exist_ok=True)


def _env_files() -> tuple[Path, ...]:
    return (_DATA_DIR / ".env", PROJECT_DIR / ".env", BASE_DIR / ".env")


def _secret_from_file() -> str:
    """W trybie zainstalowanym klucz sesji żyje w pliku w katalogu danych (tylko dla bieżącego użytkownika)."""
    f = _DATA_DIR / "secret.key"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    key = secrets.token_urlsafe(48)
    f.write_text(key, encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return key


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_env_files(), env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Perfo Daily"
    env: str = Field(default="dev", description="dev | prod")
    debug: bool = False
    host: str = "127.0.0.1"
    port: int = 8000

    database_url: str = f"sqlite:///{(_DATA_DIR / 'perfo.db').as_posix()}"

    secret_key: str = Field(default="", min_length=0)
    session_cookie_name: str = "perfo_session"
    session_ttl_hours: int = 12
    session_idle_minutes: int = 120
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    trusted_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173",
                                  "http://localhost:8000", "http://127.0.0.1:8000"]

    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    login_rate_limit_per_minute: int = 10
    password_min_length: int = 12

    data_dir: Path = _DATA_DIR
    imports_dir: Path = _DATA_DIR / "imports"
    rules_catalog: Path = BASE_DIR / "app" / "rules" / "catalog.yaml"
    accounts_config: Path = BASE_DIR / "app" / "rules" / "accounts.yaml"
    frontend_dist: Path = (BUNDLE_DIR / "frontend_dist") if FROZEN else (PROJECT_DIR / "frontend" / "dist")
    shortlist_limit: int = 10
    per_category_limit: int = 4
    open_browser: bool = True

    # Konektory API (opcjonalne; te same zmienne co w aplikacji rentowności — można skopiować .env)
    google_ads_developer_token: str = ""
    google_ads_client_id: str = ""
    google_ads_client_secret: str = ""
    google_ads_refresh_token: str = ""
    google_ads_login_customer_id: str = ""
    google_ads_json_key_file: str = ""
    google_ads_impersonated_email: str = ""
    google_application_credentials: str = ""
    google_oauth_client_id: str = ""        # klient OAuth „Desktop app” do logowania kontem Google z aplikacji
    google_oauth_client_secret: str = ""
    sync_lookback_days: int = 3

    # Warstwa LLM (Claude) — klucz wpisuje admin w aplikacji
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"

    # kopie bazy: zawsze 7 ostatnich w data_dir/backups; opcjonalnie dodatkowo w tym folderze (dysk sieciowy, OneDrive)
    backup_copy_dir: str = ""

    # P1-4: ceny konkurencji z monitoringu cen (login/hasło jak do dashboardu)
    price_monitor_url: str = "https://poetic-marzipan-97fb3c.netlify.app"
    price_monitor_user: str = ""
    price_monitor_password: str = ""
    price_monitor_accounts: str = "xkom"     # konta, których SKU są w monitoringu

    # P1-6: poranny raport mailowy (SMTP np. home.pl: serwer h1.home.pl / port 465 ssl albo 587 starttls)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: str = "starttls"     # starttls | ssl | none
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""                 # np. "Perfo Daily <perfo@cennyraport.pl>"
    brief_auto_send: bool = True        # wysyłka po porannym cyklu, gdy jest SMTP i lista odbiorców

    # nocna aktualizacja serwera (Windows, zadanie PerfoDaily-Update o 6:30)
    auto_update: bool = True
    # wersja bez serwera: poranny cykl w GitHub Actions (prywatne repo), dane w wydaniu „data" tego repo
    state_database_url: str = ""   # etap 2: wspólna baza stanu w Postgresie (Neon); puste = wszystko w SQLite
    cloud: bool = False            # CLOUD=true w przebiegu Actions: bez kopii lokalnych i otwierania przeglądarki
    cloud_repo: str = ""           # np. levelupstudioPL/perfo-daily-cloud (musi być prywatne)
    cloud_token: str = ""          # PAT tylko do tego repo: Actions, Contents, Secrets, Workflows (odczyt/zapis)

    # Podgląd web (Netlify): serwer wypycha export.json do repo, Netlify publikuje statyczny front
    github_web_repo: str = ""      # np. levelupstudioPL/xkom-campaign-profitability
    github_web_token: str = ""     # PAT z uprawnieniem contents:write do tego repo
    github_web_branch: str = "main"
    web_url: str = ""              # adres strony Netlify (tylko do wyświetlenia w aplikacji)

    # Eksport ruchu Apple do aplikacji „Predykcja zakupów” (repo prywatne z monitoringiem cen)
    predykcja_repo: str = ""       # np. levelupstudioPL/xkom-price-monitor
    predykcja_token: str = ""      # PAT contents:write do tego repo (puste = GITHUB_WEB_TOKEN)
    predykcja_branch: str = "main"
    predykcja_path: str = "predykcja/dane/ruch.json"

    @property
    def google_token_present(self) -> bool:
        if (self.data_dir / "google_token.json").exists():
            return True
        from . import secret_store
        return secret_store.enabled() and bool(secret_store.get(secret_store.TOKEN_KEY))

    @property
    def ads_configured(self) -> bool:
        # Od 09.2026 Google nie wymaga developer tokenu — dostęp (Explorer/Basic) ma projekt Google Cloud klienta OAuth
        return bool(self.google_ads_refresh_token or self.google_ads_json_key_file or self.google_token_present)

    @property
    def ga4_configured(self) -> bool:
        return bool(self.google_application_credentials or self.google_token_present)   # tryb zainstalowany: otwórz przeglądarkę po starcie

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

# P2-2: sekrety z magazynu systemowego (Windows: Menedżer poświadczeń) + migracja z .env
try:
    from . import secret_store as _secret_store
    _secret_store.load_into(settings)
except Exception:  # noqa: BLE001 — brak magazynu nie może zatrzymać serwera
    import logging as _logging
    _logging.getLogger("perfo.secrets").exception("wczytywanie sekretów")
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.imports_dir.mkdir(parents=True, exist_ok=True)

if not settings.secret_key or settings.secret_key.startswith("CHANGE-ME"):
    if settings.is_prod and not FROZEN:
        raise RuntimeError("SECRET_KEY musi być ustawiony w .env w środowisku prod")
    settings.secret_key = _secret_from_file()

# własny adres serwera zawsze zaufany (frontend serwowany z backendu, aplikacja desktopowa)
for _o in (f"http://localhost:{settings.port}", f"http://127.0.0.1:{settings.port}"):
    if _o not in settings.trusted_origins:
        settings.trusted_origins.append(_o)
