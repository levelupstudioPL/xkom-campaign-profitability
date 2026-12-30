"""Silnik reguł: katalog YAML → kandydaci → scoring → shortlista → karty w bazie.

Warunki reguł są ewaluowane przez pandas.query na ramkach z pipeline/metrics.py. Progi (params)
mogą być nadpisane przez lead'a w tabeli rule_overrides; same warunki zmienia się tylko w katalogu.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import logging
import math
import string
from dataclasses import dataclass, field

import pandas as pd
import yaml
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Account, Card, PipelineRun, RuleMute, RuleOverride
from ..pipeline import metrics as M

log = logging.getLogger("perfo.rules")

URGENCY = {"low": 1, "medium": 2, "high": 4, "critical": 8}
HIERARCHY_SUPPRESSES = {"TRK": {"KOSZT", "STRAT"}, "LAND": {"KOSZT"}}

FRAME_BUILDERS = {
    "account": M.account_frame,
    "campaign": M.campaign_frame,
    "adgroup": M.adgroup_frame,
    "landing": M.landing_frame,
    "device": M.device_frame,
    "search_term": M.search_term_frame,
    "keyword": M.keyword_frame,
    "product": M.product_frame,
    "asset_group": M.asset_group_frame,
}
OBJECT_ID = {
    "account": ("account", "account"),
    "campaign": ("campaign_id", "campaign_name"),
    "adgroup": ("ad_group_id", "ad_group_name"),
    "landing": ("landing_key", "landing_page"),
    "device": ("campaign_id", "campaign_name"),
    "search_term": ("search_term", "search_term"),
    "keyword": ("keyword_id", "keyword"),
    "product": ("item_id", "product_title"),
    "asset_group": ("asset_group_id", "asset_group_name"),
}


# ---------------------------------------------------------------- formatowanie

class _Fmt(string.Formatter):
    def format_field(self, value, spec):
        if value is None or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
            return "—"
        if spec == "pln":
            return f"{float(value):,.0f} zł".replace(",", " ")
        if spec == "pct":
            v = float(value) * 100
            return (f"{v:.1f}%" if abs(v) < 10 else f"{v:.0f}%").replace(".", ",")
        if spec == "int":
            return f"{int(round(float(value))):,}".replace(",", " ")
        if spec == "n1":
            return f"{float(value):.1f}".replace(".", ",")
        if spec == "n2":
            return f"{float(value):.2f}".replace(".", ",")
        return super().format_field(value, spec)

    def get_value(self, key, args, kwargs):
        if isinstance(key, str):
            return kwargs.get(key, "—")
        return super().get_value(key, args, kwargs)


_fmt = _Fmt()


def fmt(template: str, row: dict) -> str:
    try:
        return _fmt.vformat(template, (), row)
    except Exception as e:  # szablon nie może wywrócić całego przeliczenia
        log.warning("Błąd szablonu %r: %s", template, e)
        return template


def fmt_value(value, unit: str) -> str:
    return _fmt.format_field(value, unit) if unit in ("pln", "pct", "int", "n1", "n2") else ("—" if value is None else str(value))


# ---------------------------------------------------------------- katalog

@dataclass
class Rule:
    id: str
    name: str
    category: str
    level: str
    window_days: int
    severity: str
    enabled: bool
    condition: str
    value: str
    title: str
    summary: str
    evidence: list[dict]
    action: dict
    cooldown_days: int
    verify_after_days: int
    verify: dict
    params: dict = field(default_factory=dict)
    min_sample: dict = field(default_factory=dict)
    derived: dict = field(default_factory=dict)
    group_by: str | None = None
    group_title: str | None = None
    note: str | None = None

    @property
    def urgency(self) -> int:
        return URGENCY.get(self.severity, 1)


def load_catalog(path=None) -> list[Rule]:
    path = path or settings.rules_catalog
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rules = []
    for r in raw.get("rules", []):
        rules.append(Rule(
            id=r["id"], name=r["name"], category=r["category"], level=r["level"],
            window_days=int(r.get("window_days", 7)), severity=r.get("severity", "medium"),
            enabled=bool(r.get("enabled", True)), condition=r.get("condition", "False"),
            value=str(r.get("value", "0")), title=r.get("title", r["name"]), summary=r.get("summary", ""),
            evidence=r.get("evidence") or [], action=r.get("action") or {},
            cooldown_days=int(r.get("cooldown_days", 7)), verify_after_days=int(r.get("verify_after_days", 7)),
            verify=r.get("verify") or {}, params=dict(r.get("params") or {}), min_sample=dict(r.get("min_sample") or {}),
            derived=dict(r.get("derived") or {}), group_by=r.get("group_by"), group_title=r.get("group_title"),
            note=r.get("note")))
    return rules


def effective_rules(db: Session, account: str, catalog: list[Rule] | None = None) -> list[Rule]:
    """Katalog z nadpisaniami lead'a (konto-specyficzne > '*' > katalog)."""
    catalog = catalog or load_catalog()
    overrides = db.execute(select(RuleOverride).where(RuleOverride.account.in_(["*", account]))).scalars().all()
    by_rule: dict[str, list[RuleOverride]] = {}
    for o in overrides:
        by_rule.setdefault(o.rule_id, []).append(o)
    out = []
    for r in catalog:
        rr = Rule(**{**r.__dict__})
        rr.params = dict(r.params)
        for o in sorted(by_rule.get(r.id, []), key=lambda o: 0 if o.account == "*" else 1):
            rr.enabled = rr.enabled and o.enabled if o.account == "*" else o.enabled
            for k, v in (o.params or {}).items():
                if k in rr.params:
                    rr.params[k] = v
        out.append(rr)
    return out


