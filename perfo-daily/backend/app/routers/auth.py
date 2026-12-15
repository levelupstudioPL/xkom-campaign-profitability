from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_session, current_user, require_role
from ..models import ROLES, User, UserSession
from ..security import (
    _DUMMY_HASH,
    audit,
    check_login_rate_limit,
    clear_session_cookie,
    client_ip,
    create_session,
    destroy_all_sessions,
    destroy_session,
    hash_password,
    is_locked,
    record_login_attempt,
    register_failure,
    register_success,
    set_session_cookie,
    validate_password,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    role: str
    accounts: list[str]
    must_change_password: bool
    csrf_token: str | None = None


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str


class CreateUserIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str
    role: str = "specialist"
    accounts: list[str] = []


def _user_out(user: User, csrf: str | None = None) -> UserOut:
    return UserOut(id=user.id, email=user.email, name=user.name, role=user.role,
                   accounts=user.accounts or [], must_change_password=user.must_change_password,
                   csrf_token=csrf)


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    check_login_rate_limit(db, ip)
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    generic = HTTPException(status.HTTP_401_UNAUTHORIZED, "Nieprawidłowy e-mail lub hasło")

    if user is None:
        verify_password(body.password, _DUMMY_HASH)  # stały czas odpowiedzi
        record_login_attempt(db, ip, False)
        audit(db, request, None, "login_failed", detail={"email": body.email})
        db.commit()
        raise generic
    if not user.is_active:
        record_login_attempt(db, ip, False)
        db.commit()
        raise generic
    if is_locked(user):
        record_login_attempt(db, ip, False)
        audit(db, request, user.id, "login_locked")
        db.commit()
        raise HTTPException(status.HTTP_423_LOCKED, "Konto tymczasowo zablokowane po zbyt wielu próbach")
    if not verify_password(body.password, user.password_hash):
        register_failure(user)
        record_login_attempt(db, ip, False)
        audit(db, request, user.id, "login_failed")
        db.commit()
        raise generic

    register_success(user)
    record_login_attempt(db, ip, True)
    token, csrf = create_session(db, user, request)
    audit(db, request, user.id, "login")
    db.commit()
    set_session_cookie(response, token)
    return _user_out(user, csrf)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db),
           sess: UserSession = Depends(current_session)):
    audit(db, request, sess.user_id, "logout")
    destroy_session(db, request)
    clear_session_cookie(response)
    return Response(status_code=204)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user), sess: UserSession = Depends(current_session)):
    return _user_out(user, sess.csrf_token)


@router.post("/change-password", response_model=UserOut)
def change_password(body: ChangePasswordIn, request: Request, response: Response,
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Obecne hasło jest nieprawidłowe")
    validate_password(body.new_password)
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nowe hasło musi być inne niż obecne")
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    destroy_all_sessions(db, user.id)           # unieważnia wszystkie sesje
    token, csrf = create_session(db, user, request)
    audit(db, request, user.id, "password_changed")
    db.commit()
    set_session_cookie(response, token)
    return _user_out(user, csrf)


# ---------------------------------------------------------------- administracja użytkownikami

@router.get("/users", response_model=list[UserOut])
def list_users(_: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    return [_user_out(u) for u in db.scalars(select(User).order_by(User.email))]


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: CreateUserIn, request: Request, admin: User = Depends(require_role("admin")),
                db: Session = Depends(get_db)):
    if body.role not in ROLES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Rola musi być jedną z {ROLES}")
    validate_password(body.password)
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(status.HTTP_409_CONFLICT, "Użytkownik o tym e-mailu już istnieje")
    user = User(email=body.email.lower(), name=body.name, password_hash=hash_password(body.password),
                role=body.role, accounts=body.accounts, must_change_password=True)
    db.add(user)
    audit(db, request, admin.id, "user_created", "user", body.email.lower(), {"role": body.role})
    db.commit()
    return _user_out(user)


class UpdateUserIn(BaseModel):
    role: str | None = None
    accounts: list[str] | None = None
    is_active: bool | None = None
    reset_password: str | None = None


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: str, body: UpdateUserIn, request: Request,
                admin: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego użytkownika")
    if body.role is not None:
        if body.role not in ROLES:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Rola musi być jedną z {ROLES}")
        user.role = body.role
    if body.accounts is not None:
        user.accounts = body.accounts
    if body.is_active is not None:
        user.is_active = body.is_active
        if not body.is_active:
            destroy_all_sessions(db, user.id)
    if body.reset_password:
        validate_password(body.reset_password)
        user.password_hash = hash_password(body.reset_password)
        user.must_change_password = True
        user.locked_until = None
        user.failed_logins = 0
        destroy_all_sessions(db, user.id)
    audit(db, request, admin.id, "user_updated", "user", user.email,
          {k: v for k, v in body.model_dump().items() if v is not None and k != "reset_password"})
    db.commit()
    return _user_out(user)
