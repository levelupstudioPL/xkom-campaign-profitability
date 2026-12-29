"""Widok Status: świeżość danych, przeliczenia, obsługa listy, aktywność zespołu, weryfikacje — per konto."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import Account, AdsCampaignDaily, Card, Ga4CampaignDaily, ImportBatch, PipelineRun, User
from ..pipeline.csv_import import SOURCES
from ..rules.engine import load_catalog

router = APIRouter(prefix="/api/status", tags=["status"])

CRITICAL_SOURCES = ("ads_campaign", "ga4_campaign")


def _freshness(db: Session, account: str, model) -> dict:
    return _level(db.scalar(select(func.max(model.date)).where(model.account == account)))


def _fresher(own: dict, imp: dict | None) -> dict:
    if imp and imp.get("filename") == "chmura" and (own["date_max"] is None or imp["date_max"] > own["date_max"]):
        return _level(imp["date_max"])
    return own


def _level(d: dt.date | None) -> dict:
    age = (dt.date.today() - d).days if d else None
    return {"date_max": d, "age_days": age, "level": "none" if d is None else "ok" if age <= 2 else "warn" if age <= 4 else "bad"}


@router.get("")
def status(days: int = 7, user: User = Depends(current_user), db: Session = Depends(get_db)):
    today = dt.date.today()
    since = today - dt.timedelta(days=days)
    users = {u.id: u.name for u in db.execute(select(User)).scalars().all()}
    rule_names = {r.id: r.name for r in load_catalog()}
    out = []
    for acc in db.execute(select(Account).order_by(Account.key)).scalars().all():
        if not user.can_see(acc.key):
            continue
        # --- dane
        imports = {}
        for src in SOURCES:
            b = db.execute(select(ImportBatch).where(ImportBatch.account == acc.key, ImportBatch.source == src)
                           .order_by(ImportBatch.imported_at.desc()).limit(1)).scalar_one_or_none()
            imports[src] = {"date_max": b.date_max, "imported_at": b.imported_at, "rows": b.rows, "filename": b.filename} if b else None
        fresh_ads = _freshness(db, acc.key, AdsCampaignDaily)
        fresh_ga4 = _freshness(db, acc.key, Ga4CampaignDaily)
        # --- ostatnie przeliczenie
        run = db.execute(select(PipelineRun).where(PipelineRun.account == acc.key)
                         .order_by(PipelineRun.started_at.desc()).limit(1)).scalar_one_or_none()
        # przy wspólnej bazie listy liczy chmura na swoich danych — pokaż nowszą z dwóch stron
        for src, c in ((run.data_quality or {}).get("sources") or {}).items() if run else ():
            mine = imports.get(src)
            if src in imports and c.get("date_max") and (not mine or not mine["date_max"] or c["date_max"] > mine["date_max"].isoformat()):
                imports[src] = {"date_max": dt.date.fromisoformat(c["date_max"]), "imported_at": c["imported_at"], "rows": c["rows"], "filename": "chmura"}
        fresh_ads = _fresher(fresh_ads, imports.get("ads_campaign"))
        fresh_ga4 = _fresher(fresh_ga4, imports.get("ga4_campaign"))
        run_date = db.scalar(select(func.max(Card.run_date)).where(Card.account == acc.key))
        # --- lista dnia
        today_cards = db.execute(select(Card).where(Card.account == acc.key, Card.run_date == run_date)).scalars().all() if run_date else []
        shortlist = [c for c in today_cards if c.on_shortlist]
        by_status = {s: sum(1 for c in shortlist if c.status == s) for s in ("open", "done", "snoozed", "dismissed")}
        open_crit = sum(1 for c in shortlist if c.status == "open" and c.severity == "critical")
        handled = by_status["done"] + by_status["snoozed"] + by_status["dismissed"]
        # --- zespół (ostatnie N dni)
        recent = db.execute(select(Card).where(Card.account == acc.key, Card.status_at.is_not(None),
                                               Card.run_date >= since)).scalars().all()
        team: dict[str, dict] = {}
        for c in recent:
            t = team.setdefault(c.status_by or "?", {"name": users.get(c.status_by, "?"), "done": 0, "snoozed": 0, "dismissed": 0, "value_done": 0.0, "last_at": None})
            if c.status in t:
                t[c.status] += 1
            if c.status == "done":
                t["value_done"] += c.value_pln
            if c.status_at and (t["last_at"] is None or c.status_at > t["last_at"]):
                t["last_at"] = c.status_at
        # --- weryfikacje (30 dni)
        verified = db.execute(select(Card).where(Card.account == acc.key, Card.verify_result.is_not(None),
                                                 Card.run_date >= today - dt.timedelta(days=30))).scalars().all()
        ver = {"improved": 0, "no_change": 0, "worse": 0, "no_data": 0, "recovered_pln_per_day": 0.0}
        for c in verified:
            st = (c.verify_result or {}).get("status", "no_data")
            ver[st if st in ver else "no_data"] += 1
            ver["recovered_pln_per_day"] += (c.verify_result or {}).get("recovered_pln_per_day") or 0.0
        pending_verify = db.scalar(select(func.count()).select_from(Card).where(Card.account == acc.key, Card.status == "done",
                                                                                  Card.verify_result.is_(None), Card.verify_due.is_not(None)))
        # --- reguły do przeglądu (>40% odrzuceń w 30 dni, min. 5 kart)
        stats: dict[str, dict] = {}
        for rule_id, st, n in db.execute(select(Card.rule_id, Card.status, func.count())
                                         .where(Card.account == acc.key, Card.run_date >= today - dt.timedelta(days=30))
                                         .group_by(Card.rule_id, Card.status)).all():
            s = stats.setdefault(rule_id, {"cards": 0, "dismissed": 0})
            s["cards"] += n
            if st == "dismissed":
                s["dismissed"] += n
        flagged = [{"rule_id": r, "name": rule_names.get(r, r), "dismiss_rate": round(s["dismissed"] / s["cards"], 2)}
                   for r, s in stats.items() if s["cards"] >= 5 and s["dismissed"] / s["cards"] > 0.4]
        # --- ogólny status konta
        if fresh_ads["level"] in ("none", "bad") or (run and run.status != "ok"):
            level = "bad"
        elif fresh_ads["level"] == "warn" or fresh_ga4["level"] in ("warn", "bad", "none") or open_crit > 0:
            level = "warn"
        else:
            level = "ok"
        out.append({
            "account": acc.key, "name": acc.name, "level": level,
            "data": {"ads": fresh_ads, "ga4": fresh_ga4, "imports": imports},
            "run": {"date": run.run_date, "status": run.status, "started_at": run.started_at, "finished_at": run.finished_at,
                    "candidates": run.candidates, "cards": run.cards_created, "log": run.log} if run else None,
            "list": {"run_date": run_date, "shortlist": len(shortlist), "handled": handled, "open_critical": open_crit,
                     **by_status, "value_open": round(sum(c.value_pln for c in shortlist if c.status == "open"), 2),
                     "value_done": round(sum(c.value_pln for c in shortlist if c.status == "done"), 2)},
            "team": sorted(team.values(), key=lambda t: -t["done"]),
            "verification": {**ver, "recovered_pln_per_day": round(ver["recovered_pln_per_day"], 2), "pending": pending_verify or 0},
            "flagged_rules": flagged,
        })
    return {"generated_at": dt.datetime.now(dt.UTC), "days": days, "accounts": out}
