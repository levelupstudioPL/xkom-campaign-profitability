"""Podgląd web (Netlify): eksport listy dnia / statusu / historii do JSON i push do repo GitHub.

Wzorzec jak w monitoringu cen: serwer liczy lokalnie, wypycha pliki danych do repo, Netlify publikuje
statyczny front. Dane trafiają do katalogu poza `publish dir` i są serwowane przez funkcję Netlify
dopiero po zalogowaniu hasłem zespołu (web/netlify/functions/data.js).
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import logging
from typing import Any

import requests
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import __version__
from .config import settings
from .models import Account, Card, PipelineRun, User
from .rules.engine import load_catalog

log = logging.getLogger("perfo.web")

EXPORT_PATH = "web/data/export.json"   # ścieżka w repo (base dir Netlify = perfo-daily/web)
HISTORY_DAYS = 30

_CARD_FIELDS = ("id", "run_date", "account", "rule_id", "category", "severity", "object_level", "object_id",
                "object_name", "campaign_id", "campaign_name", "title", "summary", "evidence", "action", "related",
                "value_pln", "confidence", "urgency", "score", "on_shortlist", "status", "status_at", "snooze_until",
                "dismiss_reason", "comment", "verify_due", "verify_result")


def _json_default(o: Any):
    if isinstance(o, (dt.datetime, dt.date)):
        return o.isoformat()
    raise TypeError(f"nieserializowalne: {type(o)!r}")


def _card(c: Card, rule_names: dict[str, str], users: dict[str, str]) -> dict:
    d = {k: getattr(c, k) for k in _CARD_FIELDS}
    d["rule_name"] = rule_names.get(c.rule_id)
    d["status_by_name"] = users.get(c.status_by) if c.status_by else None
    return d


def build_export(db: Session) -> dict:
    """Zestaw danych dla podglądu web: wszystkie konta, lista dnia, status, historia 30 dni."""
    today = dt.date.today()
    rule_names = {r.id: r.name for r in load_catalog()}
    users = {u.id: u.name for u in db.execute(select(User)).scalars().all()}
    accounts = []
    for acc in db.execute(select(Account).order_by(Account.key)).scalars().all():
        run_date = db.scalar(select(func.max(Card.run_date)).where(Card.account == acc.key))
        run = db.execute(select(PipelineRun).where(PipelineRun.account == acc.key)
                         .order_by(PipelineRun.started_at.desc()).limit(1)).scalar_one_or_none()
        today_cards = []
        if run_date:
            today_cards = db.execute(select(Card).where(Card.account == acc.key, Card.run_date == run_date)
                                     .order_by(Card.on_shortlist.desc(), Card.score.desc())).scalars().all()
        shortlist = [c for c in today_cards if c.on_shortlist]
        since = today - dt.timedelta(days=HISTORY_DAYS)
        hist = db.execute(select(Card).where(Card.account == acc.key, Card.run_date >= since,
                                             Card.status != "expired", Card.status != "open")
                          .order_by(Card.status_at.desc().nullslast(), Card.run_date.desc())).scalars().all()
        verified = [c for c in hist if c.verify_result]
        ver = {"improved": 0, "no_change": 0, "worse": 0, "no_data": 0, "recovered_pln_per_day": 0.0}
        for c in verified:
            st = (c.verify_result or {}).get("status", "no_data")
            ver[st if st in ver else "no_data"] += 1
            ver["recovered_pln_per_day"] += (c.verify_result or {}).get("recovered_pln_per_day") or 0.0
        accounts.append({
            "key": acc.key, "name": acc.name, "currency": acc.currency,
            "target_roas": acc.target_roas, "target_cpa": acc.target_cpa,
            "run": {"date": run.run_date, "status": run.status, "finished_at": run.finished_at,
                    "cards": run.cards_created, "candidates": run.candidates} if run else None,
            "today": {
                "run_date": run_date,
                "open": sum(1 for c in shortlist if c.status == "open"),
                "done": sum(1 for c in shortlist if c.status == "done"),
                "snoozed": sum(1 for c in shortlist if c.status == "snoozed"),
                "dismissed": sum(1 for c in shortlist if c.status == "dismissed"),
                "open_critical": sum(1 for c in shortlist if c.status == "open" and c.severity == "critical"),
                "value_open": round(sum(c.value_pln for c in shortlist if c.status == "open"), 2),
                "cards": [_card(c, rule_names, users) for c in shortlist],
                "more": len(today_cards) - len(shortlist),
            },
            "history": [_card(c, rule_names, users) for c in hist],
            "verification": {**ver, "recovered_pln_per_day": round(ver["recovered_pln_per_day"], 2),
                             "pending": sum(1 for c in hist if c.status == "done" and not c.verify_result)},
        })
    return {"generated_at": dt.datetime.now(dt.UTC), "version": __version__, "history_days": HISTORY_DAYS,
            "accounts": accounts}


def export_json(db: Session) -> bytes:
    return json.dumps(build_export(db), default=_json_default, ensure_ascii=False, indent=1).encode("utf-8")


def web_configured() -> bool:
    return bool(settings.github_web_repo and settings.github_web_token)


def _require_private(s: requests.Session, repo: str, headers: dict) -> None:
    """Dane kont (kampanie, koszty, przychody) nie mogą trafić do publicznego repo — sprawdzane przed każdym zapisem."""
    r = s.get(f"https://api.github.com/repos/{repo}", headers=headers, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"GitHub: nie widzę repo {repo} ({r.status_code}) — sprawdź nazwę i token")
    if not r.json().get("private", False):
        raise RuntimeError(f"Repo {repo} jest publiczne — dane kont można wysyłać tylko do prywatnego repo")


def push_to_github(content: bytes, *, repo: str | None = None, token: str | None = None, branch: str | None = None,
                   path: str = EXPORT_PATH, session: requests.Session | None = None) -> dict:
    """PUT /repos/{repo}/contents/{path} — tworzy lub aktualizuje plik (wymaga sha przy aktualizacji)."""
    repo = repo or settings.github_web_repo
    token = token or settings.github_web_token
    branch = branch or settings.github_web_branch or "main"
    if not repo or not token:
        raise RuntimeError("Brak konfiguracji podglądu web (repo lub token)")
    s = session or requests.Session()
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": f"perfo-daily/{__version__}"}
    _require_private(s, repo, headers)
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    sha = None
    r = s.get(url, headers=headers, params={"ref": branch}, timeout=30)
    if r.status_code == 200:
        sha = r.json().get("sha")
    elif r.status_code != 404:
        raise RuntimeError(f"GitHub GET {r.status_code}: {r.text[:200]}")
    body = {"message": f"perfo web: dane {dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M} UTC",
            "content": base64.b64encode(content).decode("ascii"), "branch": branch}
    if sha:
        body["sha"] = sha
    r = s.put(url, headers=headers, json=body, timeout=60)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"GitHub PUT {r.status_code}: {r.text[:300]}")
    j = r.json()
    return {"ok": True, "path": path, "branch": branch, "sha": j.get("content", {}).get("sha"),
            "commit": j.get("commit", {}).get("sha"), "bytes": len(content), "url": j.get("content", {}).get("html_url")}


def publish(db: Session, **kw) -> dict:
    """Eksport + push; wołane po cyklu dziennym i z przycisku „Publikuj teraz”."""
    content = export_json(db)
    res = push_to_github(content, **kw)
    log.info("podgląd web opublikowany: %s (%s B)", res.get("commit"), res["bytes"])
    return res
