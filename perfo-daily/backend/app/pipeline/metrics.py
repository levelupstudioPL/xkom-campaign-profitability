"""Łączenie Google Ads z GA4 i słownik metryk M-01..M-14 jako DataFrame'y per poziom.

Każda funkcja zwraca DataFrame z kolumnami gotowymi do ewaluacji warunków reguł.
Okna: `w` = okno reguły (np. 3 / 7 / 14 dni do run_date włącznie), baseline = 14 / 28 dni
poprzedzających okno, z wykluczeniem dni promocyjnych konta.
"""
from __future__ import annotations

import datetime as dt
import warnings
from dataclasses import dataclass

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Account,
    AdsAdGroupDaily,
    AdsAssetGroupDaily,
    AdsCampaignDaily,
    AdsChangeEvent,
    AdsKeywordDaily,
    AdsProductDaily,
    AdsSearchTermDaily,
    Ga4CampaignDaily,
    Ga4DeviceDaily,
    Ga4LandingDaily,
)
from .accounts import break_even_roas

warnings.filterwarnings("ignore", category=pd.errors.PerformanceWarning)


@dataclass
class Frames:
    """Surowe ramki dzienne dla konta w zakresie [start, run_date]."""
    run_date: dt.date
    account: Account
    ads_campaign: pd.DataFrame
    ads_adgroup: pd.DataFrame
    ads_search_terms: pd.DataFrame
    ads_keywords: pd.DataFrame
    ads_products: pd.DataFrame
    ga4_campaign: pd.DataFrame
    ga4_landing: pd.DataFrame
    ga4_device: pd.DataFrame
    promo_days: set[dt.date]
    ads_asset_groups: pd.DataFrame = None  # type: ignore[assignment]
    ads_changes: pd.DataFrame = None       # type: ignore[assignment]
    competitor_prices: pd.DataFrame = None  # type: ignore[assignment]
    merchant: pd.DataFrame = None           # type: ignore[assignment]

    def __post_init__(self):
        if self.ads_asset_groups is None:
            self.ads_asset_groups = pd.DataFrame()
        if self.ads_changes is None:
            self.ads_changes = pd.DataFrame()
        if self.competitor_prices is None:
            self.competitor_prices = pd.DataFrame()
        if self.merchant is None:
            self.merchant = pd.DataFrame()

    @property
    def has_ads(self) -> bool:
        return not self.ads_campaign.empty

    @property
    def has_ga4(self) -> bool:
        return not self.ga4_campaign.empty


def _df(db: Session, model, account: str, start: dt.date, end: dt.date) -> pd.DataFrame:
    # same kolumny zamiast obiektów ORM: przy milionach wierszy produktów kilka razy mniej pamięci
    cols = list(model.__table__.columns)
    rows = db.execute(select(*cols).where(model.account == account, model.date >= start, model.date <= end)).all()
    if not rows:
        return pd.DataFrame(columns=[c.name for c in cols])
    df = pd.DataFrame.from_records(rows, columns=[c.name for c in cols])
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df


def load_frames(db: Session, account: Account, run_date: dt.date, lookback_days: int = 60) -> Frames:
    start = run_date - dt.timedelta(days=lookback_days)
    promo = {dt.date.fromisoformat(d) for d in (account.promo_days or []) if d}

    def since(days: int) -> dt.date:
        """Największe tabele ładujemy tylko tyle dni wstecz, ile używają ich ramki (z zapasem)."""
        return max(start, run_date - dt.timedelta(days=days))
    return Frames(
        run_date=run_date, account=account,
        ads_campaign=_df(db, AdsCampaignDaily, account.key, start, run_date),
        ads_adgroup=_df(db, AdsAdGroupDaily, account.key, start, run_date),
        ads_search_terms=_df(db, AdsSearchTermDaily, account.key, since(28), run_date),
        ads_keywords=_df(db, AdsKeywordDaily, account.key, start, run_date),
        ads_products=_df(db, AdsProductDaily, account.key, since(14), run_date),
        ga4_campaign=_df(db, Ga4CampaignDaily, account.key, start, run_date),
        ga4_landing=_df(db, Ga4LandingDaily, account.key, since(28), run_date),
        ga4_device=_df(db, Ga4DeviceDaily, account.key, start, run_date),
        promo_days=promo,
        ads_asset_groups=_df(db, AdsAssetGroupDaily, account.key, start, run_date),
        ads_changes=_df(db, AdsChangeEvent, account.key, run_date - dt.timedelta(days=30), run_date),
        competitor_prices=_competitor_prices(db, account.key),
        merchant=_merchant(db, account.key),
    )


