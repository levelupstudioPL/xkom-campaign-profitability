"""Konektor Google Ads API → ramki zgodne ze źródłami CSV (ads_campaign, ads_adgroup, ads_search_terms,
ads_keywords, ads_products). Te same dane dostępowe co aplikacja rentowności (../app/connectors/google_ads.py):
developer token (Basic), OAuth (client id/secret + refresh token) lub konto serwisowe, login_customer_id = MCC.

Biblioteka `google-ads` jest opcjonalna (requirements-connectors.txt); importowana leniwie.
"""
from __future__ import annotations

import datetime as dt
import logging

import pandas as pd

from ..config import settings

log = logging.getLogger("perfo.connectors.ads")

CAMPAIGN_Q = """
SELECT segments.date, campaign.id, campaign.name, campaign.advertising_channel_type, campaign.status,
  campaign.bidding_strategy_type, campaign.target_roas.target_roas, campaign.target_cpa.target_cpa_micros,
  campaign_budget.amount_micros,
  metrics.cost_micros, metrics.impressions, metrics.clicks, metrics.conversions, metrics.conversions_value,
  metrics.search_impression_share, metrics.search_budget_lost_impression_share, metrics.search_rank_lost_impression_share
FROM campaign
WHERE segments.date BETWEEN '{d_from}' AND '{d_to}' AND campaign.status != 'REMOVED' AND metrics.impressions > 0
"""

ADGROUP_Q = """
SELECT segments.date, campaign.id, campaign.name, ad_group.id, ad_group.name, ad_group.status,
  metrics.cost_micros, metrics.impressions, metrics.clicks, metrics.conversions, metrics.conversions_value
FROM ad_group
WHERE segments.date BETWEEN '{d_from}' AND '{d_to}' AND ad_group.status != 'REMOVED' AND metrics.impressions > 0
"""

ADS_Q = """
SELECT ad_group.id, ad_group_ad.ad.id, ad_group_ad.ad.type, ad_group_ad.ad_strength,
  ad_group_ad.policy_summary.approval_status, ad_group_ad.ad.final_urls,
  ad_group_ad.ad.responsive_search_ad.headlines, ad_group_ad.ad.responsive_search_ad.descriptions
FROM ad_group_ad
WHERE ad_group_ad.status = 'ENABLED' AND ad_group.status = 'ENABLED' AND campaign.status = 'ENABLED'
"""

# hasła tylko z kliknięciami: reguły KW wymagają kosztu lub konwersji, a bez filtra duże konto daje miliony wierszy
SEARCH_TERMS_Q = """
SELECT segments.date, campaign.id, ad_group.id, search_term_view.search_term, search_term_view.status,
  segments.search_term_match_type,
  metrics.cost_micros, metrics.impressions, metrics.clicks, metrics.conversions, metrics.conversions_value
FROM search_term_view
WHERE segments.date BETWEEN '{d_from}' AND '{d_to}' AND metrics.clicks > 0
"""

KEYWORDS_Q = """
SELECT segments.date, campaign.id, ad_group.id, ad_group_criterion.criterion_id, ad_group_criterion.keyword.text,
  ad_group_criterion.keyword.match_type, ad_group_criterion.quality_info.quality_score,
  metrics.cost_micros, metrics.impressions, metrics.clicks, metrics.conversions
FROM keyword_view
WHERE segments.date BETWEEN '{d_from}' AND '{d_to}' AND ad_group_criterion.status != 'REMOVED' AND metrics.impressions > 0
"""

PRODUCTS_Q = """
SELECT segments.date, campaign.id, segments.product_item_id, segments.product_title, segments.product_type_l1,
  metrics.cost_micros, metrics.impressions, metrics.clicks, metrics.conversions, metrics.conversions_value
FROM shopping_performance_view
WHERE segments.date BETWEEN '{d_from}' AND '{d_to}' AND metrics.impressions > 0
"""


_UNSET = object()


