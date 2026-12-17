"""P1-6: poranny skrót dla leada + raport mailowy.

Liczby i lista kart pochodzą zawsze z bazy (szablon). Claude — jeśli jest klucz API — dopisuje na górze krótkie
podsumowanie słowami: co najważniejsze, co się zmieniło od wczoraj, co zrobił zespół. Model dostaje wyłącznie
zagregowane liczby i tytuły kart (bez danych osobowych; nazwiska z kart zastępujemy liczbą osób).
"""
from __future__ import annotations

import datetime as dt
import html
import json
import logging
import smtplib
import ssl
from email.message import EmailMessage

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import llm
from .config import settings
from .models import Account, AdsCampaignDaily, Card, DailyBrief, DailyCycle, Ga4CampaignDaily, MailRecipient, User

log = logging.getLogger("perfo.brief")

SEV = {"critical": "krytyczne", "high": "wysokie", "medium": "średnie", "low": "niskie"}
STATUS = {"done": "zrobione", "snoozed": "odłożone", "dismissed": "nie dotyczy"}

BRIEF_SYSTEM = """Piszesz poranny skrót dla leada zespołu performance (Google Ads) w x-kom i Neonecie.
Masz zagregowane dane z systemu reguł w JSON. Napisz po polsku, rzeczowo, bez wstępów i bez powitań:
- dla każdego konta 2-3 zdania: najważniejsza sprawa dnia (najwyższa wartość lub krytyczna karta), co się zmieniło w KPI od średniej z 7 dni;
- na końcu 1-2 zdania o pracy zespołu wczoraj (ile kart obsłużonych, co zadziałało w weryfikacji).
Używaj wyłącznie liczb z danych. Nie powtarzaj całej listy kart — będzie pod spodem. Maksymalnie 120 słów. Zwykły tekst, bez nagłówków markdown."""


def _num(v, d=0):
    if v is None:
        return "—"
    return f"{v:,.{d}f}".replace(",", " ").replace(".", ",")


def _kpi(db: Session, acc: str, day: dt.date) -> dict:
    def ads_sum(a, b):
        q = select(func.sum(AdsCampaignDaily.cost), func.sum(AdsCampaignDaily.conv_value)).where(
            AdsCampaignDaily.account == acc, AdsCampaignDaily.date >= a, AdsCampaignDaily.date <= b)
        return db.execute(q).one()

    def ga_rev(a, b):
        return db.scalar(select(func.sum(Ga4CampaignDaily.revenue)).where(
            Ga4CampaignDaily.account == acc, Ga4CampaignDaily.date >= a, Ga4CampaignDaily.date <= b))
    c1, v1 = ads_sum(day, day)
    c7, v7 = ads_sum(day - dt.timedelta(days=7), day - dt.timedelta(days=1))
    r1, r7 = ga_rev(day, day), ga_rev(day - dt.timedelta(days=7), day - dt.timedelta(days=1))
    rev1 = r1 if r1 else v1
    rev7 = (r7 if r7 else v7)
    cost1, cost7 = float(c1 or 0), float(c7 or 0) / 7
    rev1, rev7 = float(rev1 or 0), float(rev7 or 0) / 7

    def ch(a, b):
        return round(a / b - 1, 3) if b else None
    return {"koszt_wczoraj": round(cost1), "koszt_sr_7d": round(cost7), "koszt_zmiana": ch(cost1, cost7),
            "przychod_wczoraj": round(rev1), "przychod_sr_7d": round(rev7), "przychod_zmiana": ch(rev1, rev7),
            "roas_wczoraj": round(rev1 / cost1, 2) if cost1 else None, "roas_sr_7d": round(rev7 / cost7, 2) if cost7 else None,
            "zrodlo_przychodu": "GA4" if r1 else "Ads"}


