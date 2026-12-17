"""Import eksportów CSV z paneli Google Ads i GA4 (nagłówki PL / EN).

Semantyka: plik z datami D1..Dn ZASTĘPUJE w bazie wszystkie wiersze danego źródła i konta
dla tych dat (idempotentny re-import, nadpisanie D-1 po domknięciu GA4).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass, field

import pandas as pd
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
    ImportBatch,
)

SOURCES = {
    "ads_campaign": AdsCampaignDaily,
    "ads_adgroup": AdsAdGroupDaily,
    "ads_search_terms": AdsSearchTermDaily,
    "ads_keywords": AdsKeywordDaily,
    "ads_products": AdsProductDaily,
    "ads_asset_groups": AdsAssetGroupDaily,
    "ads_changes": AdsChangeEvent,
    "ga4_campaign": Ga4CampaignDaily,
    "ga4_landing": Ga4LandingDaily,
    "ga4_device": Ga4DeviceDaily,
}

# kanoniczna nazwa -> synonimy (po normalizacji: małe litery, bez diakrytyków i interpunkcji)
SYNONYMS: dict[str, list[str]] = {
    "date": ["dzien", "day", "date", "data", "data sesji"],
    "campaign_id": ["identyfikator kampanii", "campaign id", "id kampanii", "session campaign id",
                    "identyfikator kampanii sesji", "campaignid", "identyfikator kampanii google ads sesji",
                    "session google ads campaign id"],
    "campaign_name": ["kampania", "campaign", "session campaign", "kampania sesji", "nazwa kampanii",
                      "campaign name", "session google ads campaign name"],
    "campaign_type": ["typ kampanii", "campaign type", "advertising channel type"],
    "status": ["stan kampanii", "campaign state", "campaign status", "stan grupy reklam", "ad group state",
               "ad group status", "stan", "status"],
    "bidding_strategy": ["strategia ustalania stawek", "bid strategy type", "typ strategii ustalania stawek",
                         "bid strategy"],
    "target_roas": ["docelowy roas", "target roas"],
    "target_cpa": ["docelowy cpa", "target cpa"],
    "budget": ["budzet", "budget", "budzet dzienny", "daily budget"],
    "cost": ["koszt", "cost", "wydatki", "spend"],
    "impressions": ["wyswietlenia", "impressions", "impr"],
    "clicks": ["klikniecia", "clicks"],
    "conversions": ["konwersje", "conversions", "conv"],
    "conv_value": ["wart konw", "conv value", "wartosc konwersji", "conversion value", "wart konwersji"],
    "search_is": ["udzial w wysw w sieci wyszukiwania", "search impr share", "search impression share",
                  "udzial w wyswietleniach w sieci wyszukiwania"],
    "lost_is_budget": ["utrac udz w wysw budzet", "search lost is budget", "utracony udzial w wysw w sieci wyszuk budzet",
                       "search budget lost impression share", "utrac udz w wysw w sieci wyszuk budzet"],
    "lost_is_rank": ["utrac udz w wysw ranking", "search lost is rank", "utracony udzial w wysw w sieci wyszuk ranking",
                     "search rank lost impression share", "utrac udz w wysw w sieci wyszuk ranking"],
    "ad_group_id": ["identyfikator grupy reklam", "ad group id", "id grupy reklam", "session google ads ad group id",
                    "identyfikator grupy reklam google ads sesji"],
    "ad_group_name": ["grupa reklam", "ad group", "ad group name", "nazwa grupy reklam",
                      "session google ads ad group name"],
    "final_url": ["koncowy url", "final url", "adres url strony docelowej", "final urls"],
    "ad_strength": ["sila reklamy", "ad strength"],
    "headlines_count": ["liczba naglowkow", "headlines", "headline count"],
    "descriptions_count": ["liczba tekstow reklamy", "descriptions", "description count"],
    "ad_policy_status": ["stan zasad", "policy status", "stan zatwierdzenia", "approval status"],
    "search_term": ["wyszukiwane haslo", "search term", "wyszukiwane hasla", "search terms"],
    "match_type": ["typ dopasowania", "match type", "typ dopasowania wyszukiwanego hasla", "search term match type"],
    "is_keyword": ["dodano wykluczono", "added excluded", "added/excluded", "dodane wykluczone"],
    "keyword_id": ["identyfikator slowa kluczowego", "keyword id", "id slowa kluczowego"],
    "keyword": ["slowo kluczowe", "keyword", "slowo kluczowe w sieci wyszukiwania", "search keyword"],
    "quality_score": ["wynik jakosci", "quality score", "wynik jakosci hist"],
    "item_id": ["identyfikator produktu", "item id", "id produktu", "product id", "oferta id", "offer id"],
    "product_title": ["tytul produktu", "product title", "produkt", "product"],
    "category": ["kategoria", "category", "kategoria l1", "product type l1", "typ produktu poziom 1",
                 "kategoria produktu poziom 1", "category level 1"],
    "availability": ["dostepnosc", "availability"],
    "product_status": ["stan produktu", "product status", "status produktu"],
    "sessions": ["sesje", "sessions"],
    "engaged_sessions": ["sesje z zaangazowaniem", "engaged sessions"],
    "item_views": ["wyswietlenia produktu", "item views", "items viewed", "wyswietlone produkty"],
    "add_to_cart": ["dodania do koszyka", "add to carts", "add to cart", "dodanie do koszyka", "items added to cart",
                    "produkty dodane do koszyka"],
    "begin_checkout": ["rozpoczecia procesu platnosci", "checkouts", "begin checkout", "rozpoczecie platnosci"],
    "purchases": ["zakupy w e commerce", "ecommerce purchases", "transakcje", "transactions", "zakupy", "purchases",
                  "kluczowe zdarzenia", "key events", "purchase"],
    "revenue": ["laczne przychody", "total revenue", "przychody z zakupow", "purchase revenue", "przychod",
                "revenue", "przychody", "item revenue", "przychody z produktu"],
    "landing_page": ["strona docelowa", "landing page", "landing page query string", "strona docelowa ciag zapytania"],
    "device": ["kategoria urzadzenia", "device category", "urzadzenie", "device"],
}

REQUIRED: dict[str, list[str]] = {
    "ads_campaign": ["date", "campaign_id", "campaign_name", "cost"],
    "ads_adgroup": ["date", "campaign_id", "ad_group_id", "ad_group_name", "cost"],
    "ads_search_terms": ["date", "campaign_id", "ad_group_id", "search_term", "cost"],
    "ads_keywords": ["date", "campaign_id", "ad_group_id", "keyword", "cost"],
    "ads_products": ["date", "campaign_id", "item_id", "cost"],
    "ads_asset_groups": ["date", "campaign_id", "asset_group_id", "asset_group_name", "cost"],
    "ads_changes": ["date", "change_id", "changed_at"],
    "ga4_campaign": ["date", "campaign_id", "sessions"],
    "ga4_landing": ["date", "campaign_id", "landing_page", "sessions"],
    "ga4_device": ["date", "campaign_id", "device", "sessions"],
}

NUMERIC = {"cost", "impressions", "clicks", "conversions", "conv_value", "search_is", "lost_is_budget",
           "lost_is_rank", "budget", "target_roas", "target_cpa", "headlines_count", "descriptions_count",
           "quality_score", "sessions", "engaged_sessions", "item_views", "add_to_cart", "begin_checkout",
           "purchases", "revenue"}
PERCENT = {"search_is", "lost_is_budget", "lost_is_rank"}
INT = {"impressions", "clicks", "headlines_count", "descriptions_count", "quality_score", "sessions",
       "engaged_sessions", "item_views", "add_to_cart", "begin_checkout", "purchases"}
TOTAL_ROW_PREFIXES = ("lacznie", "total", "razem", "suma", "ogolem", "grand total")


@dataclass
class ImportResult:
    source: str
    account: str
    rows: int = 0
    date_min: dt.date | None = None
    date_max: dt.date | None = None
    warnings: list[str] = field(default_factory=list)
    columns_mapped: dict[str, str] = field(default_factory=dict)
    batch_id: str | None = None


# ---------------------------------------------------------------- normalizacja

def normalize_header(h: str) -> str:
    h = unicodedata.normalize("NFKD", str(h)).encode("ascii", "ignore").decode("ascii")
    h = h.lower().replace("-", " ").replace("_", " ")
    h = re.sub(r"[^a-z0-9 ]+", " ", h)
    return re.sub(r"\s+", " ", h).strip()


_SYN_INDEX = {normalize_header(s): canon for canon, syns in SYNONYMS.items() for s in syns}


def map_columns(columns: list[str]) -> dict[str, str]:
    """Zwraca {oryginalna_kolumna: kanoniczna}. Dokładne dopasowanie ma pierwszeństwo nad częściowym."""
    out: dict[str, str] = {}
    used: set[str] = set()
    norm = {c: normalize_header(c) for c in columns}
    for c, n in norm.items():
        if n in _SYN_INDEX and _SYN_INDEX[n] not in used:
            out[c] = _SYN_INDEX[n]
            used.add(_SYN_INDEX[n])
    for c, n in norm.items():
        if c in out:
            continue
        for syn, canon in sorted(_SYN_INDEX.items(), key=lambda kv: -len(kv[0])):
            if canon in used:
                continue
            if n.startswith(syn) or (len(syn) > 8 and syn in n):
                out[c] = canon
                used.add(canon)
                break
    return out


def parse_number(v) -> float | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = str(v).strip()
    if s in ("", "--", "—", "-", "nan", "None"):
        return None
    neg = s.startswith("-")
    s = re.sub(r"[^\d,.\-]", "", s.replace(" ", "").replace(" ", ""))
    if s.count(",") and s.count("."):
        # 1,234.56 (EN) vs 1.234,56 (PL): ostatni separator to dziesiętny
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif s.count(","):
        parts = s.split(",")
        s = s.replace(",", "") if (len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 3 and False)) else s.replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        x = float(s)
    except ValueError:
        return None
    return -abs(x) if neg else x


def parse_date(v) -> dt.date | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y%m%d", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d", "%d-%m-%Y"):
        try:
            return dt.datetime.strptime(s[:10] if fmt != "%Y%m%d" else s[:8], fmt).date()
        except ValueError:
            continue
    try:
        return pd.to_datetime(s).date()
    except Exception:
        return None


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1250", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_export(raw: bytes, source: str) -> tuple[pd.DataFrame, list[str]]:
    """Znajduje wiersz nagłówka (pomija komentarze '#' i wiersze tytułowe eksportu), czyta tabelę."""
    text = _decode(raw)
    lines = text.splitlines()
    warnings: list[str] = []
    required = REQUIRED[source]
    header_idx = None
    sep = ","
    for i, line in enumerate(lines[:30]):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        for cand in ("\t", ";", ","):
            cols = [c.strip().strip('"') for c in line.split(cand)]
            if len(cols) < 2:
                continue
            mapped = set(map_columns(cols).values())
            if all(r in mapped for r in required):
                header_idx, sep = i, cand
                break
        if header_idx is not None:
            break
    if header_idx is None:
        raise ValueError(
            f"Nie znaleziono nagłówka z wymaganymi kolumnami {required} dla źródła {source}. "
            "Sprawdź, czy to właściwy raport i czy zawiera kolumnę daty (segment Dzień / Data).")
    body = "\n".join(lines[header_idx:])
    df = pd.read_csv(io.StringIO(body), sep=sep, dtype=str, keep_default_na=False, engine="python")
    df.columns = [str(c).strip() for c in df.columns]
    # wiersze podsumowań
    first = df.iloc[:, 0].map(lambda x: normalize_header(x)) if len(df) else pd.Series(dtype=str)
    mask_total = first.map(lambda x: any(x.startswith(p) for p in TOTAL_ROW_PREFIXES))
    if mask_total.any():
        warnings.append(f"Pominięto {int(mask_total.sum())} wierszy podsumowania")
        df = df[~mask_total]
    return df.reset_index(drop=True), warnings


def to_canonical(df: pd.DataFrame, source: str) -> tuple[pd.DataFrame, dict[str, str], list[str]]:
    mapping = map_columns(list(df.columns))
    warnings: list[str] = []
    out = pd.DataFrame({canon: df[orig] for orig, canon in mapping.items()})
    for r in REQUIRED[source]:
        if r not in out.columns:
            raise ValueError(f"Brak wymaganej kolumny: {r}")
    out["date"] = out["date"].map(parse_date)
    bad = out["date"].isna()
    if bad.any():
        warnings.append(f"Pominięto {int(bad.sum())} wierszy bez poprawnej daty")
        out = out[~bad]
    for c in NUMERIC:
        if c in out.columns:
            vals = out[c].map(parse_number)
            if c in PERCENT:
                vals = vals.map(lambda x: None if x is None else (x / 100.0 if x > 1.0 else x))
            if c in INT:
                vals = vals.map(lambda x: None if x is None else int(round(x)))
            out[c] = vals
    if "is_keyword" in out.columns:
        out["is_keyword"] = out["is_keyword"].map(lambda x: normalize_header(x) in ("dodano", "added", "tak", "yes", "true"))
    for c in out.columns:
        if c not in NUMERIC and c not in ("date", "is_keyword"):
            out[c] = out[c].map(lambda x: str(x).strip() if x is not None else None)
    if "campaign_id" in out.columns:
        out["campaign_id"] = out["campaign_id"].map(lambda x: re.sub(r"\.0$", "", x or ""))
    for idc in ("ad_group_id", "keyword_id", "item_id"):
        if idc in out.columns:
            out[idc] = out[idc].map(lambda x: re.sub(r"\.0$", "", x or ""))
    if source == "ads_keywords" and "keyword_id" not in out.columns:
        out["keyword_id"] = (out["ad_group_id"] + "|" + out["keyword"] + "|" + out.get("match_type", "")).map(
            lambda s: hashlib.sha1(s.encode()).hexdigest()[:16])
    if "ad_strength" in out.columns:
        out["ad_strength"] = out["ad_strength"].map(_norm_strength)
    if "device" in out.columns:
        out["device"] = out["device"].map(lambda x: (x or "").lower())
    out, merged = dedupe_to_key(out, source)
    if merged:
        warnings.append("Zagregowano zduplikowane wiersze do klucza źródła")
    return out.reset_index(drop=True), mapping, warnings


def dedupe_to_key(out: pd.DataFrame, source: str) -> tuple[pd.DataFrame, bool]:
    """Agregacja duplikatów do klucza źródła (np. produkt w kilku grupach reklam tego samego dnia)."""
    key = [c for c in _key_columns(source) if c in out.columns]
    if not key or not out.duplicated(key).any():
        return out, False
    sum_cols = [c for c in out.columns if c in NUMERIC and c not in PERCENT and c not in key]
    first_cols = [c for c in out.columns if c not in key and c not in sum_cols]
    agg = {**{c: "sum" for c in sum_cols}, **{c: "first" for c in first_cols}}
    return out.groupby(key, as_index=False, dropna=False).agg(agg), True


def _norm_strength(x: str | None) -> str | None:
    if not x:
        return None
    n = normalize_header(x)
    for k, v in (("slab", "POOR"), ("poor", "POOR"), ("sredn", "AVERAGE"), ("average", "AVERAGE"),
                 ("dobr", "GOOD"), ("good", "GOOD"), ("doskon", "EXCELLENT"), ("excellent", "EXCELLENT")):
        if n.startswith(k):
            return v
    return x.upper()


def _key_columns(source: str) -> list[str]:
    return {
        "ads_campaign": ["date", "campaign_id"],
        "ads_adgroup": ["date", "ad_group_id"],
        "ads_search_terms": ["date", "campaign_id", "ad_group_id", "search_term"],
        "ads_keywords": ["date", "ad_group_id", "keyword_id"],
        "ads_products": ["date", "campaign_id", "item_id"],
        "ads_asset_groups": ["date", "asset_group_id"],
        "ads_changes": ["date", "change_id"],
        "ga4_campaign": ["date", "campaign_id"],
        "ga4_landing": ["date", "campaign_id", "landing_page"],
        "ga4_device": ["date", "campaign_id", "device"],
    }[source]


# ---------------------------------------------------------------- zapis

def replace_rows(db: Session, df: pd.DataFrame, source: str, account: str, filename: str,
                 warnings: list[str] | None = None, user_id: str | None = None) -> ImportResult:
    """Zapis ramki kanonicznej: wiersze źródła dla dat z ramki są zastępowane (idempotentnie)."""
    model = SOURCES[source]
    model_cols = {c.name for c in model.__table__.columns}
    res = ImportResult(source=source, account=account, warnings=list(warnings or []))
    if df.empty or "date" not in df.columns:
        res.warnings.append("Brak wierszy z danymi")
        return res
    df, merged = dedupe_to_key(df, source)   # API też potrafi zwrócić ten sam klucz kilka razy
    if merged:
        res.warnings.append("Zagregowano zduplikowane wiersze do klucza źródła")
    dates = sorted(set(df["date"]))
    batch = ImportBatch(account=account, source=source, filename=filename, rows=len(df),
                        date_min=dates[0], date_max=dates[-1], warnings=res.warnings, user_id=user_id)
    db.add(batch)
    db.flush()
    db.execute(delete(model).where(model.account == account, model.date.in_(dates)))
    cols = [c for c in df.columns if c in model_cols]
    total = 0
    for start in range(0, len(df), 50_000):   # paczkami — przy milionach wierszy nie trzymamy wszystkiego naraz
        chunk = df.iloc[start:start + 50_000][cols]
        records = []
        for row in chunk.to_dict(orient="records"):
            rec = {k: (None if (isinstance(v, float) and pd.isna(v)) else v) for k, v in row.items()}
            rec["account"] = account
            rec["batch_id"] = batch.id
            records.append(rec)
        db.bulk_insert_mappings(model, records)
        total += len(records)
    db.commit()
    res.rows, res.date_min, res.date_max, res.batch_id = total, dates[0], dates[-1], batch.id
    return res


def import_csv(db: Session, raw: bytes, source: str, account: str, filename: str,
               user_id: str | None = None) -> ImportResult:
    if source not in SOURCES:
        raise ValueError(f"Nieznane źródło: {source}")
    df, w1 = read_export(raw, source)
    df, mapping, w2 = to_canonical(df, source)
    res = replace_rows(db, df, source, account, filename, w1 + w2, user_id)
    res.columns_mapped = mapping
    return res
