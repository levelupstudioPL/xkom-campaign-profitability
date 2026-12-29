"""Logowanie kontem Google (OAuth) z poziomu aplikacji — dla GA4 Data API i Google Ads API.

Przepływ: przycisk „Połącz konto Google” → /api/google/auth zwraca URL zgody → użytkownik loguje się w przeglądarce →
Google przekierowuje na /api/google/callback (loopback 127.0.0.1) → zapisujemy refresh token w katalogu danych
(google_token.json, tylko dla użytkownika systemu). Klient OAuth (client id/secret, typ „Desktop app”) z projektu GCP
zapisuje admin w Ustawieniach Google; w Google Cloud taki klient ma zawsze dozwolone przekierowania na 127.0.0.1.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import secrets
import threading
from pathlib import Path

from ..config import settings

log = logging.getLogger("perfo.google_auth")

SCOPES = ["https://www.googleapis.com/auth/analytics.readonly", "https://www.googleapis.com/auth/adwords",
          "https://www.googleapis.com/auth/content",          # P1-2: Merchant Center (Merchant API, tylko odczyt raportów)
          "https://www.googleapis.com/auth/userinfo.email", "openid"]
MERCHANT_SCOPE = "https://www.googleapis.com/auth/content"
_pending: dict[str, dict] = {}
_lock = threading.Lock()


def token_path() -> Path:
    return settings.data_dir / "google_token.json"


def _read_token() -> dict | None:
    """Token Google: magazyn systemowy (P2-2) albo plik google_token.json."""
    from .. import secret_store
    raw = secret_store.get(secret_store.TOKEN_KEY)
    if raw is None:
        p = token_path()
        if not p.exists():
            return None
        raw = p.read_text(encoding="utf-8")
    return json.loads(raw)


def _write_token(data: dict) -> None:
    from .. import secret_store
    raw = json.dumps(data)
    if secret_store.put(secret_store.TOKEN_KEY, raw):
        token_path().unlink(missing_ok=True)
        return
    p = token_path()
    p.write_text(raw, encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def client_config() -> dict | None:
    cid = settings.google_oauth_client_id or settings.google_ads_client_id
    sec = settings.google_oauth_client_secret or settings.google_ads_client_secret
    if not (cid and sec):
        return None
    return {"installed": {"client_id": cid, "client_secret": sec, "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                          "token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": ["http://127.0.0.1"]}}


def status() -> dict:
    info = {"client_configured": client_config() is not None, "connected": False, "email": None, "connected_at": None,
            "scopes": []}
    try:
        data = _read_token()
        if data:
            info.update({"connected": bool(data.get("refresh_token")), "email": data.get("email"),
                         "connected_at": data.get("connected_at"), "scopes": data.get("scopes", [])})
    except Exception:
        info["error"] = "uszkodzony token"
    return info


def start_flow(redirect_uri: str) -> str:
    from google_auth_oauthlib.flow import Flow
    cfg = client_config()
    if cfg is None:
        raise RuntimeError("Brak klienta OAuth: wpisz Client ID i Client Secret w Ustawieniach Google")
    # PKCE: verifier generujemy sami i trzymamy przy stanie — callback tworzy nowy Flow i musi go dostać
    verifier = secrets.token_urlsafe(64)
    flow = Flow.from_client_config(cfg, scopes=SCOPES, redirect_uri=redirect_uri, code_verifier=verifier,
                                   autogenerate_code_verifier=False)
    state = secrets.token_urlsafe(24)
    url, state = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="true", state=state)
    with _lock:
        for k in [k for k, v in _pending.items() if v["ts"] < dt.datetime.now(dt.UTC) - dt.timedelta(minutes=15)]:
            _pending.pop(k, None)
        _pending[state] = {"redirect_uri": redirect_uri, "code_verifier": verifier, "ts": dt.datetime.now(dt.UTC)}
    return url


def finish_flow(state: str, code: str) -> dict:
    from google_auth_oauthlib.flow import Flow
    with _lock:
        pend = _pending.pop(state, None)
    if pend is None:
        raise RuntimeError("Nieznany lub przeterminowany stan autoryzacji — zacznij od nowa")
    flow = Flow.from_client_config(client_config(), scopes=SCOPES, redirect_uri=pend["redirect_uri"],
                                   code_verifier=pend["code_verifier"], autogenerate_code_verifier=False)
    flow.fetch_token(code=code)
    creds = flow.credentials
    email = None
    try:
        import requests
        r = requests.get("https://www.googleapis.com/oauth2/v3/userinfo", headers={"Authorization": f"Bearer {creds.token}"}, timeout=10)
        if r.ok:
            email = r.json().get("email")
    except Exception:
        pass
    data = {"refresh_token": creds.refresh_token, "scopes": list(creds.scopes or SCOPES),
            "email": email, "connected_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds")}
    if not data["refresh_token"]:
        raise RuntimeError("Google nie zwrócił refresh tokenu — odłącz aplikację w koncie Google (Bezpieczeństwo → Aplikacje) i połącz ponownie")
    _write_token(data)
    return data


def disconnect() -> None:
    from .. import secret_store
    secret_store.put(secret_store.TOKEN_KEY, None)
    token_path().unlink(missing_ok=True)


def credentials():
    """google.oauth2.credentials.Credentials z zapisanego tokenu albo None."""
    cfg = client_config()
    data = _read_token()
    if not data or cfg is None:
        return None
    from google.oauth2.credentials import Credentials
    if not data.get("refresh_token"):
        return None
    # token=None celowo: zapisany token dostępu żyje godzinę, a bez daty wygaśnięcia google-auth uznaje go za wiecznie
    # ważny i nie odświeża (GA4: 401 po godzinie od połączenia konta). Bez niego pierwsze wywołanie pobiera świeży.
    return Credentials(token=None, refresh_token=data["refresh_token"], token_uri=cfg["installed"]["token_uri"],
                       client_id=cfg["installed"]["client_id"], client_secret=cfg["installed"]["client_secret"])


def refresh_token_value() -> str | None:
    try:
        data = _read_token()
        return data.get("refresh_token") if data else None
    except Exception:
        return None