def collect(db: Session, day: dt.date | None = None) -> dict:
    """Dane skrótu: per konto KPI + lista dnia; zespół: decyzje z ostatnich 24 h i weryfikacje."""
    day = day or (dt.date.today() - dt.timedelta(days=1))
    since = dt.datetime.now(dt.UTC) - dt.timedelta(hours=24)
    users = {u.id: u.name for u in db.execute(select(User)).scalars().all()}
    out: dict = {"date": day.isoformat(), "accounts": [], "team": {}}
    for acc in db.execute(select(Account).order_by(Account.key)).scalars().all():
        run_date = db.scalar(select(func.max(Card.run_date)).where(Card.account == acc.key))
        cards = db.execute(select(Card).where(Card.account == acc.key, Card.run_date == run_date, Card.on_shortlist)
                           .order_by(Card.score.desc())).scalars().all() if run_date else []
        if not cards and not db.scalar(select(func.count()).select_from(AdsCampaignDaily).where(AdsCampaignDaily.account == acc.key)):
            continue
        out["accounts"].append({
            "key": acc.key, "name": acc.name, "list_date": run_date.isoformat() if run_date else None,
            "kpi": _kpi(db, acc.key, day),
            "open": sum(1 for c in cards if c.status == "open"),
            "critical_open": sum(1 for c in cards if c.status == "open" and c.severity == "critical"),
            "value_open": round(sum(c.value_pln for c in cards if c.status == "open")),
            "cards": [{"id": c.id, "title": c.title, "severity": c.severity, "category": c.category,
                       "value_pln": round(c.value_pln), "campaign": c.campaign_name, "status": c.status} for c in cards[:10]],
        })
    acted = db.execute(select(Card).where(Card.status_at >= since, Card.status.in_(tuple(STATUS)))).scalars().all()
    verified = db.execute(select(Card).where(Card.verify_result.is_not(None), Card.status == "done",
                                             Card.verify_due >= day - dt.timedelta(days=1))).scalars().all()
    out["team"] = {
        "decisions_24h": {k: sum(1 for c in acted if c.status == k) for k in STATUS},
        "people_24h": len({c.status_by for c in acted if c.status_by}),
        "by_person": sorted(({"name": users.get(uid, "?"), "n": sum(1 for c in acted if c.status_by == uid)}
                             for uid in {c.status_by for c in acted if c.status_by}), key=lambda x: -x["n"]),
        "verified": {k: sum(1 for c in verified if (c.verify_result or {}).get("status") == k)
                     for k in ("improved", "no_change", "worse")},
        "recovered_pln_day": round(sum((c.verify_result or {}).get("recovered_pln_per_day") or 0 for c in verified)),
    }
    cyc = db.execute(select(DailyCycle).order_by(DailyCycle.started_at.desc()).limit(1)).scalar_one_or_none()
    out["cycle"] = {"status": cyc.status, "problems": cyc.problems[:5]} if cyc else None
    return out


def _ch(v) -> str:
    return "—" if v is None else f"{v * 100:+.0f}%"


def template_text(data: dict) -> str:
    lines = []
    for a in data["accounts"]:
        k = a["kpi"]
        lines.append(f"{a['name']}: {a['open']} otwartych kart ({a['critical_open']} krytycznych), w grze {_num(a['value_open'])} zł/dzień. "
                     f"Wczoraj koszt {_num(k['koszt_wczoraj'])} zł ({_ch(k['koszt_zmiana'])} vs śr. 7 dni), "
                     f"przychód {k['zrodlo_przychodu']} {_num(k['przychod_wczoraj'])} zł ({_ch(k['przychod_zmiana'])}), ROAS {_num(k['roas_wczoraj'], 2)}.")
    t = data["team"]
    d = t["decisions_24h"]
    lines.append(f"Zespół w 24 h: {d['done']} zrobione, {d['snoozed']} odłożone, {d['dismissed']} nie dotyczy ({t['people_24h']} os.). "
                 f"Weryfikacje: {t['verified']['improved']} poprawa, {t['verified']['no_change']} bez zmian, {t['verified']['worse']} gorzej.")
    if data.get("cycle") and data["cycle"]["status"] not in ("ok", None):
        lines.append(f"Uwaga: poranny cykl zakończył się statusem {data['cycle']['status']}: " + "; ".join(data["cycle"]["problems"][:3]))
    return "\n".join(lines)


def claude_text(data: dict) -> str | None:
    if not llm.configured():
        return None
    safe = json.loads(json.dumps(data, ensure_ascii=False, default=str))
    safe["team"].pop("by_person", None)   # bez nazwisk do modelu
    for a in safe["accounts"]:
        for c in a["cards"]:
            c.pop("id", None)
            c["title"] = llm._scrub(c["title"])
    try:
        client = llm._client()
        resp = client.messages.create(model=settings.anthropic_model or llm.DEFAULT_MODEL, max_tokens=600, system=BRIEF_SYSTEM,
                                      messages=[{"role": "user", "content": "DANE (JSON):\n" + json.dumps(safe, ensure_ascii=False)}])
        return "".join(getattr(b, "text", "") for b in resp.content).strip() or None
    except Exception:  # noqa: BLE001 — brak Claude'a nie może zatrzymać raportu
        log.exception("skrót Claude")
        return None


def generate(db: Session, day: dt.date | None = None) -> DailyBrief:
    data = collect(db, day)
    text = claude_text(data)
    b = DailyBrief(brief_date=dt.date.fromisoformat(data["date"]), source="claude" if text else "template",
                   text=text or template_text(data), data=data)
    db.add(b)
    db.commit()
    return b


# ---------------------------------------------------------------- e-mail

def smtp_configured() -> bool:
    return bool(settings.smtp_host and settings.smtp_from)


def recipients(db: Session) -> list[MailRecipient]:
    return db.execute(select(MailRecipient).where(MailRecipient.active).order_by(MailRecipient.email)).scalars().all()


