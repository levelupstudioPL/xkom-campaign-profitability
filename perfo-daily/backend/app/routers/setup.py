"""Kreator pierwszego uruchomienia: dopóki w bazie nie ma żadnego użytkownika, można założyć administratora
z przeglądarki. Po założeniu pierwszego konta endpoint jest martwy (409)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import FROZEN, settings
from ..db import get_db
from ..models import User
from ..pipeline.accounts import sync_accounts_from_yaml
from ..security import audit, create_session, destroy_all_sessions, hash_password, set_session_cookie, validate_password

router = APIRouter(prefix="/api/setup", tags=["setup"])

RESET_TTL_MINUTES = 30


def _reset_file():
    return settings.data_dir / "reset_token.txt"


def create_reset_token() -> str:
    """Jednorazowy token resetu hasła (plik w katalogu danych, tylko lokalny użytkownik systemu ma do niego dostęp)."""
    import datetime as dt
    import os
    import secrets
    token = secrets.token_urlsafe(32)
    f = _reset_file()
    f.write_text(f"{token}\n{(dt.datetime.now(dt.UTC) + dt.timedelta(minutes=RESET_TTL_MINUTES)).isoformat()}", encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return token


def _valid_reset(token: str) -> bool:
    import datetime as dt
    import hmac
    f = _reset_file()
    if not token or not f.exists():
        return False
    try:
        saved, exp = f.read_text(encoding="utf-8").splitlines()[:2]
        return hmac.compare_digest(saved.strip(), token) and dt.datetime.fromisoformat(exp.strip()) > dt.datetime.now(dt.UTC)
    except Exception:
        return False


def _local_only(request: Request) -> None:
    host = (request.client.host if request.client else "") or ""
    if request.headers.get("x-forwarded-for"):
        host = ""   # za reverse proxy (VPS) „127.0.0.1" to proxy, nie użytkownik — reset tylko przez SSH: cli reset-password
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Tę operację wykonuje się z komputera, na którym działa serwer")


def _needs_setup(db: Session) -> bool:
    return (db.scalar(select(func.count()).select_from(User)) or 0) == 0


@router.get("/status")
def setup_status(db: Session = Depends(get_db)):
    return {"needs_setup": _needs_setup(db), "installed": FROZEN, "data_dir": str(settings.data_dir),
            "version": settings_version()}


class SetupIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str
    demo_data: bool = False


@router.post("/admin")
def create_first_admin(body: SetupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if not _needs_setup(db):
        raise HTTPException(status.HTTP_409_CONFLICT, "Konfiguracja początkowa została już wykonana")
    # tylko z tego samego komputera / zaufanego originu — kreator nie jest dostępny zdalnie bez konfiguracji
    host = (request.client.host if request.client else "") or ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient") and not settings.is_prod:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Pierwszego administratora zakłada się z komputera, na którym działa serwer")
    validate_password(body.password)
    user = User(email=body.email.lower(), name=body.name, password_hash=hash_password(body.password), role="admin")
    db.add(user)
    db.flush()
    sync_accounts_from_yaml(db)
    if body.demo_data and not settings.is_prod:
        import datetime as dt

        from ..models import Account
        from ..pipeline.synthetic import generate
        from ..rules.engine import run_account
        run_date = dt.date.today() - dt.timedelta(days=1)
        generate(db, run_date, days=60)
        for acc in db.execute(select(Account)).scalars().all():
            run_account(db, acc, run_date)
    token, csrf = create_session(db, user, request)
    audit(db, request, user.id, "setup_admin_created", "user", user.email, {"demo": body.demo_data})
    db.commit()
    set_session_cookie(response, token)
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "accounts": [],
            "must_change_password": False, "csrf_token": csrf}


@router.post("/reset-request")
def reset_request(request: Request):
    """Aplikacja desktopowa na komputerze serwera: wygeneruj jednorazowy link resetu (tylko z 127.0.0.1)."""
    _local_only(request)
    return {"reset_url": f"{request.url.scheme}://{request.headers.get('host', '127.0.0.1')}/?reset={create_reset_token()}"}


@router.get("/reset/{token}")
def reset_info(token: str, request: Request, db: Session = Depends(get_db)):
    _local_only(request)
    if not _valid_reset(token):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link resetu jest nieważny lub wygasł — uruchom „Resetuj hasło administratora” ponownie")
    users = db.execute(select(User).order_by(User.role, User.email)).scalars().all()
    return {"users": [{"email": u.email, "name": u.name, "role": u.role} for u in users]}


class ResetIn(BaseModel):
    token: str
    email: EmailStr
    new_password: str


@router.post("/reset")
def reset_password(body: ResetIn, request: Request, response: Response, db: Session = Depends(get_db)):
    _local_only(request)
    if not _valid_reset(body.token):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Link resetu jest nieważny lub wygasł")
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego użytkownika")
    validate_password(body.new_password)
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    user.is_active = True
    user.failed_logins, user.locked_until = 0, None
    if user.role != "admin":
        user.role = "admin"  # reset z komputera serwera = pełne odzyskanie dostępu
    destroy_all_sessions(db, user.id)
    token, csrf = create_session(db, user, request)
    audit(db, request, user.id, "password_reset_local", "user", user.email)
    db.commit()
    try:
        _reset_file().unlink()
    except OSError:
        pass
    set_session_cookie(response, token)
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role, "accounts": user.accounts or [],
            "must_change_password": False, "csrf_token": csrf}


def settings_version() -> str:
    try:
        from .. import __version__
        return __version__
    except Exception:
        return "dev"
