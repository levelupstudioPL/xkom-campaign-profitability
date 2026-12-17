"""P1-4: ceny konkurencji z monitoringu cen x-komu (API: /api/meta.json + /api/ceny.csv, HTTP Basic).

Dane powstają raz na dobę — pełny plik pobieramy tylko, gdy zmieni się `generated_at`. Po `wazne_do`
dane są nieaktualne i nie biorą udziału w regułach (karta cenowa na wczorajszych cenach myli).
"""
from __future__ import annotations

import datetime as dt
import io
import logging

import pandas as pd
import requests
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import CompetitorPrice

log = logging.getLogger("perfo.prices")


def configured() -> bool:
    return bool(settings.price_monitor_url and settings.price_monitor_user and settings.price_monitor_password)


def accounts() -> set[str]:
    return {a.strip() for a in (settings.price_monitor_accounts or "").split(",") if a.strip()}


def _get(path: str, session: requests.Session | None = None) -> requests.Response:
    s = session or requests.Session()
    r = s.get(settings.price_monitor_url.rstrip("/") + path, timeout=120,
              auth=(settings.price_monitor_user, settings.price_monitor_password))
    if r.status_code == 401:
        raise RuntimeError("Monitoring cen: złe login lub hasło (to samo co do dashboardu)")
    r.raise_for_status()
    return r


def _num(x):
    try:
        return None if x in (None, "") else float(x)
    except (TypeError, ValueError):
        return None


def sync(db: Session, account: str, force: bool = False, session: requests.Session | None = None) -> dict:
    meta = _get("/api/meta.json", session).json()
    gen = meta.get("generated_at")
    expired = False
    try:
        expired = dt.datetime.fromisoformat(meta["wazne_do"]) < dt.datetime.now(dt.UTC)
    except Exception:  # noqa: BLE001
        pass
    have = db.scalar(select(func.max(CompetitorPrice.generated_at)).where(CompetitorPrice.account == account))
    if have == gen and not force:
        return {"source": "competitor_prices", "rows": 0, "note": "bez zmian od ostatniego pobrania", "generated_at": gen,
                "stale": expired}
    raw = _get("/api/ceny.csv", session).content
    df = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False)
    df = df[(df.get("sku_xkom", "") != "") & (df.get("roznica_proc", "") != "")]
    if "warianty_xkom" in df.columns:   # >1 SKU pod jednym EAN — porównanie niejednoznaczne
        df = df[pd.to_numeric(df["warianty_xkom"], errors="coerce").fillna(1) <= 1]
    db.execute(delete(CompetitorPrice).where(CompetitorPrice.account == account))
    recs = [dict(account=account, sku=str(r["sku_xkom"]).strip().lower(), ean=r.get("ean") or None,
                 name=(r.get("nazwa") or "")[:255] or None, category=(r.get("kategoria") or "")[:120] or None,
                 own_price=_num(r.get("cena_xkom")), cheapest_shop=r.get("najtanszy_konkurent") or None,
                 cheapest_price=_num(r.get("cena_najtanszego")), cheapest_promo=str(r.get("promocja")).lower() == "true",
                 diff_pln=_num(r.get("roznica_zl")),
                 diff_pct=(_num(r.get("roznica_proc")) / 100.0) if _num(r.get("roznica_proc")) is not None else None,
                 url=(r.get("url_najtanszego") or "")[:512] or None, generated_at=gen)
            for r in df.to_dict(orient="records")]
    db.bulk_insert_mappings(CompetitorPrice, recs)
    db.commit()
    log.info("ceny konkurencji %s: %s produktów (dane z %s)", account, len(recs), gen)
    return {"source": "competitor_prices", "rows": len(recs), "generated_at": gen, "stale": expired}


def load(db: Session, account: str) -> pd.DataFrame:
    rows = db.execute(select(CompetitorPrice).where(CompetitorPrice.account == account)).scalars().all()
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame([{c.name: getattr(r, c.name) for c in CompetitorPrice.__table__.columns} for r in rows])