def render_html(b: DailyBrief, accounts: list[str] | None = None) -> str:
    esc = html.escape
    link = settings.web_url or ""
    parts = ["<div style='font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#1a1d23;max-width:720px'>",
             f"<h2 style='margin:0 0 4px'>Perfo Daily — skrót {esc(b.brief_date.isoformat())}</h2>",
             "<p style='color:#6b7280;margin:0 0 14px'>" + ("Podsumowanie: Claude na podstawie danych z reguł" if b.source == "claude" else "Podsumowanie automatyczne") + "</p>"]
    if b.source == "claude":
        parts.append("".join(f"<p style='margin:0 0 8px'>{esc(p)}</p>" for p in b.text.split("\n") if p.strip()))
    sevc = {"critical": "#b91c1c", "high": "#c2410c", "medium": "#a16207", "low": "#4b5563"}
    for a in b.data.get("accounts", []):
        if accounts and a["key"] not in accounts:
            continue
        k = a["kpi"]
        parts.append(f"<h3 style='margin:18px 0 6px'>{esc(a['name'])}</h3>")
        parts.append(f"<p style='margin:0 0 8px;color:#374151'>Otwarte: <b>{a['open']}</b> (krytyczne: {a['critical_open']}) · w grze {_num(a['value_open'])} zł/dzień · "
                     f"wczoraj koszt {_num(k['koszt_wczoraj'])} zł, przychód {_num(k['przychod_wczoraj'])} zł, ROAS {_num(k['roas_wczoraj'], 2)}</p>")
        parts.append("<table style='border-collapse:collapse;width:100%'>")
        for c in a["cards"]:
            parts.append(f"<tr><td style='padding:6px 8px;border-top:1px solid #e5e7eb;width:90px;color:{sevc.get(c['severity'], '#4b5563')};font-size:12px'>{SEV.get(c['severity'], c['severity'])}</td>"
                         f"<td style='padding:6px 8px;border-top:1px solid #e5e7eb'>{esc(c['title'])}<div style='color:#6b7280;font-size:12px'>{esc(c['campaign'] or '')}</div></td>"
                         f"<td style='padding:6px 8px;border-top:1px solid #e5e7eb;text-align:right;white-space:nowrap'>{_num(c['value_pln'])} zł/d</td></tr>")
        parts.append("</table>")
    t = b.data.get("team", {})
    if t:
        d = t.get("decisions_24h", {})
        v = t.get("verified", {})
        parts.append(f"<h3 style='margin:18px 0 6px'>Zespół (24 h)</h3><p style='margin:0'>Zrobione {d.get('done', 0)}, odłożone {d.get('snoozed', 0)}, nie dotyczy {d.get('dismissed', 0)}. "
                     f"Weryfikacje: poprawa {v.get('improved', 0)}, bez zmian {v.get('no_change', 0)}, gorzej {v.get('worse', 0)}; odzyskano ~{_num(t.get('recovered_pln_day', 0))} zł/dzień.</p>")
    if link:
        parts.append(f"<p style='margin:18px 0 0'><a href='{esc(link)}'>Otwórz listę dnia</a></p>")
    parts.append("<p style='color:#9ca3af;font-size:11px;margin-top:22px'>Wiadomość automatyczna z Perfo Daily. Wypis: poproś administratora o usunięcie z listy.</p></div>")
    return "".join(parts)


def send(db: Session, b: DailyBrief, only: list[str] | None = None) -> dict:
    if not smtp_configured():
        raise RuntimeError("Brak ustawień SMTP (serwer i adres nadawcy)")
    recs = recipients(db)
    if only:
        recs = [r for r in recs if r.email in only] or [MailRecipient(email=e, accounts=[]) for e in only]
    if not recs:
        raise RuntimeError("Lista mailingowa jest pusta")
    sent, errors = [], []
    ctx = ssl.create_default_context()
    smtp_cls = smtplib.SMTP_SSL if settings.smtp_security == "ssl" else smtplib.SMTP
    kw = {"context": ctx} if settings.smtp_security == "ssl" else {}
    with smtp_cls(settings.smtp_host, settings.smtp_port, timeout=30, **kw) as s:
        if settings.smtp_security == "starttls":
            s.starttls(context=ctx)
        if settings.smtp_user:
            s.login(settings.smtp_user, settings.smtp_password)
        for r in recs:
            msg = EmailMessage()
            msg["Subject"] = f"Perfo Daily — skrót {b.brief_date:%d.%m.%Y}"
            msg["From"] = settings.smtp_from
            msg["To"] = r.email
            body = render_html(b, r.accounts or None)
            msg.set_content(b.text + "\n\n(Pełna wersja w HTML.)")
            msg.add_alternative(body, subtype="html")
            try:
                s.send_message(msg)
                sent.append(r.email)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{r.email}: {e}")
    if not only:
        b.sent_to, b.sent_at = sent, dt.datetime.now(dt.UTC)
        b.send_error = "; ".join(errors)[:500] or None
        db.commit()
    return {"sent": sent, "errors": errors}
