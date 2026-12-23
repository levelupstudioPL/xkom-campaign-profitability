"""Kopie zapasowe bazy SQLite: spójna kopia przez API backup (działa przy pracującym serwerze, WAL)."""
from __future__ import annotations

import datetime as dt
import logging
import shutil
import sqlite3
from pathlib import Path

from .config import settings

log = logging.getLogger("perfo.backup")
KEEP = 7


def db_path() -> Path | None:
    url = settings.database_url
    if not url.startswith("sqlite:///"):
        return None
    return Path(url.removeprefix("sqlite:///"))


def backup_dir() -> Path:
    d = settings.data_dir / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_backups() -> list[dict]:
    out = []
    for p in sorted(backup_dir().glob("perfo-*.db"), reverse=True):
        st = p.stat()
        out.append({"name": p.name, "bytes": st.st_size,
                    "created_at": dt.datetime.fromtimestamp(st.st_mtime, dt.UTC).isoformat()})
    return out


def backup_now(tag: str | None = None) -> dict:
    if settings.cloud:   # chmura: baza po każdym przebiegu ląduje w wydaniu „data" repo
        return {"name": "chmura (wydanie data)", "path": None, "bytes": 0, "copy": None}
    src = db_path()
    if src is None or not src.exists():
        raise RuntimeError("Kopia działa tylko dla bazy SQLite")
    name = f"perfo-{dt.datetime.now():%Y-%m-%d_%H%M}{('-' + tag) if tag else ''}.db"
    dest = backup_dir() / name
    with sqlite3.connect(str(src)) as s, sqlite3.connect(str(dest)) as d:
        s.backup(d)
    extra = None
    if settings.backup_copy_dir:   # np. dysk sieciowy / folder synchronizowany z chmurą
        try:
            target = Path(settings.backup_copy_dir)
            target.mkdir(parents=True, exist_ok=True)
            extra = str(shutil.copy2(dest, target / name))
            _prune(target)
        except Exception as e:  # noqa: BLE001 — kopia lokalna i tak jest
            log.exception("kopia do %s", settings.backup_copy_dir)
            extra = f"błąd: {e}"
    _prune(backup_dir())
    log.info("kopia bazy: %s (%s B)", dest, dest.stat().st_size)
    return {"name": name, "path": str(dest), "bytes": dest.stat().st_size, "copy": extra}


def _prune(folder: Path) -> None:
    files = sorted(folder.glob("perfo-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in files[KEEP:]:
        p.unlink(missing_ok=True)
