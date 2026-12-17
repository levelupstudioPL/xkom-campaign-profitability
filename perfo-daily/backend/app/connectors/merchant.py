"""P1-2: Google Merchant Center przez Merchant API (raport product_view): dostępność, status i problemy produktów.

Wymaga: ID konta Merchant Center w konfiguracji konta, włączonego „Merchant API” w projekcie Google Cloud i zakresu
`content` w zgodzie Google (po aktualizacji do 0.7 trzeba raz ponownie połączyć konto Google).
"""
from __future__ import annotations

import logging

import requests
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import Account, MerchantProduct
from . import google_auth

log = logging.getLogger("perfo.merchant")

QUERY = ("SELECT offer_id, title, availability, aggregated_reporting_context_status, item_issues "
         "FROM product_view")
BASES = ("https://merchantapi.googleapis.com/reports/v1", "https://merchantapi.googleapis.com/reports/v1beta")
PAGE = 1000
MAX_PAGES = 200


def has_scope() -> bool:
    return google_auth.MERCHANT_SCOPE in (google_auth.status().get("scopes") or [])


def _token() -> str:
    creds = google_auth.credentials()
    if creds is None:
        raise RuntimeError("Połącz konto Google (Ustawienia Google)")
    from google.auth.transport.requests import Request
    if not creds.valid:
        creds.refresh(Request())
    return creds.token


def _issues(v) -> str | None:
    if not v:
        return None
    out = []
    for it in v:
        if isinstance(it, dict):
            out.append(it.get("description") or it.get("type") or it.get("code") or "")
    return "; ".join(x for x in out if x)[:1024] or None


def _norm_avail(v: str | None) -> str | None:
    if not v:
        return None
    v = v.lower().replace("-", "_").replace(" ", "_")
    return {"in_stock": "in_stock", "out_of_stock": "out_of_stock", "preorder": "preorder", "backorder": "backorder"}.get(v, v)


def fetch(merchant_id: str, session: requests.Session | None = None) -> list[dict]:
    s = session or requests.Session()
    headers = {"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"}
    last_err = None
    for base in BASES:
        url = f"{base}/accounts/{merchant_id}/reports:search"
        rows: list[dict] = []
        token = None
        for _ in range(MAX_PAGES):
            body = {"query": QUERY, "pageSize": PAGE}
            if token:
                body["pageToken"] = token
            r = s.post(url, headers=headers, json=body, timeout=120)
            if r.status_code == 404 and base != BASES[-1]:
                last_err = r.text
                break
            if r.status_code == 403:
                raise RuntimeError("Merchant Center: brak dostępu — połącz ponownie konto Google (nowe uprawnienie) "
                                   "i sprawdź, czy konto ma dostęp do tego Merchant Center oraz czy Merchant API jest włączone w projekcie")
            if not r.ok:
                raise RuntimeError(f"Merchant API {r.status_code}: {r.text[:300]}")
            j = r.json()
            for res in j.get("results", []):
                pv = res.get("productView") or {}
                rows.append({"offer_id": str(pv.get("offerId", "")).strip().lower(), "title": pv.get("title"),
                             "availability": _norm_avail(pv.get("availability")),
                             "status": pv.get("aggregatedReportingContextStatus"), "issues": _issues(pv.get("itemIssues"))})
            token = j.get("nextPageToken")
            if not token:
                return rows
        else:
            return rows
    raise RuntimeError(f"Merchant API niedostępne: {str(last_err)[:200]}")


def sync(db: Session, acc: Account, session: requests.Session | None = None) -> dict:
    if not acc.merchant_id:
        return {"source": "merchant", "error": "brak ID Merchant Center w konfiguracji konta"}
    rows = [r for r in fetch(acc.merchant_id, session) if r["offer_id"]]
    db.execute(delete(MerchantProduct).where(MerchantProduct.account == acc.key))
    db.bulk_insert_mappings(MerchantProduct, [{**r, "account": acc.key,
                                               "title": (r["title"] or "")[:255] or None} for r in rows])
    db.commit()
    bad = sum(1 for r in rows if r["status"] == "NOT_ELIGIBLE_OR_DISAPPROVED")
    oos = sum(1 for r in rows if r["availability"] == "out_of_stock")
    log.info("Merchant %s: %s produktów, odrzucone %s, niedostępne %s", acc.key, len(rows), bad, oos)
    return {"source": "merchant", "rows": len(rows), "disapproved": bad, "out_of_stock": oos}


def summary(db: Session, account: str) -> dict:
    n = db.scalar(select(func.count()).select_from(MerchantProduct).where(MerchantProduct.account == account)) or 0
    bad = db.scalar(select(func.count()).select_from(MerchantProduct).where(
        MerchantProduct.account == account, MerchantProduct.status == "NOT_ELIGIBLE_OR_DISAPPROVED")) or 0
    oos = db.scalar(select(func.count()).select_from(MerchantProduct).where(
        MerchantProduct.account == account, MerchantProduct.availability == "out_of_stock")) or 0
    last = db.scalar(select(func.max(MerchantProduct.fetched_at)).where(MerchantProduct.account == account))
    return {"products": n, "disapproved": bad, "out_of_stock": oos, "fetched_at": last, "scope_granted": has_scope()}


def load(db: Session, account: str):
    import pandas as pd
    rows = db.execute(select(MerchantProduct.offer_id, MerchantProduct.availability, MerchantProduct.status,
                             MerchantProduct.issues).where(MerchantProduct.account == account)).all()
    return pd.DataFrame(rows, columns=["offer_id", "mc_availability", "mc_status", "mc_issues"]) if rows else pd.DataFrame()
