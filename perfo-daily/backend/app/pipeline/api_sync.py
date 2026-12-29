"""Synchronizacja z API Google Ads i GA4 do tych samych tabel, co import CSV."""
from __future__ import annotations

import datetime as dt
import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Account, ImportBatch
from .csv_import import replace_rows

log = logging.getLogger("perfo.sync")

# Źródła z milionami wierszy (produkty × dni, landingi × kampanie × dni): reguły patrzą najwyżej ~42 dni wstecz,
# więc przy dłuższym pobieraniu bierzemy tylko ostatnie HEAVY_MAX_DAYS — reszta to koszt bez wartości.
HEAVY_SOURCES = ("ads_products", "ga4_landing")
HEAVY_MAX_DAYS = 45

ADS_SOURCES = ("ads_campaign", "ads_adgroup", "ads_search_terms", "ads_keywords", "ads_products",
               "ads_asset_groups", "ads_changes")
GA4_SOURCES = ("ga4_campaign", "ga4_landing", "ga4_device")


def _ads_hint(err: str) -> str:
    """Podpowiedź po polsku do typowych błędów Google Ads API."""
    e = err.upper()
    if "SERVICE_DISABLED" in e or "HAS NOT BEEN USED" in e or "IS DISABLED" in e:
        return " → Włącz Google Ads API w projekcie Google Cloud (APIs & Services → Library → Google Ads API)."
    if "PRODUCTION" in e or "TEST ACCOUNT" in e or "ACCESS_LEVEL" in e or "NOT_APPROVED" in e or "DEVELOPER_TOKEN" in e:
        return (" → Projekt ma tylko dostęp testowy. W Google Cloud: Google Ads API → Overview → Apply for Explorer access "
                "(wymaga włączonego, płatnego rozliczenia projektu).")
    if "CUSTOMER_NOT_FOUND" in e:
        return (" → Ten numer nie jest numerem klienta Google Ads (CID) albo nie masz do niego dostępu. Weź CID z prawego "
                "górnego rogu panelu Google Ads (format 123-456-7890) lub z listy powyżej i wpisz go w konfiguracji konta.")
    if "USER_PERMISSION_DENIED" in e or "LOGIN_CUSTOMER_ID" in e or "CUSTOMER_NOT_ENABLED" in e:
        return (" → Konto Google nie ma dostępu do tego konta Ads bezpośrednio. Wpisz MCC (login customer ID) konta menedżera, "
                "przez które masz dostęp, w Ustawieniach Google.")
    if "INVALID_GRANT" in e or "INSUFFICIENT" in e and "SCOPE" in e:
        return " → Rozłącz i połącz ponownie konto Google (brak uprawnienia do Google Ads)."
    return ""


def _from_for(src: str, d_from: dt.date, d_to: dt.date) -> dt.date:
    if src == "ads_changes":   # API: najwyżej 30 dni wstecz od dziś
        return max(d_from, dt.date.today() - dt.timedelta(days=29))
    if src in HEAVY_SOURCES:
        return max(d_from, d_to - dt.timedelta(days=HEAVY_MAX_DAYS - 1))
    return d_from


def _ads_err(e: Exception) -> str:
    from ..connectors.google_ads import _short_error
    msg = _short_error(e) if getattr(e, "failure", None) is not None else f"{type(e).__name__}: {str(e)[:400]}"
    return msg + _ads_hint(msg)


def check_connections(acc: Account) -> list[str]:
    out = []
    if settings.ads_configured and acc.customer_id:
        try:
            from ..connectors import google_ads
            out.append(google_ads.check(acc.customer_id))
        except Exception as e:
            out.append(f"Google Ads BŁĄD: {e}" + _ads_hint(str(e).split("\n")[0]))
    else:
        out.append("Google Ads: połącz konto Google (Ustawienia Google) i wpisz Customer ID w konfiguracji konta")
    if settings.ga4_configured and acc.ga4_property:
        try:
            from ..connectors import ga4
            out.append(ga4.check(acc.ga4_property))
        except Exception as e:
            out.append(f"GA4 BŁĄD: {e}")
    else:
        out.append("GA4: połącz konto Google (Ustawienia Google) i wpisz GA4 property ID w konfiguracji konta")
    return out