# ---------------------------------------------------------------- kandydaci

@dataclass
class Candidate:
    rule: Rule
    object_id: str
    object_name: str
    campaign_id: str | None
    campaign_name: str | None
    row: dict
    value: float
    confidence: float
    members: list[dict] = field(default_factory=list)   # dla reguł grupowanych

    @property
    def fingerprint(self) -> str:
        return hashlib.sha1(f"{self.row.get('account')}|{self.rule.id}|{self.object_id}".encode()).hexdigest()


def _confidence(rule: Rule, row: dict) -> float:
    clicks = float(row.get("clicks_w") or row.get("clicks_28") or row.get("sessions_w") or 0)
    base_p = float(row.get("purchases_b14") or row.get("purchases_w") or row.get("conversions_w") or 0)
    c = 1.0
    if clicks < 500 or base_p < 10:
        c = 0.6
    if clicks >= 500 and base_p >= 10:
        c = 1.0
    gap = row.get("conv_gap_w")
    if gap is not None and isinstance(gap, (int, float)) and not math.isnan(gap) and abs(gap) > 0.3 and rule.category != "TRK":
        c = min(c, 0.3)
    return c


def _clean_row(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            out[k] = None
        elif hasattr(v, "item"):
            out[k] = v.item()
        else:
            out[k] = v
    return out


def evaluate_rule(rule: Rule, frames: dict[str, pd.DataFrame]) -> list[Candidate]:
    df = frames.get(rule.level)
    if df is None or df.empty or not rule.enabled:
        return []
    df = df.copy()
    for k, expr in rule.derived.items():
        try:
            df[k] = df.eval(expr)
        except Exception as e:
            log.warning("%s: derived %s: %s", rule.id, k, e)
    for col, mn in rule.min_sample.items():
        if col in df.columns:
            df = df[df[col].fillna(0) >= mn]
    try:
        hits = df.query(rule.condition, local_dict=rule.params, engine="python")
    except Exception as e:
        log.error("%s: błąd warunku %r: %s", rule.id, rule.condition, e)
        return []
    if hits.empty:
        return []
    try:
        values = hits.eval(rule.value, local_dict=rule.params) if rule.value not in ("0", "") else pd.Series(0.0, index=hits.index)
        if not isinstance(values, pd.Series):
            values = pd.Series(float(values), index=hits.index)
    except Exception as e:
        log.error("%s: błąd formuły wartości %r: %s", rule.id, rule.value, e)
        values = pd.Series(0.0, index=hits.index)
    id_col, name_col = OBJECT_ID[rule.level]
    cands = []
    for idx, r in hits.iterrows():
        row = _clean_row(r.to_dict())
        v = float(values.loc[idx]) if values.loc[idx] is not None and not pd.isna(values.loc[idx]) else 0.0
        cands.append(Candidate(
            rule=rule, object_id=str(row.get(id_col) or ""), object_name=str(row.get(name_col) or row.get(id_col) or ""),
            campaign_id=str(row["campaign_id"]) if row.get("campaign_id") is not None else None,
            campaign_name=row.get("campaign_name"), row=row, value=max(v, 0.0), confidence=_confidence(rule, row)))
    if rule.group_by:
        cands = _group(rule, cands)
    return cands


def _group(rule: Rule, cands: list[Candidate]) -> list[Candidate]:
    groups: dict[str, list[Candidate]] = {}
    for c in cands:
        key = str(c.row.get(rule.group_by) or "") if rule.group_by != "account" else "account"
        groups.setdefault(key, []).append(c)
    out = []
    for key, members in groups.items():
        members.sort(key=lambda c: -c.value)
        head = members[0]
        total = sum(c.value for c in members)
        row = dict(head.row)
        row.update({"n": len(members), "value_total": total})
        out.append(Candidate(
            rule=rule, object_id=f"group:{key}", object_name=head.campaign_name or key if rule.group_by != "account" else "konto",
            campaign_id=head.campaign_id if rule.group_by != "account" else None,
            campaign_name=head.campaign_name if rule.group_by != "account" else None,
            row=row, value=total, confidence=max(c.confidence for c in members),
            members=[{"object_id": c.object_id, "object_name": c.object_name, "value": c.value, "row": c.row} for c in members[:25]]))
    return out


# ---------------------------------------------------------------- budowa karty

def _deep_link(acc: Account, rule: Rule, c: Candidate) -> str | None:
    cid = (acc.customer_id or "").replace("-", "")
    if not cid:
        return None
    base = "https://ads.google.com/aw"
    kind = rule.action.get("deep_link", "campaign")
    camp = c.campaign_id or ""
    if kind == "account":
        return f"{base}/overview?__c={cid}"
    if kind == "campaign":
        return f"{base}/campaigns?__c={cid}&campaignId={camp}"
    if kind == "adgroup":
        return f"{base}/adgroups?__c={cid}&campaignId={camp}&adGroupId={c.object_id}"
    if kind == "search_terms":
        return f"{base}/keywords/searchterms?__c={cid}&campaignId={camp}"
    if kind == "keywords":
        return f"{base}/keywords?__c={cid}&campaignId={camp}"
    if kind == "products":
        return f"{base}/products?__c={cid}&campaignId={camp}"
    if kind == "asset_group":
        return f"{base}/assetgroups?__c={cid}&campaignId={camp}"
    if kind == "change_history":
        return f"{base}/changehistory?__c={cid}&campaignId={camp}"
    if kind == "landing":
        return f"{base}/landingpages?__c={cid}&campaignId={camp}"
    return f"{base}/overview?__c={cid}"


def build_card(acc: Account, c: Candidate, run_date: dt.date, novelty: float, related: list[dict]) -> Card:
    rule = c.rule
    row = c.row
    if c.members:
        title = fmt(rule.group_title or rule.title, row)
        lines = [f"• {fmt(rule.title, m['row'])}" for m in c.members[:8]]
        summary = fmt(rule.summary, row) if len(c.members) == 1 else "\n".join(lines)
        copy_items = []
        for m in c.members:
            for col in rule.action.get("copy_items", []):
                v = m["row"].get(col)
                if v:
                    copy_items.append(str(v))
        evidence = [{"label": m["object_name"], "value": fmt_value(m["value"], "pln") + "/dzień",
                     "baseline": None, "source": rule.evidence[0]["source"] if rule.evidence else ""} for m in c.members[:10]]
    else:
        title = fmt(rule.title, row)
        summary = fmt(rule.summary, row)
        copy_items = [str(row[col]) for col in rule.action.get("copy_items", []) if row.get(col)]
        evidence = []
        for ev in rule.evidence:
            val = row.get(ev["col"])
            base = row.get(ev["baseline"]) if ev.get("baseline") else None
            evidence.append({"label": ev["label"], "value": fmt_value(val, ev.get("unit", "")),
                             "raw": val if isinstance(val, (int, float)) else None,
                             "baseline": fmt_value(base, ev.get("unit", "")) if base is not None else None,
                             "source": ev.get("source", "")})
    steps = [fmt(s, row) for s in rule.action.get("steps", [])]
    score = c.value * c.confidence * rule.urgency * novelty
    verify_metric = rule.verify.get("metric")
    before = row.get(verify_metric) if verify_metric else None
    return Card(
        run_date=run_date, account=acc.key, rule_id=rule.id, category=rule.category, severity=rule.severity,
        object_level=rule.level, object_id=c.object_id, object_name=c.object_name[:255],
        campaign_id=c.campaign_id, campaign_name=c.campaign_name, fingerprint=c.fingerprint,
        title=title[:255], summary=summary, evidence=evidence,
        action={"steps": steps, "deep_link": _deep_link(acc, rule, c), "copy_items": copy_items,
                "llm_suggest": rule.action.get("llm_suggest"),
                "verify": {"metric": verify_metric, "direction": rule.verify.get("direction"),
                           "before": before if isinstance(before, (int, float)) else None,
                           "after_days": rule.verify_after_days}},
        related=related, value_pln=round(c.value, 2), confidence=c.confidence, urgency=rule.urgency,
        novelty=novelty, score=round(score, 2), status="open")


# ---------------------------------------------------------------- przebieg

def import_summary(db: Session, account: str) -> dict:
    """Ostatni import każdego źródła — zapisywany z przebiegiem, żeby aplikacja pokazywała świeżość danych z chmury."""
    from ..models import ImportBatch
    out: dict = {}
    for b in db.scalars(select(ImportBatch).where(ImportBatch.account == account).order_by(ImportBatch.imported_at)):
        at = b.imported_at if b.imported_at.tzinfo else b.imported_at.replace(tzinfo=dt.UTC)
        out[b.source] = {"date_max": b.date_max.isoformat() if b.date_max else None, "imported_at": at.isoformat(), "rows": b.rows}
    return out


def run_account(db: Session, acc: Account, run_date: dt.date, catalog: list[Rule] | None = None,
                dry_run: bool = False) -> PipelineRun:
    run = PipelineRun(run_date=run_date, account=acc.key, log=[], data_quality={})
    if not dry_run:
        db.add(run)
        db.flush()
    rules = effective_rules(db, acc.key, catalog)
    frames_raw = M.load_frames(db, acc, run_date)
    quality = {"ads_rows": int(len(frames_raw.ads_campaign)), "ga4_rows": int(len(frames_raw.ga4_campaign)),
               "has_ads_for_run_date": bool((frames_raw.ads_campaign["date"] == run_date).any()) if frames_raw.has_ads else False,
               "has_ga4_for_run_date": bool((frames_raw.ga4_campaign["date"] == run_date).any()) if frames_raw.has_ga4 else False}
    # sumy dnia razem z przebiegiem: przy wspólnej bazie stanu aplikacja nie musi mieć u siebie surowych danych
    ads_day = frames_raw.ads_campaign[frames_raw.ads_campaign["date"] == run_date] if frames_raw.has_ads else None
    ga_day = frames_raw.ga4_campaign[frames_raw.ga4_campaign["date"] == run_date] if frames_raw.has_ga4 else None
    quality["day"] = {"cost": float(ads_day["cost"].sum()) if ads_day is not None else 0.0,
                      "revenue": float(ga_day["revenue"].sum()) if ga_day is not None else 0.0,
                      "purchases": int(ga_day["purchases"].sum()) if ga_day is not None else 0}
    quality["sources"] = import_summary(db, acc.key)
    run.data_quality = quality
    if not frames_raw.has_ads:
        run.status, run.log = "blocked", ["Brak danych Google Ads dla konta — lista nie została opublikowana."]
        run.finished_at = dt.datetime.now(dt.UTC)
        if not dry_run:
            db.commit()
        return run
    if not quality["has_ads_for_run_date"]:
        run.log = run.log + [f"Uwaga: brak danych Ads za {run_date}; reguły liczone na ostatnich dostępnych dniach."]

    frames: dict[str, pd.DataFrame] = {}
    for level, builder in FRAME_BUILDERS.items():
        try:
            frames[level] = builder(frames_raw)
        except Exception as e:
            log.exception("Ramka %s: %s", level, e)
            frames[level] = pd.DataFrame()
            run.log = run.log + [f"Błąd budowy ramki {level}: {e}"]

    candidates: list[Candidate] = []
    for rule in rules:
        if not rule.enabled:
            continue
        try:
            candidates.extend(evaluate_rule(rule, frames))
        except Exception as e:
            log.exception("Reguła %s: %s", rule.id, e)
            run.log = run.log + [f"Błąd reguły {rule.id}: {e}"]
    run.candidates = len(candidates)

    # novelty / wyciszenia
    mutes = {m.fingerprint: m for m in db.execute(select(RuleMute)).scalars().all()}
    prev = db.execute(select(Card).where(Card.account == acc.key, Card.run_date < run_date)
                      .order_by(Card.run_date.desc())).scalars().all()
    prev_by_fp: dict[str, Card] = {}
    for p in prev:
        prev_by_fp.setdefault(p.fingerprint, p)

    # ponowne przeliczenie tego samego dnia: karty już obsłużone przez człowieka zostają i nie wracają jako nowe
    handled_today = set(db.execute(select(Card.fingerprint).where(
        Card.account == acc.key, Card.run_date == run_date, Card.status.in_(["done", "snoozed", "dismissed"]))).scalars())

    scored: list[tuple[float, Candidate, float]] = []
    for c in candidates:
        fp = c.fingerprint
        novelty = 1.0
        if fp in handled_today:
            continue
        m = mutes.get(fp)
        if m and (m.until is None or m.until >= run_date):
            continue
        p = prev_by_fp.get(fp)
        if p is not None:
            if p.status == "snoozed":
                if p.snooze_until and p.snooze_until > run_date:
                    continue
                novelty = 0.5
            elif p.status == "done":
                novelty = 0.25
            elif p.status == "dismissed":
                novelty = 0.5     # wyciszenie po odrzuceniu już minęło (sprawdzone wyżej) — karta może wrócić
        score = c.value * c.confidence * c.rule.urgency * novelty
        scored.append((score, c, novelty))
    scored.sort(key=lambda t: -t[0])

    # hierarchia przyczyn: TRK/LAND dla kampanii wycisza KOSZT/STRAT tej kampanii
    suppressed_campaigns: dict[str, set[str]] = {}
    for _, c, _ in scored:
        if c.rule.category in HIERARCHY_SUPPRESSES and c.campaign_id:
            suppressed_campaigns.setdefault(c.campaign_id, set()).update(HIERARCHY_SUPPRESSES[c.rule.category])

    # deduplikacja per obiekt + limit per kategoria + shortlista
    seen_objects: dict[str, Card] = {}
    per_cat: dict[str, int] = {}
    cards: list[Card] = []
    for _score, c, novelty in scored:
        if c.campaign_id and c.rule.category in suppressed_campaigns.get(c.campaign_id, set()):
            continue
        okey = f"{c.rule.level}|{c.object_id}"
        if c.members:   # karty zbiorcze różnych reguł w jednej kampanii dotyczą różnych produktów/haseł
            okey += f"|{c.rule.id}"
        if okey in seen_objects:
            seen_objects[okey].related = seen_objects[okey].related + [
                {"rule_id": c.rule.id, "title": fmt(c.rule.group_title if c.members else c.rule.title, c.row), "value_pln": round(c.value, 2)}]
            continue
        card = build_card(acc, c, run_date, novelty, [])
        seen_objects[okey] = card
        cards.append(card)

    shortlisted = 0
    for card in cards:  # już posortowane malejąco wg score
        cat_n = per_cat.get(card.category, 0)
        if card.severity == "critical":
            card.on_shortlist = True
        elif shortlisted < settings.shortlist_limit and cat_n < settings.per_category_limit:
            card.on_shortlist = True
        else:
            card.on_shortlist = False
        if card.on_shortlist:
            shortlisted += 1
            per_cat[card.category] = cat_n + 1

    run.cards_created = len(cards)
    run.status = "ok"
    run.finished_at = dt.datetime.now(dt.UTC)
    run.log = run.log + [f"Kandydatów: {len(candidates)}, kart: {len(cards)}, na liście: {shortlisted}"]
    if dry_run:
        run.log = run.log + ["DRY RUN — nic nie zapisano"]
        run._cards = cards  # type: ignore[attr-defined]
        return run
    # poprzednie otwarte karty tego konta wygasają (nowa lista dnia)
    db.execute(update(Card).where(Card.account == acc.key, Card.run_date < run_date, Card.status == "open")
               .values(status="expired"))
    # lista z wcześniejszego przeliczenia tego samego dnia jest zastępowana, nie dublowana
    db.execute(delete(Card).where(Card.account == acc.key, Card.run_date == run_date, Card.status.in_(["open", "expired"])))
    for card in cards:
        db.add(card)
    db.commit()
    return run


# ---------------------------------------------------------------- weryfikacja po N dniach

CONTROL_MIN_OBJECTS = 5


def _metric_map(df: pd.DataFrame, id_col: str, metric: str) -> dict[str, float]:
    if df is None or df.empty or id_col not in df.columns or metric not in df.columns:
        return {}
    out = {}
    for k, v in zip(df[id_col].astype(str), pd.to_numeric(df[metric], errors="coerce"), strict=True):
        if v is not None and not pd.isna(v) and math.isfinite(v):
            out[k] = float(v)
    return out


def _control_ratio(before: dict[str, float], after: dict[str, float], exclude: set[str]) -> tuple[float | None, int]:
    """P2-4: mediana zmiany metryki (po / przed) dla porównywalnych obiektów, których nikt nie ruszał.
    Usuwa wpływ sezonowości (grudzień!) i zmian w całym koncie z oceny pojedynczej poprawki."""
    ratios = [after[k] / before[k] for k in before.keys() & after.keys()
              if k not in exclude and before[k] > 0 and after[k] >= 0]
    if len(ratios) < CONTROL_MIN_OBJECTS:
        return None, len(ratios)
    ratios.sort()
    mid = len(ratios) // 2
    med = ratios[mid] if len(ratios) % 2 else (ratios[mid - 1] + ratios[mid]) / 2
    return (med if med > 0 else None), len(ratios)


def _changes_for(db: Session, card: Card, since: dt.date, until: dt.date) -> dict | None:
    """P1-3: czy w Google Ads była zmiana w kampanii/grupie karty od oznaczenia „Zrobione”."""
    from ..models import AdsChangeEvent
    if not card.campaign_id:
        return None
    q = select(AdsChangeEvent).where(AdsChangeEvent.account == card.account, AdsChangeEvent.date >= since,
                                     AdsChangeEvent.date <= until, AdsChangeEvent.campaign_id == card.campaign_id)
    if card.object_level == "adgroup" and not card.object_id.startswith("group:"):
        q = q.where((AdsChangeEvent.ad_group_id == card.object_id) | (AdsChangeEvent.ad_group_id.is_(None)))
    rows = db.execute(q.order_by(AdsChangeEvent.changed_at)).scalars().all()
    rows = [r for r in rows if (r.client_type or "OTHER") in M._HUMAN_CLIENTS]
    if not rows:
        return {"found": False}
    return {"found": True, "count": len(rows), "first_at": rows[0].changed_at,
            "users": sorted({r.user_email for r in rows if r.user_email})[:5],
            "fields": sorted({f.strip() for r in rows for f in (r.changed_fields or "").split(",") if f.strip()})[:10]}


def verify_due(db: Session, today: dt.date) -> int:
    """Dla kart 'done' z verify_due <= today: metryka po vs przed, skorygowana o grupę kontrolną (P2-4),
    plus informacja, czy w Ads faktycznie zrobiono zmianę (P1-3)."""
    due = db.execute(select(Card).where(Card.status == "done", Card.verify_due.is_not(None),
                                        Card.verify_due <= today, Card.verify_result.is_(None))).scalars().all()
    if not due:
        return 0
    catalog = {r.id: r for r in load_catalog()}
    cache: dict[tuple[str, str, dt.date], pd.DataFrame] = {}

    def frame(acc: Account, level: str, d: dt.date) -> pd.DataFrame:
        key = (acc.key, level, d)
        if key not in cache:
            raw = M.load_frames(db, acc, d)
            cache[key] = FRAME_BUILDERS[level](raw) if raw.has_ads else pd.DataFrame()
        return cache[key]

    n = 0
    for card in due:
        rule = catalog.get(card.rule_id)
        acc = db.get(Account, card.account)
        v = (card.action or {}).get("verify") or {}
        metric, direction, before = v.get("metric"), v.get("direction"), v.get("before")
        if not rule or not acc or not metric:
            card.verify_result = {"status": "skipped", "reason": "brak metryki weryfikacji"}
            n += 1
            continue
        id_col, _ = OBJECT_ID[rule.level]
        df_after = frame(acc, rule.level, today)
        if df_after.empty and card.verify_due and (today - card.verify_due).days < 14:
            continue    # ten komputer nie ma surowych danych — oceni to przebieg, który je ma
        after_map = _metric_map(df_after, id_col, metric)
        after = None if card.object_id.startswith("group:") else after_map.get(card.object_id)
        done_on = (card.status_at.date() if card.status_at else card.run_date)
        change = _changes_for(db, card, done_on, today)
        if after is None or before is None:
            card.verify_result = {"status": "no_data", "metric": metric, "before": before, "after": after,
                                  "checked_on": today.isoformat(), "change": change}
            n += 1
            continue
        # grupa kontrolna: te same obiekty w dniu karty i dziś, bez obiektów z kartami „Zrobione” w tym czasie
        touched = {str(x) for x in db.execute(select(Card.object_id).where(
            Card.account == acc.key, Card.object_level == rule.level, Card.status == "done",
            Card.run_date >= card.run_date - dt.timedelta(days=7), Card.run_date <= today)).scalars().all()}
        touched.add(card.object_id)
        before_map = _metric_map(frame(acc, rule.level, card.run_date), id_col, metric)
        ratio, n_ctrl = _control_ratio(before_map, after_map, touched)
        adjusted = after / ratio if ratio else after
        if direction == "up":
            improved, worse = adjusted > before * 1.05, adjusted < before * 0.95
        elif direction == "down":
            improved, worse = adjusted < before * 0.95, adjusted > before * 1.05
        elif direction == "down_abs":
            improved, worse = abs(adjusted) < abs(before) * 0.95, abs(adjusted) > abs(before) * 1.05
        else:
            improved, worse = adjusted != before, False
        status = "improved" if improved else ("worse" if worse else "no_change")
        card.verify_result = {
            "status": status, "metric": metric, "before": before, "after": after,
            "control": {"ratio": round(ratio, 3), "objects": n_ctrl, "adjusted_after": round(adjusted, 4)} if ratio
            else {"ratio": None, "objects": n_ctrl, "note": "za mało porównywalnych obiektów — ocena bez korekty"},
            "change": change, "checked_on": today.isoformat(),
            "recovered_pln_per_day": round(card.value_pln, 2) if improved else 0.0}
        n += 1
    db.commit()
    return n
