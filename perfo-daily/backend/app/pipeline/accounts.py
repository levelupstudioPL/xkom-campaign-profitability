from __future__ import annotations

import yaml
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Account

_FIELDS = ("name", "customer_id", "ga4_property", "currency", "target_roas", "target_cpa",
           "monthly_budget", "brand_pattern", "excluded_brands", "promo_days",
           "category_margins", "default_margin")


def sync_accounts_from_yaml(db: Session) -> list[Account]:
    """Tworzy konta z accounts.yaml, jeśli nie istnieją (istniejących nie nadpisuje —
    lead edytuje je w aplikacji)."""
    if not settings.accounts_config.exists():
        return []
    cfg = yaml.safe_load(settings.accounts_config.read_text(encoding="utf-8")) or {}
    out = []
    for key, vals in (cfg.get("accounts") or {}).items():
        acc = db.get(Account, key)
        if acc is None:
            acc = Account(key=key)
            for f in _FIELDS:
                if f in vals:
                    setattr(acc, f, vals[f])
            db.add(acc)
        else:
            # istniejące konto: uzupełnij tylko puste identyfikatory (nie nadpisuj edycji lead'a)
            for f in ("customer_id", "ga4_property"):
                if not getattr(acc, f) and vals.get(f):
                    setattr(acc, f, vals[f])
        out.append(acc)
    db.commit()
    return out


def break_even_roas(acc: Account, category: str | None) -> float:
    margin = acc.default_margin
    if isinstance(category, str) and category:
        c = category.lower()
        best = None
        for k, v in (acc.category_margins or {}).items():
            if k.lower() in c and (best is None or len(k) > len(best)):
                best, margin = k, v
    return 1.0 / max(margin, 0.01)
