from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, require_account_access, require_role
from ..models import CARD_STATUSES, DISMISS_REASONS, Account, Card, PipelineRun, RuleMute, User
from ..rules.engine import load_catalog, run_account, verify_due
from ..security import audit

router = APIRouter(prefix="/api", tags=["cards"])


class CardOut(BaseModel):
    id: str
    run_date: dt.date
    account: str
    rule_id: str
    rule_name: str | None = None
    category: str
    severity: str
    object_level: str
    object_id: str
    object_name: str
    campaign_id: str | None
    campaign_name: str | None
    title: str
    summary: str
    evidence: list
    action: dict
    related: list
    value_pln: float
    confidence: float
    urgency: int
    novelty: float
    score: float
    on_shortlist: bool
    status: str
    status_by: str | None
    status_at: dt.datetime | None
    snooze_until: dt.date | None
    dismiss_reason: str | None
    comment: str | None
    verify_due: dt.date | None
    verify_result: dict | None


_RULE_NAMES: dict[str, str] | None = None


def _rule_names() -> dict[str, str]:
    global _RULE_NAMES
    if _RULE_NAMES is None:
        _RULE_NAMES = {r.id: r.name for r in load_catalog()}
    return _RULE_NAMES


def _out(c: Card) -> CardOut:
    d = {k: getattr(c, k) for k in CardOut.model_fields if k != "rule_name"}
    d["rule_name"] = _rule_names().get(c.rule_id)
    return CardOut(**d)


def _latest_run_date(db: Session, account: str) -> dt.date | None:
    return db.scalar(select(func.max(Card.run_date)).where(Card.account == account))


@router.get("/accounts")
def list_accounts(user: User = Depends(current_user), db: Session = Depends(get_db)):
    accs = db.execute(select(Account).order_by(Account.key)).scalars().all()
    out = []
    for a in accs:
        if not user.can_see(a.key):
            continue
        last = db.execute(select(PipelineRun).where(PipelineRun.account == a.key)
                          .order_by(PipelineRun.started_at.desc()).limit(1)).scalar_one_or_none()
        out.append({"key": a.key, "name": a.name, "currency": a.currency, "customer_id": a.customer_id,
                    "target_roas": a.target_roas, "target_cpa": a.target_cpa, "monthly_budget": a.monthly_budget,
                    "last_run": {"date": last.run_date, "status": last.status, "cards": last.cards_created,
                                 "finished_at": last.finished_at, "log": last.log} if last else None})
    return out


