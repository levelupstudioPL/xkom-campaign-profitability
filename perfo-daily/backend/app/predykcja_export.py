"""Eksport ruchu Apple (GA4 + Google Ads) do aplikacji „Predykcja zakupów premierowych”.

Model predykcji (repo levelupstudioPL/xkom-price-monitor, katalog predykcja/) czyta plik
`predykcja/dane/ruch.json`. Ten moduł go buduje i wypycha tym samym mechanizmem co podgląd web
(PUT /contents przez API GitHub), więc do repo trafia wyłącznie agregat — dzień × konto × linia
produktowa — bez surowych wierszy kampanii.

Źródła, w kolejności jakości:
  1. API (gdy połączone konto Google): zapytania zawężone do Apple, więc można pobrać długą historię
     (premiery z 2025 r.) bez obciążania bazy Perfo:
       • GA4 — wyświetlenia / koszyk / zakupy kart produktu (itemName), cały ruch, nie tylko płatny,
       • Google Ads — produkty Shopping/PMax (tytuł produktu) i wyszukiwane hasła z „iphone”/„airpods”…
  2. Baza Perfo (tryb CSV, bez API): ads_product_daily i ads_search_term_daily z ostatnich ~45 dni.

Stan trzymany jest lokalnie w data/predykcja_ruch_cache.json (dzień|konto → agregat), więc dzienne
odświeżenie pobiera tylko ostatnie dni, a jednorazowe uzupełnienie historii — `--od 2025-08-01`.

CLI: python -m app.cli predykcja-ruch [--od 2025-08-01] [--do 2026-12-16] [--out ruch.json] [--bez-api]
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import __version__
from .config import settings
from .models import Account, AdsProductDaily, AdsSearchTermDaily

log = logging.getLogger("perfo.predykcja")

EXPORT_PATH = "predykcja/dane/ruch.json"
DNI_ODSWIEZENIA = 7            # dzienne odświeżenie: ostatnie 7 dni (GA4/Ads dopisują konwersje wstecz)
MIN_FRAZA_WYSW = 20            # frazy rzadsze nie trafiają do eksportu

# Kolejność pól w tablicach dziennych — zapisana też w eksporcie („pola”)
POLA = ["ga4_wysw", "ga4_koszyk", "ga4_zakupy", "ga4_przychod",
        "ads_wysw", "ads_klik", "ads_koszt", "ads_konw",
        "szuk_wysw", "szuk_klik"]

# ---------------------------------------------------------------- linie produktowe (zgodne z predykcja/build.py)
AKC = re.compile(r"(etui|case|szk[lł]o|glass|folia|lens|ładowark|ladowark|kabel|pasek|obudow|uchwyt|pokrowiec|ochron|strap|"
                 r"protection|bransolet|plecki|folio|wallet|backcover|magsafe|adapter|powerbank)", re.I)
REGEX_APPLE = r"(?i).*(iphone|i phone|ajfon|airpods|apple watch).*"   # RE2 — GAQL REGEXP_MATCH
RX_APPLE = re.compile(r"iphone|i phone|ajfon|airpods|apple watch", re.I)


def linia(nazwa: str) -> str | None:
    n = (nazwa or "").lower().replace("-", " ").replace("_", " ")
    n = re.sub(r"\bi\s?phone\b|\bajfon\b", "iphone", n)
    if "iphone" in n:
        if re.search(r"iphone\s*(duo|(\d+\s*)?fold)\b", n):
            return "iPhone Duo"
        m = re.search(r"iphone\s+(1[5-9]|2[0-9])\s*(pro\s*max|pro|plus|e)?\b", n)
        if m:
            suf = {"pro max": " Pro Max", "pro": " Pro", "plus": " Plus", "e": "e"}.get(re.sub(r"\s+", " ", m.group(2) or ""), "")
            return f"iPhone {m.group(1)}{suf}"
        m = re.search(r"iphone\s+air\s*(\d)?", n)
        if m:
            return "iPhone Air" + (f" {m.group(1)}" if m.group(1) else "")
    if "watch" in n and "apple" in n:
        for k, v in [("ultra 4", "Apple Watch Ultra 4"), ("ultra 3", "Apple Watch Ultra 3"),
                     ("series 12", "Apple Watch Series 12"), ("series 11", "Apple Watch Series 11"), ("se 3", "Apple Watch SE 3")]:
            if k in n:
                return v
    if "airpods" in n:
        for k, v in [("max 2", "AirPods Max 2"), ("pro 3", "AirPods Pro 3"), ("airpods 5", "AirPods 5"), ("airpods 4", "AirPods 4")]:
            if k in n:
                return v
    return None


def czy_akcesorium(nazwa: str) -> bool:
    n = (nazwa or "").lower()
    if re.match(r"(smartfon |smartwatch |słuchawki \w+ )?apple", n):
        return False
    return bool(AKC.search(n)) or bool(re.search(r"\b(do|dla|for)\s+(apple\s+)?iphone", n))


# ---------------------------------------------------------------- pobieranie
def _pusty():
    return {"urz": defaultdict(lambda: [0.0] * len(POLA)), "akc": defaultdict(lambda: [0.0] * len(POLA)),
            "fr": defaultdict(lambda: [0, 0])}


def _dodaj(dzien: dict, nazwa: str, wartosci: dict[str, float]):
    lin = linia(nazwa)
    if not lin:
        return
    rodz = "akc" if czy_akcesorium(nazwa) else "urz"
    w = dzien[rodz][lin]
    for k, v in wartosci.items():
        w[POLA.index(k)] += float(v or 0)


def _dodaj_fraze(dzien: dict, fraza: str, wysw: int, klik: int):
    lin = linia(fraza)
    if not lin:
        return
    w = dzien["urz"][lin]
    w[POLA.index("szuk_wysw")] += wysw
    w[POLA.index("szuk_klik")] += klik
    f = dzien["fr"][fraza.strip().lower()]
    f[0] += wysw
    f[1] += klik


GAQL_PRODUKTY = """
SELECT segments.date, segments.product_title, metrics.impressions, metrics.clicks, metrics.cost_micros, metrics.conversions
FROM shopping_performance_view
WHERE segments.date BETWEEN '{od}' AND '{do}' AND segments.product_title REGEXP_MATCH '{rx}' AND metrics.impressions > 0
"""
GAQL_FRAZY = """
SELECT segments.date, search_term_view.search_term, metrics.impressions, metrics.clicks
FROM search_term_view
WHERE segments.date BETWEEN '{od}' AND '{do}' AND search_term_view.search_term REGEXP_MATCH '{rx}' AND metrics.impressions > 0
"""


def _api_ads(acc: Account, od: dt.date, do: dt.date, dni: dict) -> list[str]:
    from .connectors import google_ads
    cli = google_ads.client()
    uwagi = []
    for r in google_ads._rows(cli, acc.customer_id, GAQL_PRODUKTY.format(od=od, do=do, rx=REGEX_APPLE)):
        _dodaj(dni[(r.segments.date, acc.key)], r.segments.product_title,
               {"ads_wysw": r.metrics.impressions, "ads_klik": r.metrics.clicks,
                "ads_koszt": r.metrics.cost_micros / 1e6, "ads_konw": r.metrics.conversions})
    for r in google_ads._rows(cli, acc.customer_id, GAQL_FRAZY.format(od=od, do=do, rx=REGEX_APPLE)):
        _dodaj_fraze(dni[(r.segments.date, acc.key)], r.search_term_view.search_term, int(r.metrics.impressions), int(r.metrics.clicks))
    return uwagi


def _api_ga4(acc: Account, od: dt.date, do: dt.date, dni: dict):
    from google.analytics.data_v1beta.types import DateRange, Dimension, Filter, FilterExpression, Metric, RunReportRequest

    from .connectors import ga4
    cli = ga4.client()
    metryki = {"itemsViewed": "ga4_wysw", "itemsAddedToCart": "ga4_koszyk", "itemsPurchased": "ga4_zakupy", "itemRevenue": "ga4_przychod"}
    offset = 0
    while True:
        req = RunReportRequest(
            property=f"properties/{acc.ga4_property}",
            dimensions=[Dimension(name="date"), Dimension(name="itemName")],
            metrics=[Metric(name=m) for m in metryki],
            date_ranges=[DateRange(start_date=od.isoformat(), end_date=do.isoformat())],
            dimension_filter=FilterExpression(filter=Filter(field_name="itemName", string_filter=Filter.StringFilter(
                match_type=Filter.StringFilter.MatchType.PARTIAL_REGEXP, value="iphone|airpods|apple watch", case_sensitive=False))),
            limit=100000, offset=offset)
        resp = cli.run_report(req)
        for r in resp.rows:
            d = r.dimension_values[0].value
            dzien = f"{d[:4]}-{d[4:6]}-{d[6:]}"
            _dodaj(dni[(dzien, acc.key)], r.dimension_values[1].value,
                   {pole: float(r.metric_values[i].value or 0) for i, pole in enumerate(metryki.values())})
        offset += len(resp.rows)
        if not resp.rows or offset >= resp.row_count:
            break


def _z_bazy(db: Session, acc: Account, od: dt.date, do: dt.date, dni: dict):
    """Tryb bez API: to, co Perfo ma w bazie (import CSV lub wcześniejszy sync)."""
    q = select(AdsProductDaily).where(AdsProductDaily.account == acc.key, AdsProductDaily.date.between(od, do))
    for p in db.execute(q).scalars():
        if p.product_title and RX_APPLE.search(p.product_title):
            _dodaj(dni[(p.date.isoformat(), acc.key)], p.product_title,
                   {"ads_wysw": p.impressions, "ads_klik": p.clicks, "ads_koszt": p.cost, "ads_konw": p.conversions})
    q = select(AdsSearchTermDaily).where(AdsSearchTermDaily.account == acc.key, AdsSearchTermDaily.date.between(od, do))
    for s in db.execute(q).scalars():
        if RX_APPLE.search(s.search_term):
            _dodaj_fraze(dni[(s.date.isoformat(), acc.key)], s.search_term, s.impressions, s.clicks)


def zbierz(db: Session, od: dt.date, do: dt.date, bez_api: bool = False) -> tuple[dict, list[dict]]:
    """Zwraca ({(dzień, konto): agregat}, status źródeł)."""
    dni: dict = defaultdict(_pusty)
    status = []
    for acc in db.execute(select(Account).order_by(Account.key)).scalars().all():
        api_ads = not bez_api and settings.ads_configured and acc.customer_id
        api_ga4 = not bez_api and settings.ga4_configured and acc.ga4_property
        if api_ads:
            try:
                _api_ads(acc, od, do, dni)
                status.append({"konto": acc.key, "zrodlo": "google_ads_api", "status": "ok"})
            except Exception as e:  # noqa: BLE001 — jedno źródło nie blokuje drugiego
                log.exception("predykcja: Ads API %s", acc.key)
                status.append({"konto": acc.key, "zrodlo": "google_ads_api", "status": "błąd", "blad": str(e)[:200]})
                api_ads = False
        if not api_ads:
            _z_bazy(db, acc, od, do, dni)
            status.append({"konto": acc.key, "zrodlo": "baza_perfo", "status": "ok"})
        if api_ga4:
            try:
                _api_ga4(acc, od, do, dni)
                status.append({"konto": acc.key, "zrodlo": "ga4_api", "status": "ok"})
            except Exception as e:  # noqa: BLE001
                log.exception("predykcja: GA4 API %s", acc.key)
                status.append({"konto": acc.key, "zrodlo": "ga4_api", "status": "błąd", "blad": str(e)[:200]})
        else:
            status.append({"konto": acc.key, "zrodlo": "ga4_api", "status": "brak konfiguracji"})
    return dni, status


# ---------------------------------------------------------------- cache i eksport
def _cache_path() -> Path:
    return settings.data_dir / "predykcja_ruch_cache.json"


def _wczytaj_cache() -> dict:
    p = _cache_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            log.warning("predykcja: uszkodzony cache — buduję od nowa")
    return {"dni": {}}


def scal(cache: dict, dni: dict, od: dt.date, do: dt.date, konta: list[str]) -> dict:
    """Zastępuje w cache cały zakres od–do dla pobranych kont (także dni bez ruchu Apple)."""
    for k in list(cache["dni"]):
        d, a = k.split("|")
        if a in konta and od.isoformat() <= d <= do.isoformat():
            del cache["dni"][k]
    for (d, a), v in dni.items():
        cache["dni"][f"{d}|{a}"] = {
            "urz": {k: [round(x, 2) for x in w] for k, w in v["urz"].items()},
            "akc": {k: [round(x, 2) for x in w] for k, w in v["akc"].items()},
            "fr": {f: w for f, w in v["fr"].items()},
        }
    zakres = cache.get("zakres") or {"od": od.isoformat(), "do": do.isoformat()}
    cache["zakres"] = {"od": min(zakres["od"], od.isoformat()), "do": max(zakres["do"], do.isoformat())}
    return cache


def zbuduj_eksport(cache: dict, status: list[dict] | None = None) -> dict:
    linie: dict = {}
    frazy: dict = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for k, v in sorted(cache["dni"].items()):
        d, a = k.split("|")
        for rodz in ("urz", "akc"):
            for lin, w in v[rodz].items():
                if not any(w):
                    continue
                linie.setdefault(lin, {"urz": {}, "akc": {}})[rodz].setdefault(d, {})[a] = w
        for f, (wy, kl) in v["fr"].items():
            lin = linia(f)
            if lin:
                frazy[lin][f][0] += wy
                frazy[lin][f][1] += kl
    for lin, fr in frazy.items():
        top = sorted(((f, w[0], w[1]) for f, w in fr.items() if w[0] >= MIN_FRAZA_WYSW), key=lambda x: -x[1])[:15]
        if top:
            linie.setdefault(lin, {"urz": {}, "akc": {}})["frazy"] = [list(t) for t in top]
    return {
        "wygenerowano": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "zrodlo": f"perfo-daily {__version__}",
        "opis": "Ruch Apple z GA4 (karty produktu, cały ruch) i Google Ads (Shopping/PMax + wyszukiwane hasła); "
                "agregat dzień × konto × linia, urz = urządzenie, akc = akcesoria do linii.",
        "zakres": cache.get("zakres"),
        "pola": POLA,
        "status": status or [],
        "linie": dict(sorted(linie.items())),
    }


def eksportuj(db: Session, od: dt.date | None = None, do: dt.date | None = None, bez_api: bool = False) -> dict:
    do = do or (dt.date.today() - dt.timedelta(days=1))
    od = od or (do - dt.timedelta(days=DNI_ODSWIEZENIA - 1))
    dni, status = zbierz(db, od, do, bez_api=bez_api)
    konta = [a.key for a in db.execute(select(Account)).scalars().all()]
    cache = scal(_wczytaj_cache(), dni, od, do, konta)
    _cache_path().parent.mkdir(parents=True, exist_ok=True)
    _cache_path().write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return zbuduj_eksport(cache, status)


def skonfigurowany() -> bool:
    return bool(settings.predykcja_repo and (settings.predykcja_token or settings.github_web_token))


def publikuj(db: Session, od: dt.date | None = None, do: dt.date | None = None, bez_api: bool = False) -> dict:
    from .web_export import push_to_github
    dane = eksportuj(db, od, do, bez_api=bez_api)
    tresc = json.dumps(dane, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    res = push_to_github(tresc, repo=settings.predykcja_repo, token=settings.predykcja_token or settings.github_web_token,
                         branch=settings.predykcja_branch or "main", path=settings.predykcja_path or EXPORT_PATH)
    res["linie"] = len(dane["linie"])
    log.info("predykcja: ruch.json opublikowany (%s linii, %s B)", res["linie"], res["bytes"])
    return res
