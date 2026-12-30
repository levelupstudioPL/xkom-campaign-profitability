"""Powody odrzuceń, panel feedbacku i zabezpieczenie porannego cyklu."""
import datetime as dt

import pytest
from conftest import login

from app import cloud
from app.db import SessionLocal
from app.models import Card, DailyCycle, Feedback, RuleMute


@pytest.fixture
def card():
    with SessionLocal() as db:
        c = Card(run_date=dt.date.today(), account="xkom", rule_id="REC-KOSZT-01", category="KOSZT", severity="high", object_level="campaign",
                 object_id="fb1", object_name="K", fingerprint="fb-test", title="T", summary="S", evidence=[], action={}, related=[])
        db.add(c)
        db.commit()
        cid = c.id
    yield cid
    with SessionLocal() as db:
        db.query(Card).filter_by(id=cid).delete()
        db.query(RuleMute).filter_by(fingerprint="fb-test").delete()
        db.query(Feedback).delete()
        db.commit()


def test_dismiss_needs_reason_and_mutes_accordingly(client, card):
    h = login(client)
    url = f"/api/cards/{card}/status"
    assert client.post(url, json={"status": "dismissed"}, headers=h).status_code == 422
    assert client.post(url, json={"status": "dismissed", "dismiss_reason": "other", "comment": " "}, headers=h).status_code == 422
    r = client.post(url, json={"status": "dismissed", "dismiss_reason": "blocked", "comment": "czekam na budżet"}, headers=h)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        assert db.get(RuleMute, "fb-test").until == dt.date.today() + dt.timedelta(days=7)
    d = client.get("/api/feedback/dismissals").json()
    row = next(x for x in d["cards"] if x["id"] == card)
    assert row["comment"] == "czekam na budżet" and d["counts"]["blocked"] >= 1


def test_feedback_visibility_and_reply(client, card):
    h = login(client)
    r = client.post("/api/auth/users", json={"email": "fb@test.pl", "name": "Fb", "password": "Haslo-testowe-99", "role": "specialist", "accounts": ["xkom"]}, headers=h)
    assert r.status_code in (200, 201, 409), r.text
    assert client.post("/api/feedback", json={"kind": "bug", "text": "od admina", "rating": 4}, headers=h).status_code == 201
    from app.models import User
    with SessionLocal() as db:
        u = db.query(User).filter_by(email="fb@test.pl").one()
        u.must_change_password = False
        db.commit()
    client.cookies.clear()
    hs = login(client, "fb@test.pl", "Haslo-testowe-99")
    assert client.post("/api/feedback", json={"kind": "x", "text": "abc"}, headers=hs).status_code == 422
    f = client.post("/api/feedback", json={"kind": "idea", "text": "Dodajcie filtr", "account": "neonet"}, headers=hs).json()
    assert f["account"] is None      # brak dostępu do konta — nie zapisujemy
    mine = client.get("/api/feedback").json()
    assert [i["text"] for i in mine["items"]] == ["Dodajcie filtr"] and not mine["can_manage"]
    assert client.patch(f"/api/feedback/{f['id']}", json={"status": "done"}, headers=hs).status_code == 403
    assert client.get("/api/feedback/dismissals").status_code == 403
    client.cookies.clear()
    h = login(client)
    assert client.get("/api/feedback/new-count").json()["new"] == 2
    r = client.patch(f"/api/feedback/{f['id']}", json={"status": "planned", "reply": "Będzie"}, headers=h).json()
    assert r["reply"] == "Będzie" and r["reply_by_name"]
    assert client.get("/api/feedback").json()["avg_rating"] == 4


def test_computer_starts_missed_cloud_cycle(client, monkeypatch):
    calls, runs = [], []
    monkeypatch.setattr(cloud.settings, "cloud", False)
    monkeypatch.setattr(cloud.settings, "cloud_repo", "o/cloud")
    monkeypatch.setattr(cloud.settings, "cloud_token", "t")
    monkeypatch.setattr(cloud.settings, "state_database_url", "postgresql://x")
    monkeypatch.setattr(cloud.GitHub, "last_runs", lambda self, n=5: runs)
    monkeypatch.setattr(cloud.GitHub, "check_private", lambda self: {"default_branch": "main"})
    monkeypatch.setattr(cloud.GitHub, "dispatch", lambda self, b, days="": calls.append(b))
    now = dt.datetime.now(dt.UTC)
    with SessionLocal() as db:
        db.query(DailyCycle).filter(DailyCycle.started_at >= now - dt.timedelta(days=1)).delete()
        db.commit()
        assert cloud.ensure_today(db) == "uruchomiono" and calls == ["main"]
        runs.append({"status": "in_progress", "event": "workflow_dispatch", "started_at": now.isoformat(), "updated_at": now.isoformat()})
        assert cloud.ensure_today(db) == "już trwa"
        runs[0]["status"] = "completed"
        assert cloud.ensure_today(db) == "już próbowano"
        c = DailyCycle(status="ok", problems=[], details={})
        db.add(c)
        db.commit()
        assert cloud.ensure_today(db) == "już był" and len(calls) == 1
        db.delete(c)
        db.commit()
