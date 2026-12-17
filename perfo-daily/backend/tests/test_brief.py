"""P1-6: skrót dnia (szablon bez klucza Claude), lista mailingowa, wysyłka przez SMTP (atrapa)."""
import datetime as dt

import pytest
from app.models import Account, Card, DailyBrief, MailRecipient, PipelineRun
from app.pipeline.accounts import sync_accounts_from_yaml
from app.pipeline.synthetic import generate
from app.rules.engine import run_account
from conftest import login

from app import brief
from app.config import settings
from app.db import SessionLocal


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    from app.models import AdsAssetGroupDaily, AdsChangeEvent
    from app.routers.admin import DAILY_MODELS
    with SessionLocal() as db:
        for m in (*DAILY_MODELS, AdsAssetGroupDaily, AdsChangeEvent):
            db.query(m).filter(m.batch_id.is_(None)).delete(synchronize_session=False)
        for m in (Card, PipelineRun, DailyBrief, MailRecipient):
            db.query(m).delete()
        db.commit()


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout=30, **kw):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        pass

    def login(self, u, p):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append((msg["To"], msg["Subject"], msg.get_body(("html",)).get_content()))


def test_brief_generate_and_mailing(client, monkeypatch):
    day = dt.date.today() - dt.timedelta(days=1)
    with SessionLocal() as db:
        sync_accounts_from_yaml(db)
        generate(db, day, days=40)
        for k in ("xkom", "neonet"):
            run_account(db, db.get(Account, k), day)
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    h = login(client)
    r = client.post("/api/brief/generate", headers=h)
    assert r.status_code == 200, r.text
    b = r.json()["brief"]
    assert b["source"] == "template" and "x-kom" in b["text"] and len(b["data"]["accounts"]) == 2
    # lista mailingowa
    assert client.post("/api/brief/recipients", headers=h, json={"email": "zly"}).status_code == 422
    rid = client.post("/api/brief/recipients", headers=h, json={"email": "Lead@Example.com", "accounts": ["xkom"]}).json()["id"]
    client.post("/api/brief/recipients", headers=h, json={"email": "szef@example.com"})
    assert len(client.get("/api/brief/recipients", headers=h).json()) == 2
    # bez SMTP → czytelny błąd
    monkeypatch.setattr(settings, "smtp_host", "")
    assert client.post("/api/brief/send", headers=h, json={}).status_code == 502
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_from", "Perfo <perfo@example.com>")
    monkeypatch.setattr(brief.smtplib, "SMTP", FakeSMTP)
    FakeSMTP.sent = []
    r = client.post("/api/brief/send", headers=h, json={})
    assert r.status_code == 200 and sorted(r.json()["sent"]) == ["lead@example.com", "szef@example.com"]
    lead_html = next(html for to, _, html in FakeSMTP.sent if to == "lead@example.com")
    assert "x-kom" in lead_html and "Neonet" not in lead_html      # odbiorca tylko z kontem xkom
    assert client.delete(f"/api/brief/recipients/{rid}", headers=h).status_code == 200
    latest = client.get("/api/brief/latest", headers=h).json()["brief"]
    assert latest["sent_to"]
