"""Etap 2 chmury: wspólna baza stanu w Postgresie (Neon).

Stan (użytkownicy, sesje, karty, „Zrobione”, wyciszenia, kalibracja, odbiorcy, wyniki cykli) jest wspólny dla cyklu
w GitHub Actions i aplikacji. Surowe dane Ads/GA4 (GB) zostają w SQLite po każdej stronie — nie mieszczą się
w darmowym planie. Żadne zapytanie nie łączy obu grup tabel, więc wystarcza podział po modelach (Session binds).
"""
from __future__ import annotations

import json
import logging
import math
import re
import ssl
from urllib.parse import unquote, urlsplit

from sqlalchemy import URL, Engine, create_engine, event, func, select, text

from .config import settings

log = logging.getLogger("perfo.state")

STATE_TABLES = ("users", "user_sessions", "audit_log", "login_attempts", "accounts", "cards", "rule_overrides",
                "rule_mutes", "pipeline_runs", "daily_cycles", "daily_briefs", "mail_recipients", "feedback")
# czego nie przenosimy przy podłączeniu: licznik prób logowania jest chwilowy
_SKIP_COPY = {"login_attempts"}


def _clean(v):
    """Postgres odrzuca NaN i znak NUL w JSON; SQLite je przyjmował."""
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, str):
        return v.replace("\x00", "")
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_clean(x) for x in v]
    return v


def parse_url(raw: str) -> tuple[URL, bool]:
    """Adres z panelu Neon (także wklejony jako polecenie psql '…') → URL dla pg8000 i informacja, czy używać TLS."""
    m = re.search(r"postgres(?:ql)?(?:\+\w+)?://[^\s'\"]+", raw or "")
    if not m:
        raise ValueError("To nie jest adres bazy Postgres — skopiuj cały „Connection string” z Neon (postgresql://…)")
    p = urlsplit(m.group(0))
    if not (p.hostname and p.username and p.password and p.path.strip("/")):
        raise ValueError("Adres jest niepełny — musi zawierać użytkownika, hasło, serwer i nazwę bazy")
    local = p.hostname in ("localhost", "127.0.0.1", "::1")
    # adres „-pooler” (PgBouncer) nie jest potrzebny przy kilku połączeniach, a komplikuje zapytania przygotowane
    host = re.sub(r"-pooler(?=\.)", "", p.hostname)
    return URL.create("postgresql+pg8000", username=unquote(p.username), password=unquote(p.password), host=host,
                      port=p.port or 5432, database=unquote(p.path.strip("/"))), not local


