from __future__ import annotations

import datetime as dt
import json
import logging
import re
import threading

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import current_user, require_account_access, require_role
from ..models import Account, ImportBatch, User
from ..pipeline.csv_import import REQUIRED, SOURCES, import_csv
from ..pipeline.synthetic import generate
from ..security import audit

log = logging.getLogger("perfo.imports")
_sync_lock = threading.Lock()   # dwa duże pobierania naraz blokowały SQLite
router = APIRouter(prefix="/api/imports", tags=["imports"])

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


@router.get("/sources")
def sources(_: User = Depends(current_user)):
    return [{"source": s, "required_columns": REQUIRED[s]} for s in SOURCES]


@router.get("")
def list_batches(account: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    stmt = select(ImportBatch).order_by(ImportBatch.imported_at.desc()).limit(200)
    if account:
        require_account_access(account, user)
        stmt = stmt.where(ImportBatch.account == account)
    rows = db.execute(stmt).scalars().all()
    return [{"id": b.id, "account": b.account, "source": b.source, "filename": b.filename, "rows": b.rows,
             "date_min": b.date_min, "date_max": b.date_max, "warnings": b.warnings, "imported_at": b.imported_at}
            for b in rows if user.can_see(b.account)]


@router.post("/csv")
async def upload_csv(request: Request, account: str = Form(...), source: str = Form(...),
                     file: UploadFile = File(...), user: User = Depends(require_role("specialist", "lead", "admin")),
                     db: Session = Depends(get_db)):
    require_account_access(account, user)
    if db.get(Account, account) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego konta")
    if source not in SOURCES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Źródło musi być jednym z {list(SOURCES)}")
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Plik większy niż 50 MB")
    filename = _SAFE_NAME.sub("_", file.filename or "upload.csv")[:120]
    try:
        res = import_csv(db, raw, source, account, filename, user.id)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    # kopia pliku do katalogu importów (audyt / re-import)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    (settings.imports_dir / f"{stamp}_{account}_{source}_{filename}").write_bytes(raw)
    audit(db, request, user.id, "csv_import", "import", res.batch_id,
          {"account": account, "source": source, "rows": res.rows, "filename": filename})
    db.commit()
    return {"batch_id": res.batch_id, "rows": res.rows, "date_min": res.date_min, "date_max": res.date_max,
            "warnings": res.warnings, "columns_mapped": res.columns_mapped}


@router.get("/connectors")
def connectors_status(account: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_account_access(account, user)
    acc = db.get(Account, account)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego konta")
    return {"ads_configured": settings.ads_configured, "ga4_configured": settings.ga4_configured,
            "customer_id": acc.customer_id, "ga4_property": acc.ga4_property, "lookback_days": settings.sync_lookback_days}


@router.post("/connectors/check")
def connectors_check(account: str, user: User = Depends(require_role("lead", "admin")), db: Session = Depends(get_db)):
    require_account_access(account, user)
    acc = db.get(Account, account)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego konta")
    from ..pipeline.api_sync import check_connections
    return {"lines": check_connections(acc)}


@router.post("/sync")
def sync_api(request: Request, account: str, days: int | None = None,
             user: User = Depends(require_role("lead", "admin")), db: Session = Depends(get_db)):
    require_account_access(account, user)
    acc = db.get(Account, account)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego konta")
    if days is not None and not 1 <= days <= 90:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "days musi być w zakresie 1–90")
    from ..pipeline.api_sync import sync_account
    if not _sync_lock.acquire(blocking=False):
        raise HTTPException(status.HTTP_409_CONFLICT, "Pobieranie już trwa — poczekaj, aż się skończy (duże konto: kilka minut).")
    try:
        results = sync_account(db, acc, days=days, user_id=user.id)
    finally:
        _sync_lock.release()
    safe = json.loads(json.dumps(results, default=str))   # daty / typy numpy → tekst (log audytu to JSON)
    try:
        audit(db, request, user.id, "api_sync", "account", account, {"days": days, "results": safe})
        db.commit()
    except Exception:  # noqa: BLE001 — dane już zapisane; nie gubimy wyniku przez log audytu
        db.rollback()
        log.exception("audit api_sync")
    return {"results": safe}


@router.post("/demo")
def seed_demo(request: Request, days: int = 60, user: User = Depends(require_role("admin")),
              db: Session = Depends(get_db)):
    if settings.is_prod:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Dane demo są wyłączone w prod")
    if db.scalar(select(func.count()).select_from(ImportBatch)):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "W bazie są już prawdziwe dane — demo by je wymieszało. Dane demo służą tylko do pierwszego pokazu.")
    run_date = dt.date.today() - dt.timedelta(days=1)
    counts = generate(db, run_date, days=days)
    audit(db, request, user.id, "demo_seed", detail={"days": days})
    db.commit()
    return {"run_date": run_date, "counts": counts}
