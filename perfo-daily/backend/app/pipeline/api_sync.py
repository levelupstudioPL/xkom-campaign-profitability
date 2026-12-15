"""Synchronizacja z API Google Ads i GA4 do tych samych tabel, co import CSV."""
from __future__ import annotations

import datetime as dt
import logging

from sqlalchemy.orm import Session

from ..config import settings
from ..models import Account
from .csv_import import replace_rows

log = logging.getLogger("perfo.sync")

ADS_SOURCES = ("ads_campaign", "ads_adgroup", "ads_search_terms", "ads_keywords", "ads_products")
GA4_SOURCES = ("ga4_campaign", "ga4_landing", "ga4_device")


def check_connections(acc: Account) -> list[str]:
    out = []
    if settings.ads_configured and acc.customer_id:
        try:
            from ..connectors import google_ads
            out.append(google_ads.check(acc.customer_id))
        except Exception as e:
            out.append(f"Google Ads BŁĄD: {e}")
    else:
        out.append("Google Ads: brak developer tokenu (Ustawienia Google) lub połączonego konta Google, albo brak Customer ID konta")
    if settings.ga4_configured and acc.ga4_property:
        try:
            from ..connectors import ga4
            out.append(ga4.check(acc.ga4_property))
        except Exception as e:
            out.append(f"GA4 BŁĄD: {e}")
    else:
        out.append("GA4: połącz konto Google (Ustawienia Google) i wpisz GA4 property ID w konfiguracji konta")
    return out


def sync_account(db: Session, acc: Account, days: int | None = None, sources: tuple[str, ...] | None = None,
                 user_id: str | None = None, end: dt.date | None = None) -> list[dict]:
    """Pobiera ostatnie `days` dni (domyślnie SYNC_LOOKBACK_DAYS) do D-1 i zastępuje je w bazie."""
    d_to = end or (dt.date.today() - dt.timedelta(days=1))
    d_from = d_to - dt.timedelta(days=(days or settings.sync_lookback_days) - 1)
    wanted = set(sources or (ADS_SOURCES + GA4_SOURCES))
    results: list[dict] = []
    label = f"api:{d_from}..{d_to}"

    if wanted & set(ADS_SOURCES):
        if not (settings.ads_configured and acc.customer_id):
            results.append({"source": "ads_*", "error": "Google Ads nieskonfigurowany (developer token / konto Google / Customer ID)"})
        else:
            from ..connectors import google_ads
            cli = google_ads.client()
            fetchers = {"ads_campaign": google_ads.fetch_campaigns, "ads_adgroup": google_ads.fetch_adgroups,
                        "ads_search_terms": google_ads.fetch_search_terms, "ads_keywords": google_ads.fetch_keywords,
                        "ads_products": google_ads.fetch_products}
            for src, fn in fetchers.items():
                if src not in wanted:
                    continue
                try:
                    df = fn(cli, acc.customer_id, d_from, d_to)
                    r = replace_rows(db, df, src, acc.key, label, user_id=user_id)
                    results.append({"source": src, "rows": r.rows, "date_min": r.date_min, "date_max": r.date_max, "warnings": r.warnings})
                except Exception as e:
                    log.exception("sync %s", src)
                    results.append({"source": src, "error": str(e)})

    if wanted & set(GA4_SOURCES):
        if not (settings.ga4_configured and acc.ga4_property):
            results.append({"source": "ga4_*", "error": "GA4 nieskonfigurowany (konto Google / property ID)"})
        else:
            from ..connectors import ga4
            cli = ga4.client()
            fetchers = {"ga4_campaign": ga4.fetch_campaigns, "ga4_landing": ga4.fetch_landing, "ga4_device": ga4.fetch_devices}
            for src, fn in fetchers.items():
                if src not in wanted:
                    continue
                try:
                    df = fn(cli, acc.ga4_property, d_from, d_to)
                    r = replace_rows(db, df, src, acc.key, label, user_id=user_id)
                    results.append({"source": src, "rows": r.rows, "date_min": r.date_min, "date_max": r.date_max, "warnings": r.warnings})
                except Exception as e:
                    log.exception("sync %s", src)
                    results.append({"source": src, "error": str(e)})
    return results
