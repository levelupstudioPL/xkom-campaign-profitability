"""Administracja: stan porannego cyklu (alert), kopie bazy, usuwanie danych demo, trafność reguł."""
from __future__ import annotations

import datetime as dt
import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import backup
from ..config import settings
from ..db import get_db
from ..deps import current_user, require_account_access, require_role
from ..models import (
    DISMISS_WRONG,
    Account,
    AdsAdGroupDaily,
    AdsCampaignDaily,
    AdsKeywordDaily,
    AdsProductDaily,
    AdsSearchTermDaily,
    Card,
    DailyCycle,
    Ga4CampaignDaily,
    Ga4DeviceDaily,
    Ga4LandingDaily,
    ImportBatch,
    PipelineRun,
    User,
)
from ..security import audit

router = APIRouter(prefix="/api/admin", tags=["admin"])

DAILY_MODELS = (AdsCampaignDaily, AdsAdGroupDaily, AdsSearchTermDaily, AdsKeywordDaily, AdsProductDaily,
                Ga4CampaignDaily, Ga4LandingDaily, Ga4DeviceDaily)
STALE_HOURS = 26


# ---------- P0-5: stan porannego cyklu
@router.get("/health")
def health(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Ostatni cykl dzienny + czy jest powód do alarmu. Szczegóły problemów tylko dla lead/admin."""
    last = db.execute(select(DailyCycle).order_by(DailyCycle.started_at.desc()).limit(1)).scalar_one_or_none()
    last_ok = db.execute(select(DailyCycle).where(DailyCycle.status.in_(("ok", "partial")))
                         .order_by(DailyCycle.started_at.desc()).limit(1)).scalar_one_or_none()
    now = dt.datetime.now(dt.UTC)
    has_data = bool(db.scalar(select(func.count()).select_from(ImportBatch)))
    alert, reason = None, None
    if last and last.status == "error":
        alert, reason = "error", "Poranny cykl się nie udał"
    elif last and last.status == "partial":
        alert, reason = "warning", "Poranny cykl zakończył się z błędami"
    if has_data:
        ref = last_ok.started_at if last_ok else None
        if ref is not None and ref.tzinfo is None:
            ref = ref.replace(tzinfo=dt.UTC)
        if ref is None or now - ref > dt.timedelta(hours=STALE_HOURS):
            alert, reason = "error", "Brak udanego porannego cyklu od ponad doby — czy komputer z serwerem był włączony o 7:00?"
    show = user.role in ("lead", "admin")
    return {
        "alert": alert, "reason": reason,
        "cycle_id": last.id if last else None,
        "last": None if not last else {
            "started_at": last.started_at, "finished_at": last.finished_at, "status": last.status,
            "problems": last.problems if show else [], "details": last.details if show else {}},
        "last_ok_at": last_ok.started_at if last_ok else None,
        "demo_accounts": _demo_accounts(db),
    }


def _demo_accounts(db: Session) -> list[str]:
    out = []
    for acc in db.execute(select(Account.key)).scalars().all():
        if db.scalar(select(func.count()).select_from(AdsCampaignDaily)
                     .where(AdsCampaignDaily.account == acc, AdsCampaignDaily.batch_id.is_(None))):
            out.append(acc)
    return out


# ---------- P0-2: kopie bazy
@router.get("/backups")
def backups(user: User = Depends(require_role("admin"))):
    from ..config import settings
    return {"backups": backup.list_backups(), "dir": str(backup.backup_dir()), "copy_dir": settings.backup_copy_dir or None}


@router.post("/backups")
def backup_create(request: Request, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    try:
        res = backup.backup_now("reczna")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Kopia nieudana: {e}") from e
    audit(db, request, user.id, "backup", detail={"name": res["name"]})
    db.commit()
    return res


# ---------- P0-3: usuwanie danych demo
@router.delete("/demo")
def remove_demo(request: Request, account: str, user: User = Depends(require_role("lead", "admin")),
                db: Session = Depends(get_db)):
    """Usuwa wiersze wygenerowane przez „dane demo” (bez batch_id) oraz karty i przebiegi konta policzone przed
    pierwszym prawdziwym importem; potem przelicza listę na prawdziwych danych."""
    require_account_access(account, user)
    acc = db.get(Account, account)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego konta")
    removed = {}
    for m in DAILY_MODELS:
        r = db.execute(delete(m).where(m.account == account, m.batch_id.is_(None)))
        if r.rowcount:
            removed[m.__tablename__] = r.rowcount
    # karty z demo: wszystko, co powstało przed pierwszym prawdziwym importem konta, oraz dzisiejsze otwarte
    first_real = db.scalar(select(func.min(ImportBatch.imported_at)).where(ImportBatch.account == account))
    q = delete(Card).where(Card.account == account)
    if first_real is not None:
        q = q.where((Card.run_date < first_real.date()) | (Card.status == "open"))
    removed["cards"] = db.execute(q).rowcount
    db.execute(delete(PipelineRun).where(PipelineRun.account == account))
    db.commit()
    recalculated = None
    if db.scalar(select(func.count()).select_from(AdsCampaignDaily).where(AdsCampaignDaily.account == account)) or \
            db.scalar(select(func.count()).select_from(Ga4CampaignDaily).where(Ga4CampaignDaily.account == account)):
        from ..rules.engine import run_account
        run = run_account(db, acc, dt.date.today() - dt.timedelta(days=1))
        recalculated = {"status": run.status, "cards": run.cards_created}
    audit(db, request, user.id, "demo_removed", "account", account, {"removed": removed})
    db.commit()
    return {"removed": removed, "recalculated": recalculated}


# ---------- P0-6: trafność reguł
@router.get("/rule-stats")
def rule_stats(account: str, days: int = 60, user: User = Depends(require_role("lead", "admin")),
               db: Session = Depends(get_db)):
    """Per reguła: ile kart na liście, ile zrobionych / odrzuconych (z powodem) / odłożonych, wynik weryfikacji.
    Trafność = zrobione / (zrobione + odrzucone „reguła się myli” lub „złe dane”)."""
    require_account_access(account, user)
    since = dt.date.today() - dt.timedelta(days=days)
    cards = db.execute(select(Card).where(Card.account == account, Card.run_date >= since, Card.on_shortlist)).scalars().all()
    from ..rules.engine import load_catalog
    names = {r.id: r.name for r in load_catalog()}
    stats: dict[str, dict] = {}
    for c in cards:
        s = stats.setdefault(c.rule_id, {"rule_id": c.rule_id, "name": names.get(c.rule_id, c.rule_id), "shown": 0,
                                         "done": 0, "snoozed": 0, "dismissed": 0, "open": 0, "expired": 0,
                                         "reasons": {}, "improved": 0, "no_change": 0, "worse": 0, "value_done": 0.0})
        s["shown"] += 1
        if c.status in s:
            s[c.status] += 1
        if c.status == "dismissed" and c.dismiss_reason:
            s["reasons"][c.dismiss_reason] = s["reasons"].get(c.dismiss_reason, 0) + 1
        if c.status == "done":
            s["value_done"] += c.value_pln or 0.0
        v = (c.verify_result or {}).get("status")
        if v in ("improved", "no_change", "worse"):
            s[v] += 1
    out = []
    for s in stats.values():
        wrong = sum(s["reasons"].get(k, 0) for k in DISMISS_WRONG)
        decided = s["done"] + wrong
        s["precision"] = round(s["done"] / decided, 2) if decided else None
        verified = s["improved"] + s["no_change"] + s["worse"]
        s["hit_rate"] = round(s["improved"] / verified, 2) if verified else None
        s["value_done"] = round(s["value_done"], 2)
        s["flag"] = ("do przeglądu" if (s["precision"] is not None and decided >= 3 and s["precision"] < 0.5)
                     else "ignorowana" if s["shown"] >= 5 and s["done"] + s["dismissed"] + s["snoozed"] == 0 else None)
        out.append(s)
    out.sort(key=lambda s: (s["flag"] is None, -s["shown"]))
    return {"account": account, "days": days, "rules": out}


# ---------- P1-4: ceny konkurencji — ręczne pobranie i podgląd
@router.post("/prices/sync")
def prices_sync(request: Request, account: str, user: User = Depends(require_role("lead", "admin")),
                db: Session = Depends(get_db)):
    from ..connectors import price_monitor
    require_account_access(account, user)
    if not price_monitor.configured():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Wpisz login i hasło monitoringu cen w ustawieniach")
    try:
        res = price_monitor.sync(db, account, force=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Monitoring cen: {e}") from e
    audit(db, request, user.id, "prices_sync", "account", account, {"rows": res.get("rows")})
    db.commit()
    return res


@router.get("/prices/status")
def prices_status(account: str, user: User = Depends(require_role("lead", "admin")), db: Session = Depends(get_db)):
    from ..connectors import price_monitor
    from ..models import CompetitorPrice
    require_account_access(account, user)
    n = db.scalar(select(func.count()).select_from(CompetitorPrice).where(CompetitorPrice.account == account)) or 0
    more = db.scalar(select(func.count()).select_from(CompetitorPrice).where(
        CompetitorPrice.account == account, CompetitorPrice.diff_pct > 0.05)) or 0
    gen = db.scalar(select(func.max(CompetitorPrice.generated_at)).where(CompetitorPrice.account == account))
    return {"configured": price_monitor.configured(), "enabled_for_account": account in price_monitor.accounts(),
            "products": n, "pricier_than_5pct": more, "generated_at": gen}


# ---------- P1-2: Merchant Center
@router.get("/merchant/status")
def merchant_status(account: str, user: User = Depends(require_role("lead", "admin")), db: Session = Depends(get_db)):
    from ..connectors import merchant
    require_account_access(account, user)
    acc = db.get(Account, account)
    return {"merchant_id": acc.merchant_id if acc else None, **merchant.summary(db, account)}


@router.post("/merchant/sync")
def merchant_sync(request: Request, account: str, user: User = Depends(require_role("lead", "admin")),
                  db: Session = Depends(get_db)):
    from ..connectors import merchant
    require_account_access(account, user)
    acc = db.get(Account, account)
    if acc is None or not acc.merchant_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Wpisz ID Merchant Center w Kalibracji konta")
    if not merchant.has_scope():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Brak uprawnienia do Merchant Center — rozłącz i połącz ponownie konto Google")
    try:
        res = merchant.sync(db, acc)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from e
    audit(db, request, user.id, "merchant_sync", "account", account, {"rows": res.get("rows")})
    db.commit()
    return res


# ---------------------------------------------------------------- wersja bez serwera (GitHub Actions)

class CloudSetupIn(BaseModel):
    repo: str
    token: str | None = None      # puste = zapamiętany
    first_days: str | None = "90"


@router.get("/cloud/status")
def cloud_status(_: User = Depends(require_role("admin"))):
    from .. import cloud
    return cloud.status()


@router.post("/cloud/setup")
def cloud_setup(body: CloudSetupIn, request: Request, user: User = Depends(require_role("admin")),
                db: Session = Depends(get_db)):
    """Przenosi poranny cykl do prywatnego repo: sekrety, workflow, pierwszy przebieg. Powtórka = aktualizacja."""
    from .. import cloud
    token = (body.token or "").strip() or settings.cloud_token
    if not token:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Podaj token GitHub")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", body.repo.strip()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Repo w formacie właściciel/nazwa, np. levelupstudioPL/perfo-daily-cloud")
    try:
        res = cloud.setup(db, body.repo, token, first_days=body.first_days)
    except RuntimeError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    cloud.remember(body.repo, token)
    audit(db, request, user.id, "cloud_setup", "repo", res["repo"], {"started": res["started"]})
    db.commit()
    return res


# ---------------------------------------------------------------- wspólna baza stanu (Neon)

class StateDbIn(BaseModel):
    url: str


@router.get("/state-db")
def state_db_status(_: User = Depends(require_role("admin"))):
    from .. import state_db
    return state_db.status()


@router.post("/state-db")
def state_db_connect(body: StateDbIn, request: Request, user: User = Depends(require_role("admin"))):
    """Podłącza Neon: kopiuje stan do pustej bazy, przełącza aplikację i przekazuje adres do chmury."""
    from .. import cloud, state_db
    from ..db import SessionLocal
    from ..heavy_lock import BUSY_MSG, heavy_lock
    if settings.state_database_url and body.url.strip() == settings.state_database_url:
        raise HTTPException(status.HTTP_409_CONFLICT, "Ta baza jest już podłączona")
    if not heavy_lock.acquire(blocking=False):
        raise HTTPException(status.HTTP_409_CONFLICT, BUSY_MSG)
    try:
        res = state_db.connect(body.url)
        state_db.remember(body.url.strip())
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    except Exception as e:  # noqa: BLE001 — treść błędu bez adresu i hasła
        raise HTTPException(status.HTTP_400_BAD_REQUEST, state_db.friendly_error(e)) from e
    finally:
        heavy_lock.release()
    res["cloud"] = None
    with SessionLocal() as db:
        if settings.cloud_repo and settings.cloud_token:
            try:
                cloud.setup(db, settings.cloud_repo, settings.cloud_token, first_days=None)
                res["cloud"] = "ok"
            except Exception as e:  # noqa: BLE001
                res["cloud"] = str(e)[:300]
        audit(db, request, user.id, "state_db_connected", detail={"used_existing": res["used_existing"]})
        db.commit()
    return res