def client(login_customer_id=_UNSET):
    from google.ads.googleads.client import GoogleAdsClient

    cfg: dict = {"use_proto_plus": True}
    if settings.google_ads_developer_token:   # opcjonalny (wycofany przez Google 09.2026; API go ignoruje)
        cfg["developer_token"] = settings.google_ads_developer_token
    login = settings.google_ads_login_customer_id if login_customer_id is _UNSET else login_customer_id
    if login:
        cfg["login_customer_id"] = str(login).replace("-", "")
    if settings.google_ads_json_key_file:
        cfg["json_key_file_path"] = settings.google_ads_json_key_file
        if settings.google_ads_impersonated_email:
            cfg["impersonated_email"] = settings.google_ads_impersonated_email
    else:
        from . import google_auth
        oauth = google_auth.client_config()
        rt = settings.google_ads_refresh_token or google_auth.refresh_token_value()
        cid = settings.google_ads_client_id or (oauth["installed"]["client_id"] if oauth else "")
        sec = settings.google_ads_client_secret or (oauth["installed"]["client_secret"] if oauth else "")
        cfg.update({"client_id": cid, "client_secret": sec, "refresh_token": rt})
    return GoogleAdsClient.load_from_dict(cfg)


def _rows(cli, customer_id: str, query: str):
    svc = cli.get_service("GoogleAdsService")
    for batch in svc.search_stream(customer_id=customer_id.replace("-", ""), query=query):
        yield from batch.results


def _enum(v) -> str:
    s = str(v)
    return s.split(".")[-1] if "." in s else s


def fmt_cid(cid) -> str:
    d = str(cid).replace("-", "")
    return f"{d[:3]}-{d[3:6]}-{d[6:]}" if len(d) == 10 else d


def accessible_accounts(max_children: int = 50) -> list[dict]:
    """Konta Ads widoczne dla połączonego konta Google: bezpośrednie + konta pod MCC (1 poziom)."""
    base = client(login_customer_id=None)
    ids = [rn.split("/")[-1] for rn in base.get_service("CustomerService").list_accessible_customers().resource_names]
    out: list[dict] = []
    for cid in ids:
        info = {"id": fmt_cid(cid), "name": None, "manager": False, "via": None}
        try:
            cli = client(login_customer_id=cid)
            for r in _rows(cli, cid, "SELECT customer.descriptive_name, customer.manager FROM customer LIMIT 1"):
                info["name"], info["manager"] = r.customer.descriptive_name, bool(r.customer.manager)
            out.append(info)
            if info["manager"]:
                q = ("SELECT customer_client.id, customer_client.descriptive_name, customer_client.manager "
                     f"FROM customer_client WHERE customer_client.level = 1 LIMIT {max_children}")
                for r in _rows(cli, cid, q):
                    out.append({"id": fmt_cid(r.customer_client.id), "name": r.customer_client.descriptive_name,
                                "manager": bool(r.customer_client.manager), "via": fmt_cid(cid)})
        except Exception as e:  # noqa: BLE001 — konto bez dostępu do odczytu: pokaż samo ID
            info["name"] = f"(brak odczytu: {type(e).__name__})"
            out.append(info)
    return out


def describe_accessible(limit: int = 30) -> str:
    try:
        accs = accessible_accounts()
    except Exception as e:  # noqa: BLE001
        return f"Nie udało się pobrać listy kont: {e}"
    if not accs:
        return "Połączone konto Google nie ma dostępu do żadnego konta Google Ads."
    lines = []
    for a in accs[:limit]:
        kind = "MCC" if a["manager"] else "konto"
        via = f" — przez MCC {a['via']} (wpisz {a['via']} w polu MCC)" if a["via"] else ""
        lines.append(f"  • {a['id']} {a['name'] or ''} [{kind}]{via}")
    more = f"\n  … i {len(accs) - limit} więcej" if len(accs) > limit else ""
    return "Konta Google Ads dostępne dla Twojego konta Google:\n" + "\n".join(lines) + more


