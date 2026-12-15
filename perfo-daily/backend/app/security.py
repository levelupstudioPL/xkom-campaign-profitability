"""Bezpieczeństwo: hasła (bcrypt), sesje serwerowe, CSRF, lockout, rate limit, nagłówki."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import re
import secrets

import bcrypt
from fastapi import HTTPException, Request, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings
from .models import AuditLog, LoginAttempt, User, UserSession

UTC = dt.UTC


def now() -> dt.datetime:
    return dt.datetime.now(UTC)


# ---------------------------------------------------------------- hasła

_PASSWORD_RULES = [
    (re.compile(r"[a-z]"), "małą literę"),
    (re.compile(r"[A-Z]"), "wielką literę"),
    (re.compile(r"[0-9]"), "cyfrę"),
]


def validate_password(password: str) -> None:
    problems = []
    if len(password) < settings.password_min_length:
        problems.append(f"co najmniej {settings.password_min_length} znaków")
    for rx, label in _PASSWORD_RULES:
        if not rx.search(password):
            problems.append(label)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "Hasło musi zawierać: " + ", ".join(problems))


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:
        return False


# fałszywy hash do stałego czasu odpowiedzi, gdy użytkownik nie istnieje
_DUMMY_HASH = hash_password("dummy-password-for-timing-Aa1!!")


# ---------------------------------------------------------------- sesje

def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def create_session(db: Session, user: User, request: Request) -> tuple[str, str]:
    """Tworzy sesję, zwraca (token do cookie, csrf_token)."""
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    sess = UserSession(
        token_hash=_hash_token(token),
        user_id=user.id,
        csrf_token=csrf,
        expires_at=now() + dt.timedelta(hours=settings.session_ttl_hours),
        ip=client_ip(request),
        user_agent=(request.headers.get("user-agent") or "")[:255],
    )
    db.add(sess)
    return token, csrf


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(settings.session_cookie_name, path="/")


def load_session(db: Session, request: Request) -> UserSession | None:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return None
    sess = db.get(UserSession, _hash_token(token))
    if sess is None:
        return None
    t = now()
    expires = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=UTC)
    last_seen = sess.last_seen_at if sess.last_seen_at.tzinfo else sess.last_seen_at.replace(tzinfo=UTC)
    if expires < t or last_seen + dt.timedelta(minutes=settings.session_idle_minutes) < t:
        db.delete(sess)
        db.commit()
        return None
    # odświeżenie last_seen rzadziej niż co żądanie, żeby nie pisać przy każdym kliknięciu
    if (t - last_seen).total_seconds() > 60:
        sess.last_seen_at = t
        db.commit()
    return sess


def destroy_session(db: Session, request: Request) -> None:
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _hash_token(token)))
        db.commit()


def destroy_all_sessions(db: Session, user_id: str) -> None:
    db.execute(delete(UserSession).where(UserSession.user_id == user_id))


def purge_expired_sessions(db: Session) -> None:
    db.execute(delete(UserSession).where(UserSession.expires_at < now()))
    db.execute(delete(LoginAttempt).where(LoginAttempt.ts < now() - dt.timedelta(days=1)))
    db.commit()


# ---------------------------------------------------------------- CSRF i Origin

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def check_csrf(request: Request, sess: UserSession) -> None:
    if request.method in SAFE_METHODS:
        return
    header = request.headers.get("x-csrf-token", "")
    if not header or not hmac.compare_digest(header, sess.csrf_token):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Brak lub niepoprawny token CSRF")


def check_origin(request: Request) -> None:
    """Dla żądań modyfikujących wymaga Origin/Referer z listy zaufanych."""
    if request.method in SAFE_METHODS:
        return
    origin = request.headers.get("origin") or request.headers.get("referer")
    if not origin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Brak nagłówka Origin")
    # własny origin serwera (frontend serwowany z backendu, aplikacja desktopowa) jest zawsze zaufany
    host = request.headers.get("host", "")
    own = {f"{request.url.scheme}://{host}", f"https://{host}"} if host else set()
    if not any(origin.startswith(t) for t in (*settings.trusted_origins, *own)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Niezaufane źródło żądania")


# ---------------------------------------------------------------- lockout i rate limit

def client_ip(request: Request) -> str:
    # Za reverse proxy ustaw X-Forwarded-For tylko z zaufanego proxy; w dev bierzemy bezpośrednio.
    if settings.is_prod and (xff := request.headers.get("x-forwarded-for")):
        return xff.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


def check_login_rate_limit(db: Session, ip: str) -> None:
    since = now() - dt.timedelta(minutes=1)
    n = db.scalar(select(func.count()).select_from(LoginAttempt)
                  .where(LoginAttempt.ip == ip, LoginAttempt.ts >= since, LoginAttempt.success.is_(False)))
    if (n or 0) >= settings.login_rate_limit_per_minute:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Za dużo prób logowania. Spróbuj ponownie za minutę.")


def record_login_attempt(db: Session, ip: str, success: bool) -> None:
    db.add(LoginAttempt(ip=ip, success=success))


def is_locked(user: User) -> bool:
    if user.locked_until is None:
        return False
    lu = user.locked_until if user.locked_until.tzinfo else user.locked_until.replace(tzinfo=UTC)
    return lu > now()


def register_failure(user: User) -> None:
    user.failed_logins += 1
    if user.failed_logins >= settings.login_max_failures:
        user.locked_until = now() + dt.timedelta(minutes=settings.login_lockout_minutes)
        user.failed_logins = 0


def register_success(user: User) -> None:
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now()


# ---------------------------------------------------------------- audyt

def audit(db: Session, request: Request | None, user_id: str | None, action: str,
          object_type: str | None = None, object_id: str | None = None, detail: dict | None = None) -> None:
    db.add(AuditLog(user_id=user_id, action=action, object_type=object_type, object_id=object_id,
                    detail=detail, ip=client_ip(request) if request else None))


# ---------------------------------------------------------------- nagłówki

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cache-Control"] = "no-store"
        if settings.is_prod:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
            )
        return response