def _fill_gap(db: Session, account: str, source: str, d_from: dt.date, d_to: dt.date) -> dt.date:
    """Codzienne pobieranie bierze kilka dni; po awarii albo wyłączonym komputerze cofamy się do ostatniego dnia w bazie."""
    last = db.scalar(select(func.max(ImportBatch.date_max)).where(ImportBatch.account == account, ImportBatch.source == source))
    if last is None or last >= d_from:
        return d_from
    return max(last, d_to - dt.timedelta(days=44))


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
            results.append({"source": "ads_*", "error": "Google Ads nieskonfigurowany (konto Google / Customer ID)"})
        else:
            from ..connectors import google_ads
            cli = google_ads.client()
            fetchers = {"ads_campaign": google_ads.fetch_campaigns, "ads_adgroup": google_ads.fetch_adgroups,
                        "ads_search_terms": google_ads.fetch_search_terms, "ads_keywords": google_ads.fetch_keywords,
                        "ads_products": google_ads.fetch_products, "ads_asset_groups": google_ads.fetch_asset_groups,
                        "ads_changes": google_ads.fetch_changes}
            for src, fn in fetchers.items():
                if src not in wanted:
                    continue
                try:
                    df = fn(cli, acc.customer_id, _from_for(src, d_from if days else _fill_gap(db, acc.key, src, d_from, d_to), d_to), d_to)
                    log.info("sync %s %s: %s wierszy z API", acc.key, src, len(df))
                    r = replace_rows(db, df, src, acc.key, label, user_id=user_id)
                    results.append({"source": src, "rows": r.rows, "date_min": r.date_min, "date_max": r.date_max, "warnings": r.warnings})
                except Exception as e:
                    db.rollback()   # błąd jednego źródła nie może blokować zapisu pozostałych
                    log.exception("sync %s", src)
                    results.append({"source": src, "error": _ads_err(e)})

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
                    df = fn(cli, acc.ga4_property, _from_for(src, d_from if days else _fill_gap(db, acc.key, src, d_from, d_to), d_to), d_to)
                    r = replace_rows(db, df, src, acc.key, label, user_id=user_id)
                    results.append({"source": src, "rows": r.rows, "date_min": r.date_min, "date_max": r.date_max, "warnings": r.warnings})
                except Exception as e:
                    db.rollback()
                    log.exception("sync %s", src)
                    results.append({"source": src, "error": f"{type(e).__name__}: {str(e)[:400]}"})
    # P1-2: Merchant Center (dostępność, odrzucenia) — gdy konto ma ID MC
    if acc.merchant_id and settings.google_token_present and sources is None:
        from ..connectors import merchant
        try:
            if not merchant.has_scope():
                results.append({"source": "merchant", "error": "brak uprawnienia do Merchant Center — rozłącz i połącz ponownie konto Google"})
            else:
                results.append(merchant.sync(db, acc))
        except Exception as e:  # noqa: BLE001
            db.rollback()
            log.exception("merchant %s", acc.key)
            results.append({"source": "merchant", "error": f"{type(e).__name__}: {str(e)[:300]}"})
    # P1-4: ceny konkurencji (raz na dobę, tylko gdy monitoring wystawił nowe dane)
    from ..connectors import price_monitor
    if price_monitor.configured() and acc.key in price_monitor.accounts() and sources is None:
        try:
            results.append(price_monitor.sync(db, acc.key))
        except Exception as e:  # noqa: BLE001
            db.rollback()
            log.exception("ceny konkurencji %s", acc.key)
            results.append({"source": "competitor_prices", "error": f"{type(e).__name__}: {str(e)[:300]}"})
    return results