def check(customer_id: str) -> str:
    cli = client()
    try:
        for r in _rows(cli, customer_id, "SELECT customer.id, customer.descriptive_name, customer.currency_code FROM customer LIMIT 1"):
            return f"Google Ads OK: {r.customer.descriptive_name} ({fmt_cid(r.customer.id)}, {r.customer.currency_code})"
    except Exception as e:
        short = _short_error(e)
        raise RuntimeError(f"{short} (konto {fmt_cid(customer_id)}).\n{describe_accessible()}") from e
    return "Google Ads: brak odpowiedzi"


def _short_error(e: Exception) -> str:
    """Z długiego GoogleAdsException wyciąga kod błędu i komunikat."""
    failure = getattr(e, "failure", None)
    if failure is not None and getattr(failure, "errors", None):
        er = failure.errors[0]
        code = next((f"{k}: {_enum(v)}" for k, v in type(er.error_code).to_dict(er.error_code, use_integers_for_enums=False).items() if v), "")
        return f"{code} — {er.message}".strip(" —")
    return str(e).splitlines()[0][:300]


def fetch_campaigns(cli, customer_id: str, d_from: dt.date, d_to: dt.date) -> pd.DataFrame:
    out = []
    for r in _rows(cli, customer_id, CAMPAIGN_Q.format(d_from=d_from, d_to=d_to)):
        troas = r.campaign.target_roas.target_roas if r.campaign.target_roas and r.campaign.target_roas.target_roas else None
        tcpa = r.campaign.target_cpa.target_cpa_micros / 1e6 if r.campaign.target_cpa and r.campaign.target_cpa.target_cpa_micros else None
        out.append(dict(
            date=dt.date.fromisoformat(r.segments.date), campaign_id=str(r.campaign.id), campaign_name=r.campaign.name,
            campaign_type=_enum(r.campaign.advertising_channel_type), status=_enum(r.campaign.status),
            bidding_strategy=_enum(r.campaign.bidding_strategy_type), target_roas=troas, target_cpa=tcpa,
            budget=r.campaign_budget.amount_micros / 1e6 if r.campaign_budget.amount_micros else None,
            cost=r.metrics.cost_micros / 1e6, impressions=int(r.metrics.impressions), clicks=int(r.metrics.clicks),
            conversions=float(r.metrics.conversions), conv_value=float(r.metrics.conversions_value),
            search_is=_frac(r.metrics.search_impression_share),
            lost_is_budget=_frac(r.metrics.search_budget_lost_impression_share),
            lost_is_rank=_frac(r.metrics.search_rank_lost_impression_share)))
    return pd.DataFrame(out)