def _merchant(db: Session, account: str) -> pd.DataFrame:
    from ..connectors import merchant
    try:
        return merchant.load(db, account)
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def _competitor_prices(db: Session, account: str) -> pd.DataFrame:
    from ..connectors import price_monitor
    try:
        return price_monitor.load(db, account)
    except Exception:  # noqa: BLE001 — brak tabeli/danych nie może zatrzymać przeliczenia
        return pd.DataFrame()


# ---------------------------------------------------------------- pomocnicze

def _window(df: pd.DataFrame, run_date: dt.date, days: int, offset: int = 0) -> pd.DataFrame:
    """Wiersze z `days` dni kończących się `offset` dni przed run_date (offset=0: do run_date włącznie)."""
    end = run_date - dt.timedelta(days=offset)
    start = end - dt.timedelta(days=days - 1)
    return df[(df["date"] >= start) & (df["date"] <= end)]


def _sum(df: pd.DataFrame, keys: list[str], cols: list[str], suffix: str) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=keys + [f"{c}_{suffix}" for c in cols])
    g = df.groupby(keys, as_index=False)[cols].sum()
    return g.rename(columns={c: f"{c}_{suffix}" for c in cols})


def _safe_div(a, b):
    a = pd.to_numeric(a, errors="coerce").astype("float64")
    b = pd.to_numeric(b, errors="coerce").astype("float64")
    return a / b.where(b != 0)


def _is_brand(name: str, pattern: str) -> bool:
    return bool(pattern) and pattern.lower() in (name or "").lower()


def _category_of(name: str, acc: Account) -> str | None:
    """Najdłuższa pasująca nazwa kategorii z konfiguracji (\"akcesoria agd\" > \"agd\")."""
    n = (name or "").lower()
    best = None
    for cat in (acc.category_margins or {}):
        if cat.lower() in n and (best is None or len(cat) > len(best)):
            best = cat
    return best


# ---------------------------------------------------------------- poziom L2: kampania

