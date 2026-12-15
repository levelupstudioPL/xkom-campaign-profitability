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
from ..security import audit, create_session, hash_password, set_session_cookie, validate_password

router = APIRouter(prefix="/api/setup", tags=["setup"])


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


def settings_version() -> str:
    try:
        from .. import __version__
        return __version__
    except Exception:
        return "dev"