def make_engine(raw: str) -> Engine:
    url, tls = parse_url(raw)
    args: dict = {"timeout": 30}
    if tls:
        args["ssl_context"] = ssl.create_default_context()   # pełna weryfikacja certyfikatu
    # Neon usypia bazę po kilku minutach bezczynności — pre_ping odtwarza zerwane połączenia
    eng = create_engine(url, connect_args=args, pool_pre_ping=True, pool_recycle=240, pool_size=5, max_overflow=5,
                        json_serializer=lambda v: json.dumps(_clean(v), ensure_ascii=False))

    @event.listens_for(eng, "connect")
    def _utc(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("SET TIME ZONE 'UTC'")
        cur.close()
        dbapi_conn.commit()
    return eng


def tables():
    from . import models  # noqa: F401 — rejestracja tabel
    from .db import Base
    return [t for t in Base.metadata.sorted_tables if t.name in STATE_TABLES]


def repair_json_nulls(eng: Engine) -> None:
    """0.11.0–0.11.2 kopiowały puste pola JSON jako „null” zamiast NULL, przez co karty bez weryfikacji
    wyglądały na zweryfikowane („b/d”), a zaległe weryfikacje by się nie wykonały."""
    from sqlalchemy import JSON
    with eng.begin() as c:
        for t in tables():
            for col in t.columns:
                if isinstance(col.type, JSON) and col.nullable:
                    c.execute(text(f'UPDATE "{t.name}" SET "{col.name}" = NULL WHERE "{col.name}"::text = \'null\''))


def friendly_error(e: Exception) -> str:
    s = str(e)
    if "password authentication failed" in s or "28P01" in s:
        return "Baza odrzuciła hasło — skopiuj adres z Neon jeszcze raz (razem z hasłem)"
    if "3D000" in s or "does not exist" in s:
        return "Nie ma takiej bazy w tym projekcie Neon"
    if "CERTIFICATE_VERIFY_FAILED" in s:
        return "Sieć podmienia certyfikat połączenia z bazą (np. Fortinet) — spróbuj z innej sieci"
    if re.search(r"timed out|refused|unreachable|getaddrinfo|Can't create a connection|Name or service", s):
        return "Nie mogę połączyć się z bazą — sprawdź internet; sieć firmowa może blokować port 5432"
    return re.sub(r"://[^@\s]+@", "://***@", s)[:300]


def connect(raw: str) -> dict:
    """Podłącza bazę stanu: pusta dostaje kopię stanu z tego komputera, niepusta jest używana bez zmian."""
    from . import db as D
    eng = make_engine(raw)
    D.prepare(eng, tables())
    from .models import User
    counts: dict = {}
    with eng.begin() as dst:
        dst.execute(text("SELECT pg_advisory_xact_lock(715200)"))       # dwa serwery naraz nie skopiują stanu dwukrotnie
        existing = dst.scalar(select(func.count()).select_from(User.__table__))
        if not existing:
            src = D.SessionLocal.kw["binds"].get(User, D.engine) if D.SessionLocal.kw.get("binds") else D.engine
            with src.connect() as s:
                for t in tables():
                    if t.name in _SKIP_COPY:
                        continue
                    rows = [_fit(t, dict(r._mapping)) for r in s.execute(select(t))]
                    dst.execute(t.delete())
                    # jeden INSERT na paczkę: pg8000 wysyła executemany wiersz po wierszu (sekundy vs kilkanaście minut)
                    # wszystkie wiersze mają komplet kolumn, bo pochodzą z SELECT całej tabeli
                    for i in range(0, len(rows), 200):
                        dst.execute(t.insert().values(rows[i:i + 200]))
                    counts[t.name] = len(rows)
                    pk = list(t.primary_key.columns)[0]
                    if pk.autoincrement is True:      # po wstawieniu gotowych id licznik musi ruszyć od następnego
                        dst.execute(text(f"SELECT setval(pg_get_serial_sequence('{t.name}', '{pk.name}'), "
                                         f"COALESCE((SELECT MAX({pk.name}) FROM {t.name}), 0) + 1, false)"))
    D.use_state_engine(eng)
    log.info("baza stanu: %s", "użyto istniejącej" if existing else f"skopiowano {counts}")
    return {"copied": counts, "used_existing": bool(existing)}


def _fit(table, row: dict) -> dict:
    """SQLite nie pilnuje długości VARCHAR ani strefy czasowej, Postgres tak."""
    import datetime as dt
    for c in table.columns:
        v = row.get(c.name)
        n = getattr(c.type, "length", None)
        if isinstance(v, str):
            v = v.replace("\x00", "")
            row[c.name] = v[:n] if n else v
        elif isinstance(v, dt.datetime) and v.tzinfo is None:
            row[c.name] = v.replace(tzinfo=dt.UTC)
    return row


def status() -> dict:
    if not settings.state_database_url:
        return {"configured": False}
    try:
        host = parse_url(settings.state_database_url)[0].host
    except ValueError:
        host = "?"
    out = {"configured": True, "host": host}
    from . import db as D
    try:
        with D.state_engine().connect() as c:
            out["size_mb"] = round((c.scalar(text("SELECT pg_database_size(current_database())")) or 0) / 1048576, 1)
        out["ok"] = True
    except Exception as e:  # noqa: BLE001
        out.update({"ok": False, "error": friendly_error(e)})
    return out


def remember(raw: str) -> None:
    """Adres zawiera hasło: Menedżer poświadczeń, a gdy niedostępny — .env (600)."""
    from . import secret_store
    settings.state_database_url = raw
    env_path = settings.data_dir / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    lines = [ln for ln in lines if not ln.startswith("STATE_DATABASE_URL=")]
    if not secret_store.put("STATE_DATABASE_URL", raw or None) and raw:
        lines.append(f"STATE_DATABASE_URL={raw}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    secret_store.protect(env_path)
