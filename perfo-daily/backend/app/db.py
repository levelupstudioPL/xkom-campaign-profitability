from __future__ import annotations

import logging
from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings

connect_args = {"check_same_thread": False, "timeout": 60} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args, future=True)

if settings.database_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=60000")   # duże importy: drugi zapis czeka zamiast "database is locked"
        cur.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


_state_engine: Engine | None = None


def state_engine() -> Engine:
    """Silnik tabel stanu: Postgres (Neon), gdy podłączony, inaczej ta sama baza SQLite."""
    return _state_engine or engine


def use_state_engine(eng: Engine | None) -> None:
    """Kieruje modele stanu do osobnej bazy; surowe dane zostają w SQLite. Działa też w trakcie pracy serwera."""
    from . import models  # noqa: F401 — rejestracja modeli
    from .state_db import STATE_TABLES
    global _state_engine
    _state_engine = eng
    binds = {m.class_: eng for m in Base.registry.mappers if m.local_table.name in STATE_TABLES} if eng else {}
    SessionLocal.configure(binds=binds)


@event.listens_for(SessionLocal, "before_flush")
def _fit_state_rows(session, _ctx, _inst) -> None:
    """Postgres pilnuje długości VARCHAR (SQLite nie): za długie teksty przycinamy zamiast przerywać zapis."""
    if _state_engine is None:
        return
    for obj in list(session.new) + list(session.dirty):
        for c in obj.__table__.columns:
            n, v = getattr(c.type, "length", None), getattr(obj, c.key, None)
            if n and isinstance(v, str) and len(v) > n:
                setattr(obj, c.key, v[:n])


def prepare(eng: Engine, tables=None) -> None:
    Base.metadata.create_all(bind=eng, tables=tables)
    _add_missing_columns(eng, tables)


def init_db() -> None:
    from . import models  # noqa: F401 — rejestracja modeli
    prepare(engine)
    if settings.state_database_url and _state_engine is None:
        from . import state_db
        try:
            eng = state_db.make_engine(settings.state_database_url)
        except ValueError as e:
            raise RuntimeError(f"STATE_DATABASE_URL: {e}") from e
        use_state_engine(eng)
        try:
            prepare(eng, state_db.tables())
            state_db.repair_json_nulls(eng)
        except Exception as e:  # noqa: BLE001
            if settings.cloud:
                raise       # cykl bez bazy stanu nie ma gdzie zapisać kart
            # serwer lokalny ma wstać i powiedzieć, co jest nie tak (503), a nie zniknąć
            logging.getLogger("perfo.state").error("baza stanu niedostępna: %s", state_db.friendly_error(e))


def _add_missing_columns(eng: Engine, only=None) -> None:
    """Prosta migracja: kolumny dodane do istniejących tabel w nowszych wersjach (create_all ich nie dodaje)."""
    from sqlalchemy import inspect, text
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    with eng.begin() as conn:
        for table in only if only is not None else Base.metadata.sorted_tables:
            if table.name not in tables:
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl = col.type.compile(dialect=eng.dialect)
                default = ""
                if col.default is not None and getattr(col.default, "is_scalar", False):
                    v = col.default.arg
                    if isinstance(v, bool):
                        lit = str(v).upper() if eng.dialect.name == "postgresql" else int(v)
                    else:
                        lit = repr(v) if isinstance(v, str) else v
                    default = f" DEFAULT {lit}"
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}{default}'))