@router.get("/cards/today")
def cards_today(account: str, date: dt.date | None = None, all: bool = False,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_account_access(account, user)
    run_date = date or _latest_run_date(db, account)
    if run_date is None:
        return {"run_date": None, "summary": None, "cards": [], "more": 0}
    stmt = select(Card).where(Card.account == account, Card.run_date == run_date)
    cards = db.execute(stmt.order_by(Card.on_shortlist.desc(), Card.score.desc())).scalars().all()
    shortlist = [c for c in cards if c.on_shortlist or all]
    summary = _summary(db, account, run_date, cards)
    return {"run_date": run_date, "summary": summary, "cards": [_out(c) for c in shortlist],
            "more": len(cards) - len(shortlist)}


def _summary(db: Session, account: str, run_date: dt.date, cards: list[Card]) -> dict:
    from ..models import AdsCampaignDaily, Ga4CampaignDaily
    cost = db.scalar(select(func.sum(AdsCampaignDaily.cost)).where(AdsCampaignDaily.account == account,
                                                                    AdsCampaignDaily.date == run_date)) or 0.0
    rev = db.scalar(select(func.sum(Ga4CampaignDaily.revenue)).where(Ga4CampaignDaily.account == account,
                                                                      Ga4CampaignDaily.date == run_date)) or 0.0
    purchases = db.scalar(select(func.sum(Ga4CampaignDaily.purchases)).where(Ga4CampaignDaily.account == account,
                                                                              Ga4CampaignDaily.date == run_date)) or 0
    if not cost and not rev:    # surowe dane są w chmurze, nie na tym komputerze — sumy zapisane z przebiegiem
        run = db.scalars(select(PipelineRun).where(PipelineRun.account == account, PipelineRun.run_date == run_date,
                                                   PipelineRun.status == "ok").order_by(PipelineRun.started_at.desc()).limit(1)).first()
        day = (run.data_quality or {}).get("day") if run else None
        if day:
            cost, rev, purchases = day.get("cost") or 0.0, day.get("revenue") or 0.0, day.get("purchases") or 0
    acc = db.get(Account, account)
    by_sev = {s: 0 for s in ("critical", "high", "medium", "low")}
    for c in cards:
        if c.on_shortlist and c.status == "open":
            by_sev[c.severity] = by_sev.get(c.severity, 0) + 1
    return {"cost": round(cost, 2), "revenue": round(rev, 2), "purchases": int(purchases),
            "roas": round(rev / cost, 2) if cost else None, "target_roas": acc.target_roas if acc else None,
            "open_by_severity": by_sev, "value_open": round(sum(c.value_pln for c in cards if c.on_shortlist and c.status == "open"), 2),
            "open": sum(1 for c in cards if c.on_shortlist and c.status == "open"),
            "done": sum(1 for c in cards if c.status == "done")}


@router.get("/cards/{card_id}", response_model=CardOut)
def get_card(card_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = db.get(Card, card_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiej karty")
    require_account_access(c.account, user)
    return _out(c)


class StatusIn(BaseModel):
    status: str
    snooze_days: int | None = Field(default=None, ge=1, le=30)
    dismiss_reason: str | None = None
    comment: str | None = Field(default=None, max_length=1000)
    mute_forever: bool = False


@router.post("/cards/{card_id}/status", response_model=CardOut)
def set_status(card_id: str, body: StatusIn, request: Request, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    c = db.get(Card, card_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiej karty")
    require_account_access(c.account, user)
    if body.status not in CARD_STATUSES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Status musi być jednym z {CARD_STATUSES}")
    now = dt.datetime.now(dt.UTC)
    today = dt.date.today()
    c.status, c.status_by, c.status_at, c.comment = body.status, user.id, now, body.comment
    c.snooze_until, c.dismiss_reason = None, None
    mute = db.get(RuleMute, c.fingerprint)
    if mute:
        db.delete(mute)
        db.flush()
    rule_cooldown = next((r.cooldown_days for r in load_catalog() if r.id == c.rule_id), 7)
    verify_days = ((c.action or {}).get("verify") or {}).get("after_days") or 7
    if body.status == "done":
        c.verify_due = today + dt.timedelta(days=int(verify_days))
        c.verify_result = None
        db.add(RuleMute(fingerprint=c.fingerprint, until=today + dt.timedelta(days=rule_cooldown),
                        reason="done", created_by=user.id))
    elif body.status == "snoozed":
        days = body.snooze_days or 1
        c.snooze_until = today + dt.timedelta(days=days)
    elif body.status == "dismissed":
        if body.dismiss_reason not in DISMISS_REASONS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Powód musi być jednym z {tuple(DISMISS_REASONS)}")
        if body.dismiss_reason == "other" and not (body.comment or "").strip():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Napisz krótko, dlaczego odrzucasz to zadanie")
        c.dismiss_reason = body.dismiss_reason
        db.add(RuleMute(fingerprint=c.fingerprint, until=None if body.mute_forever else today + dt.timedelta(days=DISMISS_REASONS[body.dismiss_reason]),
                        reason=f"dismissed:{body.dismiss_reason}", created_by=user.id))
    elif body.status == "open":
        c.verify_due, c.verify_result = None, None
    audit(db, request, user.id, "card_status", "card", c.id,
          {"status": body.status, "rule": c.rule_id, "reason": body.dismiss_reason, "snooze_days": body.snooze_days})
    db.commit()
    return _out(c)


@router.get("/history")
def history(account: str, days: int = Query(default=30, ge=1, le=365), mine: bool = False,
            status_filter: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_account_access(account, user)
    since = dt.date.today() - dt.timedelta(days=days)
    stmt = select(Card).where(Card.account == account, Card.run_date >= since, Card.status != "expired")
    if mine:
        stmt = stmt.where(Card.status_by == user.id)
    if status_filter:
        stmt = stmt.where(Card.status == status_filter)
    cards = db.execute(stmt.order_by(Card.status_at.desc().nullslast(), Card.run_date.desc())).scalars().all()
    users = {u.id: u.name for u in db.execute(select(User)).scalars().all()}
    recovered = sum(((c.verify_result or {}).get("recovered_pln_per_day") or 0.0) for c in cards)
    out = []
    for c in cards:
        d = _out(c).model_dump()
        d["status_by_name"] = users.get(c.status_by) if c.status_by else None
        out.append(d)
    return {"cards": out, "recovered_pln_per_day": round(recovered, 2),
            "counts": {s: sum(1 for c in cards if c.status == s) for s in CARD_STATUSES}}


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


@router.post("/cards/{card_id}/suggest")
def card_suggest(card_id: str, kind: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """kind: rsa_headlines | negatives | explain — propozycje Claude w kontekście karty (bez danych osobowych)."""
    from .. import llm
    c = db.get(Card, card_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiej karty")
    require_account_access(c.account, user)
    if not llm.configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Warstwa Claude nie jest skonfigurowana — admin wpisuje klucz API w Dane → Ustawienia Claude")
    extra = _llm_extra(db, c, kind)
    try:
        out = llm.run(kind, c, extra)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    except Exception as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Błąd Claude API: {e}") from e
    audit(db, request, user.id, "llm_suggest", "card", c.id, {"kind": kind, "usage": out.get("usage")})
    db.commit()
    return out


@router.post("/cards/{card_id}/ask")
def card_ask(card_id: str, body: AskIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .. import llm
    c = db.get(Card, card_id)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiej karty")
    require_account_access(c.account, user)
    if not llm.configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Warstwa Claude nie jest skonfigurowana")
    try:
        out = llm.run("ask", c, _llm_extra(db, c, "explain"), question=body.question)
    except Exception as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Błąd Claude API: {e}") from e
    audit(db, request, user.id, "llm_ask", "card", c.id, {"usage": out.get("usage")})
    db.commit()
    return out


def _llm_extra(db: Session, c: Card, kind: str) -> dict:
    """Dodatkowy kontekst z bazy: najlepsze wyszukiwane hasła grupy (do RSA) — bez danych osobowych."""
    from ..models import AdsSearchTermDaily
    extra: dict = {}
    if kind == "rsa_headlines" and c.object_level == "adgroup":
        since = dt.date.today() - dt.timedelta(days=30)
        rows = db.execute(
            select(AdsSearchTermDaily.search_term, func.sum(AdsSearchTermDaily.clicks), func.sum(AdsSearchTermDaily.conversions))
            .where(AdsSearchTermDaily.account == c.account, AdsSearchTermDaily.ad_group_id == c.object_id, AdsSearchTermDaily.date >= since)
            .group_by(AdsSearchTermDaily.search_term).order_by(func.sum(AdsSearchTermDaily.conversions).desc()).limit(15)).all()
        extra["najlepsze_wyszukiwane_hasla_30d"] = [{"haslo": t, "klikniecia": int(cl or 0), "konwersje": round(float(cv or 0), 1)} for t, cl, cv in rows]
        extra["sklep"] = "x-kom" if c.account == "xkom" else "Neonet"
    return extra


class RunIn(BaseModel):
    account: str
    run_date: dt.date | None = None
    dry_run: bool = False


@router.post("/pipeline/run")
def pipeline_run(body: RunIn, request: Request, user: User = Depends(require_role("lead", "admin")),
                 db: Session = Depends(get_db)):
    acc = db.get(Account, body.account)
    if acc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego konta")
    require_account_access(acc.key, user)
    run_date = body.run_date or (dt.date.today() - dt.timedelta(days=1))
    from ..heavy_lock import BUSY_MSG, heavy_lock
    if not heavy_lock.acquire(blocking=False):
        raise HTTPException(status.HTTP_409_CONFLICT, BUSY_MSG)
    try:
        run = run_account(db, acc, run_date, dry_run=body.dry_run)
        verified = verify_due(db, dt.date.today()) if not body.dry_run else 0
    finally:
        heavy_lock.release()
    audit(db, request, user.id, "pipeline_run", "account", acc.key, {"run_date": run_date.isoformat(), "dry_run": body.dry_run})
    db.commit()
    return {"run_date": run_date, "status": run.status, "candidates": run.candidates, "cards": run.cards_created,
            "log": run.log, "data_quality": run.data_quality, "verified": verified,
            "preview": [{"rule_id": c.rule_id, "title": c.title, "value_pln": c.value_pln, "score": c.score,
                         "severity": c.severity, "on_shortlist": c.on_shortlist}
                        for c in getattr(run, "_cards", [])] if body.dry_run else None}