def campaign_frame(f: Frames, window: int = 7) -> pd.DataFrame:
    """Metryki kampanii: okno `window` dni (sufiks _w), 3 dni (_3), 1 dzień (_1), 28 dni (_28),
    baseline 14 dni poprzedzających okno (_b14) z wykluczeniem dni promocji."""
    ads, ga = f.ads_campaign, f.ga4_campaign
    if ads.empty:
        return pd.DataFrame()
    acc = f.account
    ads_cols = ["cost", "impressions", "clicks", "conversions", "conv_value"]
    ga_cols = ["sessions", "engaged_sessions", "add_to_cart", "begin_checkout", "purchases", "revenue", "item_views"]
    key = ["campaign_id"]

    latest = (ads.sort_values("date").groupby("campaign_id", as_index=False).last()
              [["campaign_id", "campaign_name", "campaign_type", "status", "bidding_strategy",
                "target_roas", "target_cpa", "budget", "search_is", "lost_is_budget", "lost_is_rank"]])
    base = latest.copy()
    base["is_brand"] = base["campaign_name"].map(lambda n: _is_brand(n, acc.brand_pattern))
    base["category"] = base["campaign_name"].map(lambda n: _category_of(n, acc))
    base["break_even_roas"] = base["category"].map(lambda c: break_even_roas(acc, c))
    base["target_roas_account"] = acc.target_roas
    base["target_cpa_account"] = acc.target_cpa

    def merge_window(df_base, days, offset, suffix, exclude_promo=False):
        a = _window(ads, f.run_date, days, offset)
        g = _window(ga, f.run_date, days, offset) if not ga.empty else ga
        if exclude_promo and f.promo_days:
            a = a[~a["date"].isin(f.promo_days)]
            if not g.empty:
                g = g[~g["date"].isin(f.promo_days)]
        n_days = max(1, len(set(a["date"]))) if not a.empty else days
        out = df_base.merge(_sum(a, key, ads_cols, suffix), on=key, how="left")
        out = out.merge(_sum(g, key, ga_cols, suffix), on=key, how="left") if not g.empty else out
        for c in ads_cols + ga_cols:
            col = f"{c}_{suffix}"
            if col not in out.columns:
                out[col] = 0.0
            out[col] = out[col].fillna(0.0)
        out[f"days_{suffix}"] = n_days
        return out

    out = merge_window(base, window, 0, "w")
    out = merge_window(out, 3, 0, "3")
    out = merge_window(out, 1, 0, "1")
    out = merge_window(out, 28, 0, "28")
    out = merge_window(out, 14, window, "b14", exclude_promo=True)

    for s in ("w", "3", "1", "28", "b14"):
        out[f"roas_ga_{s}"] = _safe_div(out[f"revenue_{s}"], out[f"cost_{s}"])
        out[f"cpa_ga_{s}"] = _safe_div(out[f"cost_{s}"], out[f"purchases_{s}"])
        out[f"ctr_{s}"] = _safe_div(out[f"clicks_{s}"], out[f"impressions_{s}"])
        out[f"cr_{s}"] = _safe_div(out[f"purchases_{s}"], out[f"sessions_{s}"])
        out[f"cost_per_day_{s}"] = out[f"cost_{s}"] / out[f"days_{s}"]
        out[f"purchases_per_day_{s}"] = out[f"purchases_{s}"] / out[f"days_{s}"]
        out[f"revenue_per_day_{s}"] = out[f"revenue_{s}"] / out[f"days_{s}"]
    # M-08 rozbieżność konwersji Ads vs GA4 w oknie
    out["conv_gap_w"] = _safe_div(out["conversions_w"] - out["purchases_w"], out["purchases_w"])
    out["conv_gap_3"] = _safe_div(out["conversions_3"] - out["purchases_3"], out["purchases_3"])
    # dni z rzędu bez transakcji GA (licząc wstecz od run_date)
    out["days_without_purchase"] = out["campaign_id"].map(lambda cid: _days_without(ga, cid, f.run_date))
    # zmiana kosztu d/d i vs baseline
    out["cost_change_vs_b14"] = _safe_div(out["cost_per_day_3"] - out["cost_per_day_b14"], out["cost_per_day_b14"])
    out["revenue_change_vs_b14"] = _safe_div(out["revenue_per_day_3"] - out["revenue_per_day_b14"], out["revenue_per_day_b14"])
    out["sessions_change_dod"] = out["campaign_id"].map(lambda cid: _sessions_dod(ga, cid, f.run_date))
    out["has_ga4_match"] = (out["sessions_28"] > 0) | (out["purchases_28"] > 0) | (out["item_views_28"] > 0)
    out["margin"] = 1.0 / out["break_even_roas"]
    out = _change_impact(f, out)
    out["account"] = acc.key
    return out


# zmiany robione przez ludzi/narzędzia (bez automatów Google, które zmieniają np. stawki co chwilę)
_HUMAN_CLIENTS = {"GOOGLE_ADS_WEB_CLIENT", "GOOGLE_ADS_EDITOR", "GOOGLE_ADS_SCRIPTS", "GOOGLE_ADS_API",
                  "GOOGLE_ADS_BULK_UPLOAD", "GOOGLE_ADS_MOBILE_APP", "GOOGLE_ADS_RECOMMENDATIONS",
                  "SEARCH_ADS_360_SYNC", "SEARCH_ADS_360_POST", "OTHER", "UNKNOWN"}