def _frac(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if v <= 0 else min(v, 1.0)


def fetch_adgroups(cli, customer_id: str, d_from: dt.date, d_to: dt.date) -> pd.DataFrame:
    daily = []
    for r in _rows(cli, customer_id, ADGROUP_Q.format(d_from=d_from, d_to=d_to)):
        daily.append(dict(date=dt.date.fromisoformat(r.segments.date), campaign_id=str(r.campaign.id), campaign_name=r.campaign.name,
                          ad_group_id=str(r.ad_group.id), ad_group_name=r.ad_group.name, status=_enum(r.ad_group.status),
                          cost=r.metrics.cost_micros / 1e6, impressions=int(r.metrics.impressions), clicks=int(r.metrics.clicks),
                          conversions=float(r.metrics.conversions), conv_value=float(r.metrics.conversions_value)))
    df = pd.DataFrame(daily)
    if df.empty:
        return df
    # atrybuty reklam per grupa: najlepsza siła reklamy, liczba nagłówków/opisów pierwszej RSA, najgorszy status zasad, final URL
    order = {"POOR": 0, "AVERAGE": 1, "GOOD": 2, "EXCELLENT": 3}
    attrs: dict[str, dict] = {}
    for r in _rows(cli, customer_id, ADS_Q):
        gid = str(r.ad_group.id)
        a = attrs.setdefault(gid, {"ad_strength": None, "headlines_count": None, "descriptions_count": None,
                                   "ad_policy_status": "APPROVED", "final_url": None})
        strength = _enum(r.ad_group_ad.ad_strength)
        if strength in order and (a["ad_strength"] is None or order[strength] < order.get(a["ad_strength"], 9)):
            a["ad_strength"] = strength   # najsłabsza aktywna RSA decyduje o karcie
        pol = _enum(r.ad_group_ad.policy_summary.approval_status)
        if pol in ("DISAPPROVED",) or (pol in ("APPROVED_LIMITED", "AREA_OF_INTEREST_ONLY") and a["ad_policy_status"] == "APPROVED"):
            a["ad_policy_status"] = "DISAPPROVED" if pol == "DISAPPROVED" else "LIMITED"
        if _enum(r.ad_group_ad.ad.type) == "RESPONSIVE_SEARCH_AD" and a["headlines_count"] is None:
            a["headlines_count"] = len(r.ad_group_ad.ad.responsive_search_ad.headlines)
            a["descriptions_count"] = len(r.ad_group_ad.ad.responsive_search_ad.descriptions)
        if a["final_url"] is None and r.ad_group_ad.ad.final_urls:
            a["final_url"] = list(r.ad_group_ad.ad.final_urls)[0]
    for col in ("ad_strength", "headlines_count", "descriptions_count", "ad_policy_status", "final_url"):
        df[col] = df["ad_group_id"].map(lambda g, c=col: attrs.get(g, {}).get(c))
    return df


def fetch_search_terms(cli, customer_id: str, d_from: dt.date, d_to: dt.date) -> pd.DataFrame:
    out = []
    for r in _rows(cli, customer_id, SEARCH_TERMS_Q.format(d_from=d_from, d_to=d_to)):
        st = _enum(r.search_term_view.status)
        out.append(dict(date=dt.date.fromisoformat(r.segments.date), campaign_id=str(r.campaign.id), ad_group_id=str(r.ad_group.id),
                        search_term=r.search_term_view.search_term, match_type=_enum(r.segments.search_term_match_type),
                        is_keyword=st in ("ADDED", "ADDED_EXCLUDED"),
                        cost=r.metrics.cost_micros / 1e6, impressions=int(r.metrics.impressions), clicks=int(r.metrics.clicks),
                        conversions=float(r.metrics.conversions), conv_value=float(r.metrics.conversions_value)))
    return pd.DataFrame(out)


def fetch_keywords(cli, customer_id: str, d_from: dt.date, d_to: dt.date) -> pd.DataFrame:
    out = []
    for r in _rows(cli, customer_id, KEYWORDS_Q.format(d_from=d_from, d_to=d_to)):
        qs = r.ad_group_criterion.quality_info.quality_score
        out.append(dict(date=dt.date.fromisoformat(r.segments.date), campaign_id=str(r.campaign.id), ad_group_id=str(r.ad_group.id),
                        keyword_id=str(r.ad_group_criterion.criterion_id), keyword=r.ad_group_criterion.keyword.text,
                        match_type=_enum(r.ad_group_criterion.keyword.match_type), quality_score=int(qs) if qs else None,
                        cost=r.metrics.cost_micros / 1e6, impressions=int(r.metrics.impressions), clicks=int(r.metrics.clicks),
                        conversions=float(r.metrics.conversions)))
    return pd.DataFrame(out)


def fetch_products(cli, customer_id: str, d_from: dt.date, d_to: dt.date) -> pd.DataFrame:
    # shopping_performance_view zwraca produkt osobno dla każdej grupy reklam — sumujemy w locie do (dzień, kampania, produkt),
    # żeby przy dużym koncie nie trzymać milionów wierszy w pamięci
    acc: dict[tuple, list] = {}
    for r in _rows(cli, customer_id, PRODUCTS_Q.format(d_from=d_from, d_to=d_to)):
        k = (r.segments.date, str(r.campaign.id), str(r.segments.product_item_id).lower())
        m = r.metrics
        v = acc.get(k)
        if v is None:
            acc[k] = [r.segments.product_title, r.segments.product_type_l1 or None, m.cost_micros, int(m.impressions),
                      int(m.clicks), float(m.conversions), float(m.conversions_value)]
        else:
            v[2] += m.cost_micros
            v[3] += int(m.impressions)
            v[4] += int(m.clicks)
            v[5] += float(m.conversions)
            v[6] += float(m.conversions_value)
    out = [dict(date=dt.date.fromisoformat(d), campaign_id=c, item_id=i, product_title=t, category=cat,
                availability=None, product_status=None, cost=cost / 1e6, impressions=imp, clicks=clk,
                conversions=conv, conv_value=val)
           for (d, c, i), (t, cat, cost, imp, clk, conv, val) in acc.items()]
    return pd.DataFrame(out)


# ---------------------------------------------------------------- Performance Max: grupy plików

ASSET_GROUPS_Q = """
SELECT segments.date, campaign.id, campaign.name, asset_group.id, asset_group.name, asset_group.status,
       asset_group.ad_strength, metrics.cost_micros, metrics.impressions, metrics.clicks, metrics.conversions,
       metrics.conversions_value
FROM asset_group
WHERE segments.date BETWEEN '{d_from}' AND '{d_to}'
  AND campaign.advertising_channel_type = 'PERFORMANCE_MAX'
  AND metrics.impressions > 0
"""


def fetch_asset_groups(cli, customer_id: str, d_from: dt.date, d_to: dt.date) -> pd.DataFrame:
    out = []
    for r in _rows(cli, customer_id, ASSET_GROUPS_Q.format(d_from=d_from, d_to=d_to)):
        out.append(dict(date=dt.date.fromisoformat(r.segments.date), campaign_id=str(r.campaign.id),
                        campaign_name=r.campaign.name, asset_group_id=str(r.asset_group.id),
                        asset_group_name=r.asset_group.name, status=_enum(r.asset_group.status),
                        ad_strength=_enum(r.asset_group.ad_strength), cost=r.metrics.cost_micros / 1e6,
                        impressions=int(r.metrics.impressions), clicks=int(r.metrics.clicks),
                        conversions=float(r.metrics.conversions), conv_value=float(r.metrics.conversions_value)))
    return pd.DataFrame(out)


# ---------------------------------------------------------------- historia zmian (change_event)

CHANGES_Q = """
SELECT change_event.resource_name, change_event.change_date_time, change_event.change_resource_type,
       change_event.resource_change_operation, change_event.changed_fields, change_event.user_email,
       change_event.client_type, change_event.campaign, change_event.ad_group
FROM change_event
WHERE change_event.change_date_time >= '{d_from} 00:00:00' AND change_event.change_date_time <= '{d_to} 23:59:59'
ORDER BY change_event.change_date_time DESC
LIMIT 10000
"""
CHANGES_MAX_DAYS = 29   # API zwraca zmiany najwyżej z 30 dni wstecz


def _id_from_resource(rn: str | None) -> str | None:
    """customers/123/campaigns/456 → 456; customers/123/adGroups/789 → 789."""
    if not rn:
        return None
    return rn.rsplit("/", 1)[-1].split("~")[-1] or None


def fetch_changes(cli, customer_id: str, d_from: dt.date, d_to: dt.date) -> pd.DataFrame:
    d_from = max(d_from, dt.date.today() - dt.timedelta(days=CHANGES_MAX_DAYS))
    out = []
    for r in _rows(cli, customer_id, CHANGES_Q.format(d_from=d_from, d_to=d_to)):
        ce = r.change_event
        when = str(ce.change_date_time)[:19]
        fields = ", ".join(list(ce.changed_fields.paths)[:30]) if ce.changed_fields else ""
        out.append(dict(date=dt.date.fromisoformat(when[:10]), change_id=ce.resource_name[:255], changed_at=when,
                        campaign_id=_id_from_resource(ce.campaign), ad_group_id=_id_from_resource(ce.ad_group),
                        resource_type=_enum(ce.change_resource_type), operation=_enum(ce.resource_change_operation),
                        changed_fields=fields[:1024] or None, user_email=ce.user_email or None,
                        client_type=_enum(ce.client_type)))
    return pd.DataFrame(out)
