"""P2-2: sekrety (hasła, klucze API, token Google) w magazynie systemowym zamiast w pliku .env.

Windows: Menedżer poświadczeń (DPAPI, tylko bieżący użytkownik) — domyślnie włączony.
macOS: Pęk kluczy działa, ale niepodpisana aplikacja po każdej aktualizacji pyta o zgodę na dostęp, co blokuje
poranny cykl bez człowieka — dlatego domyślnie wyłączony do czasu podpisania aplikacji (P2-1); plik .env ma
uprawnienia 600. Wymuszenie: PERFO_KEYRING=1 / wyłączenie: PERFO_KEYRING=0.

Migracja jest automatyczna: przy starcie wartości z .env i plik google_token.json trafiają do magazynu
i są usuwane z dysku.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

log = logging.getLogger("perfo.secrets")

SERVICE = "PerfoDaily"
# pole ustawień → klucz w .env / w magazynie
SECRET_FIELDS = {
    "google_oauth_client_secret": "GOOGLE_OAUTH_CLIENT_SECRET",
    "google_ads_developer_token": "GOOGLE_ADS_DEVELOPER_TOKEN",
    "anthropic_api_key": "ANTHROPIC_API_KEY",
    "github_web_token": "GITHUB_WEB_TOKEN",
    "price_monitor_password": "PRICE_MONITOR_PASSWORD",
    "smtp_password": "SMTP_PASSWORD",
    "predykcja_token": "PREDYKCJA_TOKEN",
    "cloud_token": "CLOUD_TOKEN",
    "state_database_url": "STATE_DATABASE_URL",
}
TOKEN_KEY = "GOOGLE_TOKEN_JSON"

_backend_ok: bool | None = None


def enabled() -> bool:
    global _backend_ok
    flag = os.environ.get("PERFO_KEYRING", "auto").lower()
    if flag in ("0", "false", "no"):
        return False
    if flag == "auto" and sys.platform != "win32":
        return False
    if _backend_ok is None:
        try:
            import keyring
            from keyring.backends import fail
            if isinstance(keyring.get_keyring(), fail.Keyring) and sys.platform == "win32":
                # w wersji zainstalowanej (PyInstaller) wykrywanie przez entry points bywa puste — wskazujemy wprost
                from keyring.backends import Windows
                keyring.set_keyring(Windows.WinVaultKeyring())
            _backend_ok = not isinstance(keyring.get_keyring(), fail.Keyring)
        except Exception:  # noqa: BLE001
            _backend_ok = False
        if not _backend_ok:
            log.warning("magazyn systemowy niedostępny — sekrety zostają w pliku .env")
    return bool(_backend_ok)


def storage_name() -> str:
    if not enabled():
        return "plik .env w katalogu danych (tylko dla tego użytkownika)"
    return "Menedżer poświadczeń Windows" if sys.platform == "win32" else "Pęk kluczy" if sys.platform == "darwin" else "magazyn systemowy"


def get(key: str) -> str | None:
    if not enabled():
        return None
    try:
        import keyring
        return keyring.get_password(SERVICE, key)
    except Exception:  # noqa: BLE001
        log.exception("odczyt %s", key)
        return None


def put(key: str, value: str | None) -> bool:
    if not enabled():
        return False
    import keyring
    try:
        if value:
            keyring.set_password(SERVICE, key, value)
        else:
            try:
                keyring.delete_password(SERVICE, key)
            except keyring.errors.PasswordDeleteError:
                pass
        return True
    except Exception:  # noqa: BLE001
        log.exception("zapis %s", key)
        return False


def strip_env(env_path: Path, keys: set[str]) -> None:
    if not env_path.exists():
        return
    lines = env_path.read_text(encoding="utf-8").splitlines()
    kept = [ln for ln in lines if ln.split("=", 1)[0] not in keys]
    if kept != lines:
        env_path.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
        protect(env_path)


def protect(path: Path) -> None:
    if sys.platform != "win32":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def load_into(settings) -> None:
    """Przy starcie: migracja z .env/pliku tokenu do magazynu i wczytanie sekretów do ustawień."""
    env_path = settings.data_dir / ".env"
    if env_path.exists():
        protect(env_path)
    if not enabled():
        return
    moved = set()
    for field, key in SECRET_FIELDS.items():
        current = getattr(settings, field, "") or ""
        stored = get(key)
        if stored:
            setattr(settings, field, stored)
        elif current and put(key, current):
            moved.add(key)
    if moved:
        strip_env(env_path, moved)
        log.info("przeniesiono do magazynu systemowego: %s", ", ".join(sorted(moved)))
    tok = settings.data_dir / "google_token.json"
    if tok.exists() and not get(TOKEN_KEY):
        try:
            if put(TOKEN_KEY, tok.read_text(encoding="utf-8")):
                tok.unlink()
                log.info("token Google przeniesiony do magazynu systemowego")
        except OSError:
            log.exception("migracja tokenu Google")
