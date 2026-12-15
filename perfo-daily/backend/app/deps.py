"""Zależności FastAPI: bieżący użytkownik, role, dostęp do konta."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from .db import get_db
from .models import User, UserSession
from .security import check_csrf, check_origin, load_session


def current_session(request: Request, db: Session = Depends(get_db)) -> UserSession:
    sess = load_session(db, request)
    if sess is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wymagane logowanie")
    check_origin(request)
    check_csrf(request, sess)
    return sess


def current_user(sess: UserSession = Depends(current_session), db: Session = Depends(get_db)) -> User:
    user = db.get(User, sess.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Konto nieaktywne")
    return user


def require_role(*roles: str):
    def _dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles and user.role != "admin":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Brak uprawnień")
        return user
    return _dep


def require_account_access(account: str, user: User) -> None:
    if not user.can_see(account):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Brak dostępu do konta {account}")
