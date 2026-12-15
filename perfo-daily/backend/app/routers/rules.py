from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, require_account_access, require_role
from ..models import Account, Card, RuleOverride, User
from ..rules.engine import effective_rules, load_catalog
from ..security import audit

router = APIRouter(prefix="/api/rules", tags=["rules"])


@router.get("")
def list_rules(account: str = "*", user: User = Depends(current_user), db: Session = Depends(get_db)):
    if account != "*":
        require_account_access(account, user)
    catalog = load_catalog()
    rules = effective_rules(db, account, catalog) if account != "*" else catalog
    since = dt.date.today() - dt.timedelta(days=30)
    stmt = select(Card.rule_id, Card.status, func.count(), func.avg(Card.value_pln)).where(Card.run_date >= since)
    if account != "*":
        stmt = stmt.where(Card.account == account)
    stats: dict[str, dict] = {}
    for rule_id, st, n, avg_v in db.execute(stmt.group_by(Card.rule_id, Card.status)).all():
        s = stats.setdefault(rule_id, {"cards": 0, "done": 0, "dismissed": 0, "avg_value": 0.0})
        s["cards"] += n
        if st == "done":
            s["done"] += n
        if st == "dismissed":
            s["dismissed"] += n
        s["avg_value"] = float(avg_v or 0)
    out = []
    for r in rules:
        s = stats.get(r.id, {"cards": 0, "done": 0, "dismissed": 0, "avg_value": 0.0})
        out.append({"id": r.id, "name": r.name, "category": r.category, "level": r.level, "severity": r.severity,
                    "enabled": r.enabled, "params": r.params, "condition": r.condition, "note": r.note,
                    "window_days": r.window_days, "cooldown_days": r.cooldown_days,
                    "verify_after_days": r.verify_after_days,
                    "stats": {**s, "dismiss_rate": round(s["dismissed"] / s["cards"], 2) if s["cards"] else 0.0,
                              "flagged": bool(s["cards"] >= 5 and s["dismissed"] / s["cards"] > 0.4)}})
    return out


class OverrideIn(BaseModel):
    enabled: bool | None = None
    params: dict[str, float] | None = None


@router.patch("/{rule_id}")
def set_override(rule_id: str, body: OverrideIn, request: Request, account: str = "*",
                 user: User = Depends(require_role("lead", "admin")), db: Session = Depends(get_db)):
    catalog = {r.id: r for r in load_catalog()}
    if rule_id not in catalog:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiej reguły")
    if account != "*":
        require_account_access(account, user)
    o = db.execute(select(RuleOverride).where(RuleOverride.rule_id == rule_id, RuleOverride.account == account)).scalar_one_or_none()
    if o is None:
        o = RuleOverride(rule_id=rule_id, account=account, enabled=catalog[rule_id].enabled, params={})
        db.add(o)
    if body.enabled is not None:
        o.enabled = body.enabled
    if body.params is not None:
        unknown = set(body.params) - set(catalog[rule_id].params)
        if unknown:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Nieznane parametry: {sorted(unknown)}")
        o.params = {**(o.params or {}), **body.params}
    o.updated_by, o.updated_at = user.id, dt.datetime.now(dt.UTC)
    audit(db, request, user.id, "rule_override", "rule", rule_id, {"account": account, **body.model_dump(exclude_none=True)})
    db.commit()
    return {"rule_id": rule_id, "account": account, "enabled": o.enabled, "params": o.params}


class AccountIn(BaseModel):
    name: str | None = None
    customer_id: str | None = None
    target_roas: float | None = None
    target_cpa: float | None = None
    monthly_budget: float | None = None
    brand_pattern: str | None = None
    excluded_brands: list[str] | None = None
    promo_days: list[str] | None = None
    category_margins: dict[str, float] | None = None
    default_margin: float | None = None


@router.get("/account/{key}")
def get_account(key: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_account_access(key, user)
    a = db.get(Account, key)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego konta")
    return {c.name: getattr(a, c.name) for c in Account.__table__.columns}


@router.patch("/account/{key}")
def update_account(key: str, body: AccountIn, request: Request, user: User = Depends(require_role("lead", "admin")),
                   db: Session = Depends(get_db)):
    require_account_access(key, user)
    a = db.get(Account, key)
    if a is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nie ma takiego konta")
    for d in (body.promo_days or []):
        try:
            dt.date.fromisoformat(d)
        except ValueError as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Zła data promocji: {d}") from e
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(a, k, v)
    audit(db, request, user.id, "account_updated", "account", key, body.model_dump(exclude_none=True))
    db.commit()
    return {c.name: getattr(a, c.name) for c in Account.__table__.columns}
