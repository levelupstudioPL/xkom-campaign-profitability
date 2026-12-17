"""Połączenie z Google z poziomu aplikacji: ustawienia klienta OAuth / developer tokenu (admin) i logowanie kontem Google."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import predykcja_export, secret_store, web_export
from ..config import settings
from ..connectors import google_auth
from ..db import get_db
from ..deps import current_user, require_role
from ..models import User
from ..security import audit

router = APIRouter(prefix="/api/google", tags=["google"])

_ENV_KEYS = {
    "google_oauth_client_id": "GOOGLE_OAUTH_CLIENT_ID",
    "google_oauth_client_secret": "GOOGLE_OAUTH_CLIENT_SECRET",
    "google_ads_developer_token": "GOOGLE_ADS_DEVELOPER_TOKEN",
    "google_ads_login_customer_id": "GOOGLE_ADS_LOGIN_CUSTOMER_ID",
    "anthropic_api_key": "ANTHROPIC_API_KEY",
    "anthropic_model": "ANTHROPIC_MODEL",
    "github_web_repo": "GITHUB_WEB_REPO",
    "github_web_token": "GITHUB_WEB_TOKEN",
    "github_web_branch": "GITHUB_WEB_BRANCH",
    "web_url": "WEB_URL",
    "price_monitor_url": "PRICE_MONITOR_URL",
    "price_monitor_user": "PRICE_MONITOR_USER",
    "price_monitor_password": "PRICE_MONITOR_PASSWORD",
    "price_monitor_accounts": "PRICE_MONITOR_ACCOUNTS",
    "smtp_host": "SMTP_HOST",
    "smtp_port": "SMTP_PORT",
    "smtp_security": "SMTP_SECURITY",
    "smtp_user": "SMTP_USER",
    "smtp_password": "SMTP_PASSWORD",
    "smtp_from": "SMTP_FROM",
    "brief_auto_send": "BRIEF_AUTO_SEND",
    "predykcja_repo": "PREDYKCJA_REPO",
    "predykcja_token": "PREDYKCJA_TOKEN",
    "predykcja_branch": "PREDYKCJA_BRANCH",
}


def _mask(v: str) -> str:
    return "" if not v else (v[:4] + "…" + v[-4:] if len(v) > 10 else "••••")


@router.get("/status")
def google_status(user: User = Depends(current_user)):
    st = google_auth.status()
    return {**st, "settings": {
        "google_oauth_client_id": settings.google_oauth_client_id or settings.google_ads_client_id,
        "google_oauth_client_secret": _mask(settings.google_oauth_client_secret or settings.google_ads_client_secret),
        "google_ads_developer_token": _mask(settings.google_ads_developer_token),
        "google_ads_login_customer_id": settings.google_ads_login_customer_id,
        "anthropic_api_key": _mask(settings.anthropic_api_key),
        "anthropic_model": settings.anthropic_model,
        "github_web_repo": settings.github_web_repo,
        "github_web_token": _mask(settings.github_web_token),
        "github_web_branch": settings.github_web_branch,
        "web_url": settings.web_url,
        "price_monitor_url": settings.price_monitor_url,
        "price_monitor_user": settings.price_monitor_user,
        "price_monitor_password": _mask(settings.price_monitor_password),
        "price_monitor_accounts": settings.price_monitor_accounts,
        "smtp_host": settings.smtp_host, "smtp_port": str(settings.smtp_port), "smtp_security": settings.smtp_security,
        "smtp_user": settings.smtp_user, "smtp_password": _mask(settings.smtp_password), "smtp_from": settings.smtp_from,
        "brief_auto_send": "true" if settings.brief_auto_send else "false",
        "predykcja_repo": settings.predykcja_repo,
        "predykcja_token": _mask(settings.predykcja_token),
        "predykcja_branch": settings.predykcja_branch,
    }, "claude_configured": bool(settings.anthropic_api_key), "web_configured": web_export.web_configured(),
        "predykcja_configured": predykcja_export.skonfigurowany(), "predykcja_last": _PRED_STAN,
        "secrets_storage": secret_store.storage_name(),
        "merchant_scope": "https://www.googleapis.com/auth/content" in (google_auth.status().get("scopes") or []),
        "can_edit": user.role == "admin"}


class GoogleSettingsIn(BaseModel):
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: str | None = None
    google_ads_developer_token: str | None = None
    google_ads_login_customer_id: str | None = None
    anthropic_api_key: str | None = None
    anthropic_model: str | None = None
    github_web_repo: str | None = None
    github_web_token: str | None = None
    github_web_branch: str | None = None
    web_url: str | None = None
    price_monitor_url: str | None = None
    price_monitor_user: str | None = None
    price_monitor_password: str | None = None
    price_monitor_accounts: str | None = None
    smtp_host: str | None = None
    smtp_port: str | None = None
    smtp_security: str | None = None
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    brief_auto_send: str | None = None
    predykcja_repo: str | None = None
    predykcja_token: str | None = None
    predykcja_branch: str | None = None


@router.patch("/settings")
def save_settings(body: GoogleSettingsIn, request: Request, user: User = Depends(require_role("admin")),
                  db: Session = Depends(get_db)):
    """Zapis do pliku .env w katalogu danych + podmiana w działającym procesie."""
    env_path = settings.data_dir / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    changed = []
    for field, key in _ENV_KEYS.items():
        val = getattr(body, field)
        if val is None:
            continue
        val = val.strip()
        if field == "google_ads_login_customer_id":
            val = re.sub(r"[^0-9]", "", val)
        typed: object = val
        if field == "smtp_port":
            if val and not val.isdigit():
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Port SMTP to liczba (zwykle 465 albo 587)")
            typed = int(val or 587)
        elif field == "smtp_security":
            if val not in ("", "starttls", "ssl", "none"):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Szyfrowanie SMTP: starttls, ssl albo none")
            typed = val or "starttls"
        elif field == "brief_auto_send":
            typed = val.lower() in ("1", "true", "tak", "yes")
        setattr(settings, field, typed)
        lines = [ln for ln in lines if not ln.startswith(key + "=")]
        # P2-2: hasła i klucze do magazynu systemowego (gdy dostępny), reszta do .env
        in_store = field in secret_store.SECRET_FIELDS and secret_store.put(key, val)
        if val and not in_store:
            lines.append(f"{key}={val}")
        changed.append(key)
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    secret_store.protect(env_path)
    audit(db, request, user.id, "google_settings", detail={"keys": changed})
    db.commit()
    return google_status(user)


@router.post("/auth")
def start_auth(request: Request, user: User = Depends(require_role("lead", "admin"))):
    host = request.headers.get("host", f"127.0.0.1:{settings.port}")
    # Google wymaga loopback IP dla klienta typu Desktop; "localhost" też jest akceptowany
    redirect_uri = f"{request.url.scheme}://{host}/api/google/callback"
    try:
        url = google_auth.start_flow(redirect_uri)
    except Exception as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    return {"auth_url": url, "redirect_uri": redirect_uri}


@router.get("/callback", response_class=HTMLResponse)
def callback(state: str = "", code: str = "", error: str = ""):
    if error or not code:
        return HTMLResponse(_page("Nie udało się połączyć z Google", f"Google zwrócił: {error or 'brak kodu'}. Wróć do aplikacji i spróbuj ponownie."), status_code=400)
    try:
        data = google_auth.finish_flow(state, code)
    except Exception as e:
        return HTMLResponse(_page("Nie udało się połączyć z Google", str(e)), status_code=400)
    return HTMLResponse(_page("Połączono z Google", f"Konto {data.get('email') or ''} jest połączone z Perfo Daily. Możesz zamknąć tę kartę i wrócić do aplikacji."))


@router.post("/web/publish")
def web_publish(request: Request, user: User = Depends(require_role("lead", "admin")), db: Session = Depends(get_db)):
    """Eksport listy dnia / statusu / historii i push do repo (Netlify publikuje)."""
    if not web_export.web_configured():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Podgląd web nie jest skonfigurowany (repo + token)")
    try:
        res = web_export.publish(db)
    except Exception as e:  # noqa: BLE001
        audit(db, request, user.id, "web_publish_failed", detail={"error": str(e)[:300]})
        db.commit()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Publikacja nieudana: {e}") from e
    audit(db, request, user.id, "web_publish", detail={"commit": res.get("commit"), "bytes": res["bytes"]})
    db.commit()
    return {**res, "web_url": settings.web_url}


_PRED_STAN: dict = {}


class PredykcjaIn(BaseModel):
    od: str | None = None   # jednorazowe uzupełnienie historii, np. 2025-08-01


def _pred_w_tle(od, user_id: str):
    import datetime as _dt

    from ..db import SessionLocal
    _PRED_STAN.clear()
    _PRED_STAN.update({"status": "trwa", "od": od, "start": _dt.datetime.now().isoformat(timespec="seconds")})
    try:
        with SessionLocal() as db:
            res = predykcja_export.publikuj(db, _dt.date.fromisoformat(od) if od else None)
            _PRED_STAN.update({"status": "ok", **{k: res.get(k) for k in ("commit", "bytes", "linie")}})
    except Exception as e:  # noqa: BLE001
        _PRED_STAN.update({"status": "błąd", "blad": str(e)[:300]})
    _PRED_STAN["koniec"] = _dt.datetime.now().isoformat(timespec="seconds")


@router.post("/predykcja/publish")
def predykcja_publish(body: PredykcjaIn, request: Request, user: User = Depends(require_role("lead", "admin")),
                      db: Session = Depends(get_db)):
    """Ruch Apple (GA4 + Ads) → predykcja/dane/ruch.json w repo predykcji. Działa w tle (historia może trwać minuty)."""
    import datetime as _dt
    import threading
    if not predykcja_export.skonfigurowany():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Eksport do predykcji nie jest skonfigurowany (repo + token)")
    if _PRED_STAN.get("status") == "trwa":
        raise HTTPException(status.HTTP_409_CONFLICT, "Eksport już trwa")
    if body.od:
        try:
            _dt.date.fromisoformat(body.od)
        except ValueError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Data „od” w formacie RRRR-MM-DD") from e
    audit(db, request, user.id, "predykcja_publish", detail={"od": body.od})
    db.commit()
    threading.Thread(target=_pred_w_tle, args=(body.od, user.id), daemon=True).start()
    return {"started": True}


@router.post("/disconnect")
def disconnect(request: Request, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    google_auth.disconnect()
    audit(db, request, user.id, "google_disconnect")
    db.commit()
    return {"connected": False}


def _page(title: str, text: str) -> str:
    return f"""<!doctype html><html lang="pl"><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font-family:Segoe UI,system-ui,sans-serif;background:#f4f5f7;display:flex;align-items:center;justify-content:center;height:100vh;margin:0}}
.b{{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:24px;max-width:460px}}h1{{font-size:20px;margin:0 0 8px}}p{{color:#374151}}</style></head>
<body><div class="b"><h1>{title}</h1><p>{text}</p></div></body></html>"""