def _change_impact(f: Frames, out: pd.DataFrame) -> pd.DataFrame:
    """P1-3: ostatnia zmiana w kampanii (14 dni) i przychód/koszt dziennie 7 dni przed vs po zmianie."""
    cols = {"last_change_date": None, "last_change_at": None, "last_change_fields": None, "last_change_user": None,
            "last_change_type": None, "days_since_change": None, "changes_7d": 0,
            "revenue_per_day_before_change": None, "revenue_per_day_after_change": None,
            "cost_per_day_before_change": None, "cost_per_day_after_change": None, "revenue_change_after_change": None,
            "days_after_change": 0}
    for c, v in cols.items():
        out[c] = v
    ch = f.ads_changes
    if ch is None or ch.empty or "campaign_id" not in ch.columns:
        return out
    ch = ch[ch["campaign_id"].notna()]
    if "client_type" in ch.columns:
        ch = ch[ch["client_type"].fillna("OTHER").isin(_HUMAN_CLIENTS)]
    if ch.empty:
        return out
    since14 = f.run_date - dt.timedelta(days=14)
    ads, ga = f.ads_campaign, f.ga4_campaign
    rows = {}
    for cid, g in ch.groupby("campaign_id"):
        recent = g[g["date"] >= since14].sort_values("changed_at")
        if recent.empty:
            continue
        last = recent.iloc[-1]
        d0 = last["date"]
        before = (d0 - dt.timedelta(days=7), d0 - dt.timedelta(days=1))
        after = (d0 + dt.timedelta(days=1), f.run_date)
        n_after = max(0, (after[1] - after[0]).days + 1)

        def per_day(df, col, a, b, days, cid=str(cid)):
            if df.empty or days <= 0:
                return None
            sub = df[(df["campaign_id"].astype(str) == cid) & (df["date"] >= a) & (df["date"] <= b)]
            return float(sub[col].sum()) / days if not sub.empty else 0.0
        rev_src, rev_col = (ga, "revenue") if not ga.empty else (ads, "conv_value")
        rb = per_day(rev_src, rev_col, *before, 7)
        ra = per_day(rev_src, rev_col, *after, n_after)
        fields = ", ".join(sorted({x.strip() for v in recent["changed_fields"].dropna() for x in str(v).split(",") if x.strip()}))[:200]
        rows[str(cid)] = {
            "last_change_date": d0, "last_change_at": last["changed_at"],
            "last_change_fields": fields or last.get("resource_type"),
            "last_change_user": last.get("user_email") or last.get("client_type"),
            "last_change_type": last.get("resource_type"),
            "days_since_change": (f.run_date - d0).days,
            "changes_7d": int((g["date"] >= f.run_date - dt.timedelta(days=6)).sum()),
            "revenue_per_day_before_change": rb, "revenue_per_day_after_change": ra,
            "cost_per_day_before_change": per_day(ads, "cost", *before, 7),
            "cost_per_day_after_change": per_day(ads, "cost", *after, n_after),
            "revenue_change_after_change": (ra / rb - 1.0) if rb and ra is not None else None,
            "days_after_change": n_after,
        }
    if not rows:
        return out
    for c in cols:
        out[c] = out["campaign_id"].astype(str).map(lambda k, c=c: rows.get(k, {}).get(c, cols[c]))
    for c in ("days_since_change", "revenue_per_day_before_change", "revenue_per_day_after_change",
              "cost_per_day_before_change", "cost_per_day_after_change", "revenue_change_after_change"):
        out[c] = pd.to_numeric(out[c], errors="coerce")
    out["changes_7d"] = pd.to_numeric(out["changes_7d"], errors="coerce").fillna(0).astype(int)
    out["days_after_change"] = pd.to_numeric(out["days_after_change"], errors="coerce").fillna(0).astype(int)
    return out


def _days_without(ga: pd.DataFrame, cid: str, run_date: dt.date) -> int:
    if ga.empty:
        return 0
    sub = ga[ga["campaign_id"] == cid].set_index("date")["purchases"].to_dict()
    n = 0
    d = run_date
    while d in sub and sub[d] == 0:
        n += 1
        d -= dt.timedelta(days=1)
    return n


def _sessions_dod(ga: pd.DataFrame, cid: str, run_date: dt.date) -> float | None:
    if ga.empty:
        return None
    sub = ga[ga["campaign_id"] == cid].set_index("date")["sessions"].to_dict()
    today, yday = sub.get(run_date), sub.get(run_date - dt.timedelta(days=1))
    if not yday:
        return None
    return (today or 0) / yday - 1.0


# ---------------------------------------------------------------- poziom konta

