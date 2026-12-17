"""Generator danych syntetycznych (demo) z celowo wstawionymi problemami, żeby każda reguła
miała na czym odpalić. Deterministyczny (seed), 60 dni dla kont xkom i neonet."""
from __future__ import annotations

import datetime as dt
import random

from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..models import (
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

CAMPAIGNS = {
    "xkom": [
        # id, nazwa, typ, strategia, tROAS, budżet/dzień, koszt/dzień, realny ROAS GA, AOV, problem
        ("101", "Search | Laptopy | Non-brand", "SEARCH", "TARGET_ROAS", 14.0, 3000, 2600, 16.0, 4200, None),
        ("102", "PMax | Laptopy gamingowe", "PERFORMANCE_MAX", "TARGET_ROAS", 12.0, 4000, 3400, 15.0, 5600, "no_purchases_3d"),
        ("103", "Search | Monitory", "SEARCH", "TARGET_ROAS", 10.0, 900, 880, 14.0, 1500, "lost_is_budget"),
        ("104", "Search | Smartfony | iPhone", "SEARCH", "TARGET_ROAS", 15.0, 2500, 2100, 18.0, 4100, "weak_rsa"),
        ("105", "Search | x-kom brand", "SEARCH", "MAXIMIZE_CONVERSION_VALUE", None, 1500, 1200, 25.0, 900, "brand_is_low"),
        ("106", "Search | Telewizory", "SEARCH", "TARGET_ROAS", 18.0, 1800, 700, 13.5, 2900, "troas_too_high"),
        ("107", "PMax | Akcesoria", "PERFORMANCE_MAX", "TARGET_ROAS", 4.0, 1200, 1100, 5.0, 180, "oos_product"),
        ("108", "Search | Audio | Słuchawki", "SEARCH", "MAXIMIZE_CONVERSIONS", None, 600, 560, 7.0, 450, "bounce_jump"),
        ("109", "Search | Smartwatche", "SEARCH", "TARGET_CPA", None, 500, 480, 4.0, 2000, "no_ga4"),
        ("110", "Demand Gen | Gaming", "DEMAND_GEN", "MAXIMIZE_CONVERSIONS", None, 800, 700, 11.0, 900, "mobile_cr"),
        ("111", "Search | Drukarki", "SEARCH", "MAXIMIZE_CLICKS", None, 400, 300, 12.0, 700, "disapproved"),
    ],
    "neonet": [
        ("201", "Search | AGD | Lodówki", "SEARCH", "TARGET_ROAS", 8.0, 2000, 1800, 10.0, 2600, None),
        ("202", "PMax | Telewizory", "PERFORMANCE_MAX", "TARGET_ROAS", 8.0, 3000, 2700, 8.5, 3100, "roas_below_be"),
        ("203", "Search | Neonet brand", "SEARCH", "MAXIMIZE_CONVERSION_VALUE", None, 1000, 850, 25.0, 800, None),
        ("204", "Search | Smartfony | Samsung", "SEARCH", "TARGET_ROAS", 16.0, 1500, 1400, 24.0, 3200, "lost_is_budget"),
        ("205", "Search | Laptopy", "SEARCH", "TARGET_ROAS", 14.0, 1200, 1000, 16.0, 3800, "cost_spike"),
        ("206", "Search | Akcesoria AGD", "SEARCH", "MAXIMIZE_CONVERSIONS", None, 300, 280, 5.0, 150, "weak_rsa"),
    ],
}

SEARCH_TERMS_GOOD = ["laptop gamingowy rtx 4060", "monitor 27 cali 144hz", "iphone 17 pro", "lodówka side by side",
                     "telewizor 65 cali oled", "samsung galaxy s26", "słuchawki bezprzewodowe", "smartwatch garmin"]
SEARCH_TERMS_BAD = ["tani laptop używany", "darmowe gry", "jak naprawić laptop", "laptop opinie forum",
                    "sterowniki do drukarki", "instrukcja obsługi lodówki", "media expert laptopy", "allegro monitor"]


# (konto, kampania) → ile dni temu zmieniono kampanię; od zmiany przychód spada (REC-STRAT-CHG-01)
CHANGE_DROP = {("neonet", "201"): 6}
# grupy plików PMax: (konto, kampania) → [(id, nazwa, siła, problem)]
ASSET_GROUPS = {
    ("xkom", "102"): [("10201", "Laptopy RTX 50", "POOR", "weak"), ("10202", "Laptopy 14 cali", "EXCELLENT", None)],
    ("xkom", "107"): [("10701", "Kable i adaptery", "GOOD", "no_conv"), ("10702", "Ładowarki", "GOOD", None)],
    ("neonet", "202"): [("20201", "TV 65 i więcej", "GOOD", "below_be"), ("20202", "TV 43-55", "GOOD", "roas_drop")],
}


def _pmax_and_changes(acc: str, run_date: dt.date, days: int, rng: random.Random, out: dict) -> None:
    """Grupy plików PMax (koszt dzielony z kampanii) i historia zmian — dane do reguł PMAX i CHG."""
    camp = {r["campaign_id"]: r for r in out[AdsCampaignDaily] if r["date"] == run_date}
    by_day: dict[tuple, dict] = {(r["campaign_id"], r["date"]): r for r in out[AdsCampaignDaily]}
    for (a, cid), groups in ASSET_GROUPS.items():
        if a != acc or cid not in camp:
            continue
        for i in range(days - 1, -1, -1):
            d = run_date - dt.timedelta(days=i)
            c = by_day.get((cid, d))
            if not c:
                continue
            for j, (gid, gname, strength, problem) in enumerate(groups):
                share = 0.6 if j == 0 else 0.4
                cost = c["cost"] * share
                conv = c["conversions"] * share
                value = c["conv_value"] * share
                if problem == "no_conv" and i <= 13:
                    conv, value = 0.0, 0.0
                if problem == "below_be":
                    value *= 0.55
                if problem == "roas_drop" and i <= 13:
                    value *= 0.5
                out[AdsAssetGroupDaily].append(dict(
                    date=d, account=acc, campaign_id=cid, campaign_name=c["campaign_name"], asset_group_id=gid,
                    asset_group_name=gname, status="ENABLED", ad_strength=strength, cost=round(cost, 2),
                    impressions=int(c["impressions"] * share), clicks=int(c["clicks"] * share),
                    conversions=round(conv, 2), conv_value=round(value, 2)))
    for (a, cid), ago in CHANGE_DROP.items():
        if a != acc:
            continue
        d = run_date - dt.timedelta(days=ago)
        out[AdsChangeEvent].append(dict(
            date=d, account=acc, change_id=f"customers/1/changeEvents/{d:%Y%m%d}~{cid}", changed_at=f"{d} 14:05:00",
            campaign_id=cid, ad_group_id=None, resource_type="CAMPAIGN", operation="UPDATE",
            changed_fields="maximize_conversion_value.target_roas", user_email="specjalista@example.com",
            client_type="GOOGLE_ADS_WEB_CLIENT"))
    # automat Google — nie powinien liczyć się jako zmiana człowieka
    d = run_date - dt.timedelta(days=4)
    out[AdsChangeEvent].append(dict(
        date=d, account=acc, change_id=f"customers/1/changeEvents/{d:%Y%m%d}~auto", changed_at=f"{d} 03:00:00",
        campaign_id=next(iter(camp), None), ad_group_id=None, resource_type="AD_GROUP_CRITERION", operation="UPDATE",
        changed_fields="cpc_bid_micros", user_email=None, client_type="GOOGLE_ADS_AUTOMATED_RULE"))


def _rng(seed: str) -> random.Random:
    return random.Random(seed)


def generate(db: Session, run_date: dt.date, days: int = 60, accounts: tuple[str, ...] = ("xkom", "neonet")) -> dict:
    counts: dict[str, int] = {}
    for acc in accounts:
        for model in (AdsCampaignDaily, AdsAdGroupDaily, AdsSearchTermDaily, AdsKeywordDaily, AdsProductDaily,
                      Ga4CampaignDaily, Ga4LandingDaily, Ga4DeviceDaily, AdsAssetGroupDaily, AdsChangeEvent):
            db.execute(delete(model).where(model.account == acc))
        rows = _generate_account(acc, run_date, days)
        for model, recs in rows.items():
            db.bulk_insert_mappings(model, recs)
            counts[f"{acc}:{model.__tablename__}"] = len(recs)
    db.commit()
    return counts


def _generate_account(acc: str, run_date: dt.date, days: int) -> dict:
    rng = _rng(f"{acc}-{run_date}")
    out = {m: [] for m in (AdsCampaignDaily, AdsAdGroupDaily, AdsSearchTermDaily, AdsKeywordDaily, AdsProductDaily,
                          Ga4CampaignDaily, Ga4LandingDaily, Ga4DeviceDaily, AdsAssetGroupDaily, AdsChangeEvent)}
    for cid, name, ctype, strat, troas, budget, cost_pd, roas_real, aov, problem in CAMPAIGNS[acc]:
        cat = _cat(name)
        for i in range(days - 1, -1, -1):
            d = run_date - dt.timedelta(days=i)
            days_ago = i
            dow = 0.85 if d.weekday() >= 5 else 1.0
            noise = rng.uniform(0.85, 1.15)
            cost = cost_pd * dow * noise
            cpc = {"SEARCH": 1.6, "PERFORMANCE_MAX": 0.9, "DEMAND_GEN": 0.5}.get(ctype, 1.2) * rng.uniform(0.9, 1.1)
            clicks = int(cost / cpc)
            ctr = 0.045 if ctype == "SEARCH" else 0.012
            impressions = int(clicks / ctr)
            sessions = int(clicks * rng.uniform(0.88, 0.96))
            engaged = int(sessions * rng.uniform(0.55, 0.7))
            purchases = int(round(cost * roas_real * rng.uniform(0.8, 1.2) / aov))
            revenue = purchases * aov * rng.uniform(0.9, 1.1)
            lost_b, lost_r, s_is = 0.08, 0.15, 0.6
            if "brand" in name.lower():
                lost_b, lost_r, s_is = 0.02, 0.03, 0.95
            policy, strength, hl, ds = "APPROVED", "GOOD", 12, 4
            bounce_scale = 1.0
            mobile_cr_scale = 1.0
            has_ga = True
            # --- problemy wstawione celowo
            if problem == "no_purchases_3d" and days_ago <= 2:
                purchases, revenue = 0, 0.0
            if problem == "lost_is_budget":
                lost_b, s_is = 0.38, 0.45
            if problem == "weak_rsa":
                strength, hl, ds = "POOR", 4, 2
                ctr = 0.019
                impressions = int(clicks / ctr)
            if problem == "brand_is_low":
                s_is, lost_b, lost_r = 0.82, 0.12, 0.06
            if problem == "troas_too_high":
                lost_b = 0.33
            if problem == "bounce_jump" and days_ago <= 4:
                bounce_scale = 2.2
                purchases = int(purchases * 0.3)
                revenue = purchases * aov
            if problem == "no_ga4":
                has_ga = False
            if problem == "mobile_cr":
                mobile_cr_scale = 0.3
            if problem == "disapproved" and days_ago <= 1:
                policy = "DISAPPROVED"
                cost, clicks, impressions, sessions, purchases, revenue = cost * 0.1, int(clicks * 0.1), int(impressions * 0.1), int(sessions * 0.1), 0, 0.0
            if problem == "cost_spike" and days_ago <= 2:
                cost *= 1.7
                clicks = int(clicks * 1.6)
                impressions = int(impressions * 1.6)
            if (acc, cid) in CHANGE_DROP and days_ago <= CHANGE_DROP[(acc, cid)] - 1:
                purchases = int(purchases * 0.45)   # spadek po zmianie w kampanii (REC-STRAT-CHG-01)
                revenue = purchases * aov
            conversions = purchases * rng.uniform(0.9, 1.15)
            if days_ago <= 1 and acc == "xkom" and cid == "101":
                conversions = purchases * 1.6  # rozbieżność trackingu (REC-TRK-02)
            out[AdsCampaignDaily].append(dict(
                date=d, account=acc, campaign_id=cid, campaign_name=name, campaign_type=ctype, status="ENABLED",
                bidding_strategy=strat, target_roas=troas, target_cpa=60.0 if strat == "TARGET_CPA" else None,
                budget=budget, cost=round(cost, 2), impressions=impressions, clicks=clicks,
                conversions=round(conversions, 2), conv_value=round(conversions * aov, 2),
                search_is=s_is if ctype == "SEARCH" else None,
                lost_is_budget=lost_b if ctype == "SEARCH" else None,
                lost_is_rank=lost_r if ctype == "SEARCH" else None))
            # grupy reklam (2 na kampanię Search, 1 asset group dla PMax)
            n_groups = 2 if ctype == "SEARCH" else 1
            for g in range(n_groups):
                gid = f"{cid}0{g + 1}"
                share = 0.65 if g == 0 else 0.35
                url = _url(acc, name, g)
                out[AdsAdGroupDaily].append(dict(
                    date=d, account=acc, campaign_id=cid, campaign_name=name, ad_group_id=gid,
                    ad_group_name=f"{name.split('|')[-1].strip()} {'ogólne' if g == 0 else 'modele'}",
                    status="ENABLED", final_url=url,
                    ad_strength=strength if g == 0 else "GOOD", headlines_count=hl if g == 0 else 13,
                    descriptions_count=ds if g == 0 else 4, ad_policy_status=policy if g == 0 else "APPROVED",
                    cost=round(cost * share, 2), impressions=int(impressions * share), clicks=int(clicks * share),
                    conversions=round(conversions * share, 2), conv_value=round(conversions * aov * share, 2)))
                if has_ga:
                    s = int(sessions * share)
                    out[Ga4LandingDaily].append(dict(
                        date=d, account=acc, campaign_id=cid, landing_page=url, sessions=s,
                        engaged_sessions=int(s * (0.62 / bounce_scale)), item_views=int(s * 0.7),
                        add_to_cart=int(s * 0.06), purchases=int(purchases * share), revenue=round(revenue * share, 2)))
            if has_ga:
                out[Ga4CampaignDaily].append(dict(
                    date=d, account=acc, campaign_id=cid, campaign_name=name, sessions=sessions,
                    engaged_sessions=int(engaged / bounce_scale), item_views=int(sessions * 0.7),
                    add_to_cart=int(sessions * 0.06), begin_checkout=int(sessions * 0.03), purchases=purchases,
                    revenue=round(revenue, 2)))
                ms = int(sessions * 0.66)
                mp = int(purchases * 0.66 * mobile_cr_scale)
                out[Ga4DeviceDaily].append(dict(date=d, account=acc, campaign_id=cid, device="mobile", sessions=ms,
                                                purchases=mp, revenue=round(mp * aov, 2)))
                out[Ga4DeviceDaily].append(dict(date=d, account=acc, campaign_id=cid, device="desktop",
                                                sessions=sessions - ms, purchases=purchases - mp,
                                                revenue=round((purchases - mp) * aov, 2)))
            # search terms i słowa (Search)
            if ctype == "SEARCH":
                for t in rng.sample(SEARCH_TERMS_GOOD, 3):
                    c = cost * rng.uniform(0.03, 0.08)
                    out[AdsSearchTermDaily].append(dict(date=d, account=acc, campaign_id=cid, ad_group_id=f"{cid}01",
                                                        search_term=t, match_type="BROAD", is_keyword=rng.random() > 0.4,
                                                        cost=round(c, 2), impressions=int(c * 20), clicks=int(c / cpc),
                                                        conversions=round(c / cpc * 0.03, 2), conv_value=round(c / cpc * 0.03 * aov, 2)))
                for t in rng.sample(SEARCH_TERMS_BAD, 2):
                    c = cost * rng.uniform(0.02, 0.05)
                    out[AdsSearchTermDaily].append(dict(date=d, account=acc, campaign_id=cid, ad_group_id=f"{cid}01",
                                                        search_term=t, match_type="BROAD", is_keyword=False,
                                                        cost=round(c, 2), impressions=int(c * 25), clicks=int(c / cpc),
                                                        conversions=0.0, conv_value=0.0))
                for k, (kw, qs) in enumerate(((f"{cat} sklep", 7), (f"{cat} tani", 3), (f"{cat} ranking", 6))):
                    c = cost * (0.25 if k == 0 else 0.12)
                    out[AdsKeywordDaily].append(dict(date=d, account=acc, campaign_id=cid, ad_group_id=f"{cid}01",
                                                     keyword_id=f"{cid}kw{k}", keyword=kw,
                                                     match_type="PHRASE", quality_score=qs, cost=round(c, 2),
                                                     impressions=int(c * 22), clicks=int(c / cpc), conversions=round(c / cpc * 0.02, 2)))
            # produkty (PMax)
            if ctype == "PERFORMANCE_MAX":
                for p in range(6):
                    share = [0.32, 0.22, 0.16, 0.12, 0.1, 0.08][p]
                    avail = "in_stock"
                    if problem == "oos_product" and p == 0 and days_ago <= 1:
                        avail = "out_of_stock"
                    pconv = conversions * share * (1.8 if p == 5 else 1.0)
                    out[AdsProductDaily].append(dict(
                        date=d, account=acc, campaign_id=cid, item_id=f"{cid}-P{p}", product_title=f"{cat.title()} model {p + 1}",
                        category=cat, availability=avail, product_status="approved",
                        cost=round(cost * share, 2), impressions=int(impressions * share * (0.3 if p == 5 else 1)),
                        clicks=int(clicks * share), conversions=round(pconv, 2), conv_value=round(pconv * aov, 2)))
    _pmax_and_changes(acc, run_date, days, rng, out)
    return out


def _cat(name: str) -> str:
    n = name.lower()
    for c in ("laptopy", "monitory", "smartfony", "telewizory", "akcesoria", "audio", "smartwatche", "gaming",
              "drukarki", "agd"):
        if c in n:
            return c
    return "inne"


def _url(acc: str, name: str, g: int) -> str:
    host = "https://www.x-kom.pl" if acc == "xkom" else "https://www.neonet.pl"
    return f"{host}/g/{_cat(name)}{'' if g == 0 else '-modele'}.html"
