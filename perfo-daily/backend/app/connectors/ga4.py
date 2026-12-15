"""Konektor GA4 Data API → ramki ga4_campaign, ga4_landing, ga4_device.

Konto serwisowe (GOOGLE_APPLICATION_CREDENTIALS) dodane do usługi GA4 jako Viewer — tak samo jak w aplikacji
rentowności. Kampanie Google Ads są dopasowywane po `sessionGoogleAdsCampaignId` (auto-tagowanie); gdy GA4
nie udostępnia tego wymiaru, konektor używa `sessionCampaignId`.
"""
from __future__ import annotations

import datetime as dt
import logging

import pandas as pd

from ..config import settings

log = logging.getLogger("perfo.connectors.ga4")

METRICS = ["sessions", "engagedSessions", "addToCarts", "checkouts", "ecommercePurchases", "purchaseRevenue"]


def client():
    from google.analytics.data_v1beta import BetaAnalyticsDataClient

    from . import google_auth
    creds = google_auth.credentials()
    if creds is not None:
        return BetaAnalyticsDataClient(credentials=creds)
    if settings.google_application_credentials:
        import os
        os.environ.setdefault("GOOGLE_APPLICATION_CREDENTIALS", settings.google_application_credentials)
    return BetaAnalyticsDataClient()


def check(property_id: str) -> str:
    cli = client()
    df = _report(cli, property_id, ["date"], ["sessions"], dt.date.today() - dt.timedelta(days=2), dt.date.today() - dt.timedelta(days=1))
    return f"GA4 OK: usługa {property_id}, sesje wczoraj/przedwczoraj: {int(df['sessions'].sum()) if not df.empty else 0}"


def _report(cli, property_id: str, dims: list[str], metrics: list[str], d_from: dt.date, d_to: dt.date,
            event_filter: str | None = None) -> pd.DataFrame:
    from google.analytics.data_v1beta.types import DateRange, Dimension, Filter, FilterExpression, Metric, RunReportRequest
    rows = []
    offset = 0
    while True:
        req = RunReportRequest(
            property=f"properties/{property_id}",
            dimensions=[Dimension(name=d) for d in dims],
            metrics=[Metric(name=m) for m in metrics],
            date_ranges=[DateRange(start_date=d_from.isoformat(), end_date=d_to.isoformat())],
            limit=100000, offset=offset,
        )
        if event_filter:
            req.dimension_filter = FilterExpression(filter=Filter(field_name="eventName",
                                                                  string_filter=Filter.StringFilter(value=event_filter)))
        resp = cli.run_report(req)
        for r in resp.rows:
            rec = {d: r.dimension_values[i].value for i, d in enumerate(dims)}
            rec.update({m: float(r.metric_values[i].value or 0) for i, m in enumerate(metrics)})
            rows.append(rec)
        offset += len(resp.rows)
        if offset >= resp.row_count or not resp.rows:
            break
    return pd.DataFrame(rows)


def _campaign_dim(cli, property_id: str) -> str:
    """Preferuj wymiar z id kampanii Google Ads; sprawdź dostępność jednym małym zapytaniem."""
    for dim in ("sessionGoogleAdsCampaignId", "sessionCampaignId"):
        try:
            _report(cli, property_id, [dim], ["sessions"], dt.date.today() - dt.timedelta(days=2), dt.date.today() - dt.timedelta(days=2))
            return dim
        except Exception as e:  # niekompatybilny wymiar / brak linku Ads
            log.info("GA4: wymiar %s niedostępny (%s)", dim, e)
    return "sessionCampaignId"


def _base(df: pd.DataFrame, cdim: str) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.rename(columns={"date": "date_raw", cdim: "campaign_id", "sessionCampaignName": "campaign_name",
                            "engagedSessions": "engaged_sessions", "addToCarts": "add_to_cart", "checkouts": "begin_checkout",
                            "ecommercePurchases": "purchases", "purchaseRevenue": "revenue", "landingPage": "landing_page",
                            "deviceCategory": "device"})
    df["date"] = df["date_raw"].map(lambda s: dt.datetime.strptime(s, "%Y%m%d").date())
    df = df.drop(columns=["date_raw"])
    df = df[df["campaign_id"].astype(str).str.match(r"^\d+$")]  # tylko kampanie z numerycznym id Google Ads
    for c in ("sessions", "engaged_sessions", "add_to_cart", "begin_checkout", "purchases"):
        if c in df.columns:
            df[c] = df[c].astype(int)
    return df


def fetch_campaigns(cli, property_id: str, d_from: dt.date, d_to: dt.date) -> pd.DataFrame:
    cdim = _campaign_dim(cli, property_id)
    df = _base(_report(cli, property_id, ["date", cdim, "sessionCampaignName"], METRICS, d_from, d_to), cdim)
    if df.empty:
        return df
    views = _base(_report(cli, property_id, ["date", cdim], ["eventCount"], d_from, d_to, event_filter="view_item"), cdim)
    if not views.empty:
        views = views.rename(columns={"eventCount": "item_views"})
        views["item_views"] = views["item_views"].astype(int)
        df = df.merge(views[["date", "campaign_id", "item_views"]], on=["date", "campaign_id"], how="left")
    df["item_views"] = df.get("item_views", 0)
    df["item_views"] = df["item_views"].fillna(0).astype(int)
    return df


def fetch_landing(cli, property_id: str, d_from: dt.date, d_to: dt.date) -> pd.DataFrame:
    cdim = _campaign_dim(cli, property_id)
    df = _base(_report(cli, property_id, ["date", cdim, "landingPage"], ["sessions", "engagedSessions", "addToCarts", "ecommercePurchases", "purchaseRevenue"], d_from, d_to), cdim)
    if df.empty:
        return df
    views = _base(_report(cli, property_id, ["date", cdim, "landingPage"], ["eventCount"], d_from, d_to, event_filter="view_item"), cdim)
    if not views.empty:
        views = views.rename(columns={"eventCount": "item_views"})
        df = df.merge(views[["date", "campaign_id", "landing_page", "item_views"]], on=["date", "campaign_id", "landing_page"], how="left")
    df["item_views"] = df.get("item_views", 0)
    df["item_views"] = df["item_views"].fillna(0).astype(int)
    return df


def fetch_devices(cli, property_id: str, d_from: dt.date, d_to: dt.date) -> pd.DataFrame:
    cdim = _campaign_dim(cli, property_id)
    df = _base(_report(cli, property_id, ["date", cdim, "deviceCategory"], ["sessions", "ecommercePurchases", "purchaseRevenue"], d_from, d_to), cdim)
    if not df.empty:
        df["device"] = df["device"].str.lower()
    return df