def account_frame(f: Frames) -> pd.DataFrame:
    cf = campaign_frame(f)
    if cf.empty:
        return pd.DataFrame()
    acc = f.account
    rd = f.run_date
    mtd_start = rd.replace(day=1)
    mtd = f.ads_campaign[(f.ads_campaign["date"] >= mtd_start) & (f.ads_campaign["date"] <= rd)]
    days_in_month = (rd.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    row = {
        "account": acc.key,
        "cost_mtd": float(mtd["cost"].sum()),
        "days_elapsed": rd.day,
        "days_in_month": days_in_month.day,
        "monthly_budget": acc.monthly_budget or 0.0,
        "cost_w": float(cf["cost_w"].sum()),
        "cost_1": float(cf["cost_1"].sum()),
        "revenue_w": float(cf["revenue_w"].sum()),
        "purchases_w": float(cf["purchases_w"].sum()),
        "conversions_w": float(cf["conversions_w"].sum()),
        "sessions_1": float(cf["sessions_1"].sum()),
        "purchases_3": float(cf["purchases_3"].sum()),
        "conversions_3": float(cf["conversions_3"].sum()),
        "target_roas_account": acc.target_roas,
        "target_cpa_account": acc.target_cpa,
    }
    row["cost_forecast_month"] = row["cost_mtd"] / max(row["days_elapsed"], 1) * row["days_in_month"]
    row["budget_overrun_pct"] = (row["cost_forecast_month"] / row["monthly_budget"] - 1.0) if row["monthly_budget"] else None
    row["conv_gap_3"] = (row["conversions_3"] - row["purchases_3"]) / row["purchases_3"] if row["purchases_3"] else None
    row["roas_ga_w"] = row["revenue_w"] / row["cost_w"] if row["cost_w"] else None
    # spadek sesji d/d na poziomie konta
    ga = f.ga4_campaign
    if not ga.empty:
        by_day = ga.groupby("date")["sessions"].sum().to_dict()
        t, y = by_day.get(rd, 0), by_day.get(rd - dt.timedelta(days=1), 0)
        row["sessions_change_dod"] = (t / y - 1.0) if y else None
        ads_by_day = f.ads_campaign.groupby("date")["cost"].sum().to_dict()
        ct, cy = ads_by_day.get(rd, 0), ads_by_day.get(rd - dt.timedelta(days=1), 0)
        row["cost_change_dod"] = (ct / cy - 1.0) if cy else None
    else:
        row["sessions_change_dod"] = None
        row["cost_change_dod"] = None
    return pd.DataFrame([row])


# ---------------------------------------------------------------- poziom L3: grupa reklam

def adgroup_frame(f: Frames, window: int = 7) -> pd.DataFrame:
    ag = f.ads_adgroup
    if ag.empty:
        return pd.DataFrame()
    cols = ["cost", "impressions", "clicks", "conversions", "conv_value"]
    latest = (ag.sort_values("date").groupby("ad_group_id", as_index=False).last()
              [["ad_group_id", "ad_group_name", "campaign_id", "campaign_name", "status", "final_url",
                "ad_strength", "headlines_count", "descriptions_count", "ad_policy_status"]])
    w = _window(ag, f.run_date, window)
    out = latest.merge(_sum(w, ["ad_group_id"], cols, "w"), on="ad_group_id", how="left")
    b = _window(ag, f.run_date, 14, window)
    out = out.merge(_sum(b, ["ad_group_id"], cols, "b14"), on="ad_group_id", how="left")
    for c in cols:
        out[f"{c}_w"] = out[f"{c}_w"].fillna(0.0)
        out[f"{c}_b14"] = out[f"{c}_b14"].fillna(0.0)
    out["days_w"] = max(1, len(set(w["date"]))) if not w.empty else window
    out["cost_per_day_w"] = out["cost_w"] / out["days_w"]
    out["impressions_per_day_w"] = out["impressions_w"] / out["days_w"]
    out["ctr_w"] = _safe_div(out["clicks_w"], out["impressions_w"])
    # mediana CTR w kampanii
    med = out.groupby("campaign_id")["ctr_w"].transform("median")
    out["ctr_campaign_median"] = med
    out["ctr_ratio_to_campaign"] = _safe_div(out["ctr_w"], med)
    # GA4 landing dla final_url (dopasowanie po ścieżce)
    lp = landing_frame(f, window)
    if not lp.empty and "final_url" in out.columns:
        out["landing_key"] = out["final_url"].map(_path_key)
        out = out.merge(lp[["campaign_id", "landing_key", "bounce_rate_w", "sessions_w", "purchases_w",
                            "add_to_cart_w", "bounce_rate_b14"]].rename(
            columns={"sessions_w": "lp_sessions_w", "purchases_w": "lp_purchases_w", "add_to_cart_w": "lp_add_to_cart_w"}),
            on=["campaign_id", "landing_key"], how="left")
    out["account"] = f.account.key
    return out


def _path_key(url: str | None) -> str:
    if not url:
        return ""
    u = str(url).lower()
    u = u.split("?")[0]
    for p in ("https://", "http://"):
        if u.startswith(p):
            u = u[len(p):]
    if "/" in u:
        u = u[u.index("/"):]
    return u.rstrip("/") or "/"


# ---------------------------------------------------------------- poziom L4: landing (GA4)

def landing_frame(f: Frames, window: int = 7) -> pd.DataFrame:
    lp = f.ga4_landing
    if lp.empty:
        return pd.DataFrame()
    cols = ["sessions", "engaged_sessions", "item_views", "add_to_cart", "purchases", "revenue"]
    lp = lp.copy()
    lp["landing_key"] = lp["landing_page"].map(_path_key)
    key = ["campaign_id", "landing_key"]
    w = _window(lp, f.run_date, window)
    b = _window(lp, f.run_date, 14, window)
    names = lp.groupby(key, as_index=False)["landing_page"].first()
    out = names.merge(_sum(w, key, cols, "w"), on=key, how="left").merge(_sum(b, key, cols, "b14"), on=key, how="left")
    for c in cols:
        out[f"{c}_w"] = out[f"{c}_w"].fillna(0.0)
        out[f"{c}_b14"] = out[f"{c}_b14"].fillna(0.0)
    out["bounce_rate_w"] = 1.0 - _safe_div(out["engaged_sessions_w"], out["sessions_w"])
    out["bounce_rate_b14"] = 1.0 - _safe_div(out["engaged_sessions_b14"], out["sessions_b14"])
    out["bounce_jump"] = out["bounce_rate_w"] - out["bounce_rate_b14"]
    out["atc_rate_w"] = _safe_div(out["add_to_cart_w"], out["sessions_w"])
    out["atc_rate_b14"] = _safe_div(out["add_to_cart_b14"], out["sessions_b14"])
    out["purchase_per_atc_w"] = _safe_div(out["purchases_w"], out["add_to_cart_w"])
    out["purchase_per_atc_b14"] = _safe_div(out["purchases_b14"], out["add_to_cart_b14"])
    # koszt alokowany: koszt kampanii w oknie × udział sesji landingu
    cf = campaign_frame(f, window)
    if not cf.empty:
        out = out.merge(cf[["campaign_id", "campaign_name", "cost_w", "sessions_w"]].rename(
            columns={"cost_w": "campaign_cost_w", "sessions_w": "campaign_sessions_w"}), on="campaign_id", how="left")
        out["cost_w"] = out["campaign_cost_w"] * _safe_div(out["sessions_w"], out["campaign_sessions_w"]).fillna(0.0)
        out["cost_per_day_w"] = out["cost_w"] / window
    out["account"] = f.account.key
    return out


# ---------------------------------------------------------------- urządzenia

def device_frame(f: Frames, window: int = 7) -> pd.DataFrame:
    dv = f.ga4_device
    if dv.empty:
        return pd.DataFrame()
    w = _window(dv, f.run_date, window)
    g = w.groupby(["campaign_id", "device"], as_index=False)[["sessions", "purchases", "revenue"]].sum()
    p = g.pivot(index="campaign_id", columns="device", values=["sessions", "purchases"]).fillna(0.0)
    p.columns = [f"{a}_{b}" for a, b in p.columns]
    p = p.reset_index()
    for c in ("sessions_mobile", "sessions_desktop", "purchases_mobile", "purchases_desktop"):
        if c not in p.columns:
            p[c] = 0.0
    p["sessions_total"] = p[[c for c in p.columns if c.startswith("sessions_")]].sum(axis=1)
    p["mobile_share"] = _safe_div(p["sessions_mobile"], p["sessions_total"])
    p["cr_mobile"] = _safe_div(p["purchases_mobile"], p["sessions_mobile"])
    p["cr_desktop"] = _safe_div(p["purchases_desktop"], p["sessions_desktop"])
    p["cr_mobile_ratio"] = _safe_div(p["cr_mobile"], p["cr_desktop"])
    cf = campaign_frame(f, window)
    if not cf.empty:
        p = p.merge(cf[["campaign_id", "campaign_name", "cost_w", "cost_per_day_w"]], on="campaign_id", how="left")
        p["cost_mobile_per_day_w"] = p["cost_per_day_w"] * p["mobile_share"].fillna(0.0)
    p["account"] = f.account.key
    return p


# ---------------------------------------------------------------- search terms, słowa, produkty

def search_term_frame(f: Frames, window: int = 14) -> pd.DataFrame:
    st = f.ads_search_terms
    if st.empty:
        return pd.DataFrame()
    cols = ["cost", "impressions", "clicks", "conversions", "conv_value"]
    w = _window(st, f.run_date, window)
    key = ["campaign_id", "search_term"]
    out = _sum(w, key, cols, "w")
    extra = w.groupby(key, as_index=False).agg(ad_group_id=("ad_group_id", "first"),
                                                is_keyword=("is_keyword", "max"))
    out = out.merge(extra, on=key, how="left")
    out["days_w"] = window
    out["cost_per_day_w"] = out["cost_w"] / window
    cf = campaign_frame(f)
    if not cf.empty:
        out = out.merge(cf[["campaign_id", "campaign_name", "is_brand"]], on="campaign_id", how="left")
    excluded = [b.lower() for b in (f.account.excluded_brands or [])]
    out["is_excluded_brand"] = out["search_term"].map(lambda t: any(b in (t or "").lower() for b in excluded))
    # transakcje GA4 nie są dostępne per search term → używamy konwersji Ads jako proxy, oznaczone w regule
    out["account"] = f.account.key
    return out


def keyword_frame(f: Frames, window: int = 7) -> pd.DataFrame:
    kw = f.ads_keywords
    if kw.empty:
        return pd.DataFrame()
    cols = ["cost", "impressions", "clicks", "conversions"]
    w = _window(kw, f.run_date, window)
    key = ["ad_group_id", "keyword_id"]
    out = _sum(w, key, cols, "w")
    latest = kw.sort_values("date").groupby(key, as_index=False).last()[key + ["keyword", "match_type", "quality_score", "campaign_id"]]
    out = latest.merge(out, on=key, how="left")
    for c in cols:
        out[f"{c}_w"] = out[f"{c}_w"].fillna(0.0)
    out["cost_per_day_w"] = out["cost_w"] / window
    cf = campaign_frame(f)
    if not cf.empty:
        out = out.merge(cf[["campaign_id", "campaign_name"]], on="campaign_id", how="left")
    out["account"] = f.account.key
    return out


def product_frame(f: Frames, window: int = 7) -> pd.DataFrame:
    pr = f.ads_products
    if pr.empty:
        return pd.DataFrame()
    cols = ["cost", "impressions", "clicks", "conversions", "conv_value"]
    w = _window(pr, f.run_date, window)
    key = ["campaign_id", "item_id"]
    out = _sum(w, key, cols, "w")
    latest = pr.sort_values("date").groupby(key, as_index=False).last()[key + ["product_title", "category", "availability", "product_status"]]
    out = latest.merge(out, on=key, how="left")
    for c in cols:
        out[f"{c}_w"] = out[f"{c}_w"].fillna(0.0)
    out["cost_per_day_w"] = out["cost_w"] / window
    camp_cost = out.groupby("campaign_id")["cost_w"].transform("sum")
    out["share_of_campaign_cost"] = _safe_div(out["cost_w"], camp_cost)
    out["cr_w"] = _safe_div(out["conversions_w"], out["clicks_w"])
    out["cr_top_decile"] = out.groupby("campaign_id")["cr_w"].transform(lambda s: s.quantile(0.9))
    camp_impr = out.groupby("campaign_id")["impressions_w"].transform("sum")
    out["impression_share_in_campaign"] = _safe_div(out["impressions_w"], camp_impr)
    # REC-FEED-03: produkt sprzedaje wyraźnie więcej, niż wynika z jego udziału w wyświetleniach
    by_camp = out.groupby("campaign_id")
    out["conv_value_share"] = _safe_div(out["conv_value_w"], by_camp["conv_value_w"].transform("sum"))
    out["value_vs_impressions"] = _safe_div(out["conv_value_share"], out["impression_share_in_campaign"])
    out["campaign_cr_w"] = _safe_div(by_camp["conversions_w"].transform("sum"), by_camp["clicks_w"].transform("sum"))
    out["campaign_products_roas_w"] = _safe_div(by_camp["conv_value_w"].transform("sum"), camp_cost)
    acc = f.account
    out["break_even_roas"] = out["category"].map(lambda c: break_even_roas(acc, c))
    out["roas_w"] = _safe_div(out["conv_value_w"], out["cost_w"])
    # P1-2: Merchant Center — dostępność i status z MC mają pierwszeństwo (Ads nie podaje ich wiarygodnie)
    mc = f.merchant
    out["mc_status"], out["mc_issues"] = None, None
    if mc is not None and not mc.empty:
        out["offer_key"] = out["item_id"].astype(str).str.lower().str.replace(r"^.*:", "", regex=True)
        out = out.drop(columns=["mc_status", "mc_issues"]).merge(
            mc.drop_duplicates("offer_id").rename(columns={"offer_id": "offer_key"}), on="offer_key", how="left")
        out["availability"] = out["mc_availability"].fillna(out["availability"])
        disapproved = out["mc_status"].eq("NOT_ELIGIBLE_OR_DISAPPROVED")
        out["product_status"] = out["product_status"].where(~disapproved, "disapproved")
        out = out.drop(columns=["mc_availability"])
    out["mc_limited"] = out["mc_status"].eq("ELIGIBLE_LIMITED")
    # P1-4: ceny konkurencji po SKU (item_id w Ads = SKU x-komu)
    cp = f.competitor_prices
    price_cols = ["own_price", "cheapest_shop", "cheapest_price", "cheapest_promo", "diff_pln", "diff_pct", "competitor_url"]
    if cp is not None and not cp.empty:
        m = cp.rename(columns={"url": "competitor_url"})[["sku"] + price_cols].drop_duplicates("sku")
        out["sku"] = out["item_id"].astype(str).str.lower().str.replace(r"^.*:", "", regex=True)
        out = out.merge(m, on="sku", how="left")
    for c in price_cols:
        if c not in out.columns:
            out[c] = None
    out["diff_pct"] = pd.to_numeric(out["diff_pct"], errors="coerce")
    out["has_price_data"] = out["diff_pct"].notna()
    out["cheapest_promo"] = out["cheapest_promo"].fillna(False).astype(bool)
    out["promo_note"] = out["cheapest_promo"].map(lambda p: " (cena promocyjna — może wrócić)" if p else "")
    cf = campaign_frame(f)
    if not cf.empty:
        out = out.merge(cf[["campaign_id", "campaign_name", "roas_ga_w"]].rename(columns={"roas_ga_w": "campaign_roas_ga_w"}),
                        on="campaign_id", how="left")
    out["account"] = acc.key
    return out


# ---------------------------------------------------------------- Performance Max: grupy plików

def asset_group_frame(f: Frames, window: int = 14) -> pd.DataFrame:
    """P1-1: grupy plików PMax — okno 14 dni (_w), baseline 14 dni wcześniej (_b14), siła reklamy, udział w kampanii."""
    ag = f.ads_asset_groups
    if ag is None or ag.empty:
        return pd.DataFrame()
    cols = ["cost", "impressions", "clicks", "conversions", "conv_value"]
    key = ["asset_group_id"]
    latest = (ag.sort_values("date").groupby("asset_group_id", as_index=False).last()
              [["asset_group_id", "asset_group_name", "campaign_id", "campaign_name", "status", "ad_strength"]])
    w = _window(ag, f.run_date, window)
    b = _window(ag, f.run_date, 14, window)
    if f.promo_days:
        b = b[~b["date"].isin(f.promo_days)]
    out = latest.merge(_sum(w, key, cols, "w"), on=key, how="left").merge(_sum(b, key, cols, "b14"), on=key, how="left")
    for c in cols:
        out[f"{c}_w"] = out[f"{c}_w"].fillna(0.0)
        out[f"{c}_b14"] = out[f"{c}_b14"].fillna(0.0)
    out["days_w"] = window
    out["cost_per_day_w"] = out["cost_w"] / window
    out["roas_w"] = _safe_div(out["conv_value_w"], out["cost_w"])
    out["roas_b14"] = _safe_div(out["conv_value_b14"], out["cost_b14"])
    out["cpa_w"] = _safe_div(out["cost_w"], out["conversions_w"])
    out["roas_change_vs_b14"] = _safe_div(out["roas_w"] - out["roas_b14"], out["roas_b14"])
    camp_cost = out.groupby("campaign_id")["cost_w"].transform("sum")
    out["share_of_campaign_cost"] = _safe_div(out["cost_w"], camp_cost)
    acc = f.account
    out["category"] = out["asset_group_name"].map(lambda n: _category_of(n, acc))
    camp_cat = out["campaign_name"].map(lambda n: _category_of(n, acc))
    out["category"] = out["category"].fillna(camp_cat)
    out["break_even_roas"] = out["category"].map(lambda c: break_even_roas(acc, c))
    out["margin"] = 1.0 / out["break_even_roas"]
    out["weak_strength"] = out["ad_strength"].fillna("").isin(["POOR", "AVERAGE"])
    out["is_enabled"] = out["status"].fillna("ENABLED").eq("ENABLED")
    out["account"] = acc.key
    return out
