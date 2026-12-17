"""P0: kopie bazy, alert cyklu, usuwanie demo, trafność reguł, kalibracja."""
import datetime as dt

import pandas as pd
from app.models import AdsCampaignDaily, Card, DailyCycle, ImportBatch
from app.pipeline.accounts import sync_accounts_from_yaml
from app.pipeline.csv_import import replace_rows
from app.pipeline.synthetic import generate
from app.rules.engine import run_account
from conftest import login

from app.db import SessionLocal


def _demo_then_real():
    from app.models import Account
    with SessionLocal() as db:
        db.query(ImportBatch).delete()
        sync_accounts_from_yaml(db)
        day = dt.date.today() - dt.timedelta(days=1)
        generate(db, day, days=40)
        run_account(db, db.get(Account, "xkom"), day)
        db.commit()
        real = pd.DataFrame([{"date": day, "campaign_id": "R1", "campaign_name": "Prawdziwa", "cost": 100.0,
                              "impressions": 1000, "clicks": 50, "conversions": 2.0, "conv_value": 900.0}])
        replace_rows(db, real, "ads_campaign", "xkom", "test")


def test_demo_blocked_and_removed(client):
    _demo_then_real()
    h = login(client)
    assert client.post("/api/imports/demo", headers=h).status_code == 409
    health = client.get("/api/admin/health").json()
    assert "xkom" in health["demo_accounts"]
    r = client.delete("/api/admin/demo?account=xkom", headers=h)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        rows = db.query(AdsCampaignDaily).filter_by(account="xkom").all()
        assert [x.campaign_id for x in rows] == ["R1"]
    assert "xkom" not in client.get("/api/admin/health").json()["demo_accounts"]


def test_health_alerts(client):
    h = login(client)
    with SessionLocal() as db:
        db.query(DailyCycle).delete()
        db.add(DailyCycle(status="partial", problems=["[xkom] ads_products: błąd"],
                          started_at=dt.datetime.now(dt.UTC), finished_at=dt.datetime.now(dt.UTC)))
        db.commit()
    r = client.get("/api/admin/health", headers=h).json()
    assert r["alert"] == "warning" and r["last"]["problems"]
    with SessionLocal() as db:
        db.query(DailyCycle).delete()
        db.add(DailyCycle(status="ok", started_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=40)))
        db.commit()
    r = client.get("/api/admin/health", headers=h).json()
    assert r["alert"] == "error" and "doby" in r["reason"]


def test_backup_roundtrip(client):
    h = login(client)
    r = client.post("/api/admin/backups", headers=h)
    assert r.status_code == 200, r.text
    names = [b["name"] for b in client.get("/api/admin/backups").json()["backups"]]
    assert r.json()["name"] in names


def test_rule_stats_precision(client):
    h = login(client)
    day = dt.date.today() - dt.timedelta(days=1)
    with SessionLocal() as db:
        for i, (st, reason) in enumerate([("done", None), ("done", None), ("dismissed", "bad_rule"), ("dismissed", "intended")]):
            db.add(Card(account="xkom", run_date=day, rule_id="REC-TEST-01", category="KOSZT", severity="high",
                        object_level="campaign", object_id=f"x{i}", object_name="x", title="t", summary="s",
                        evidence=[], action={}, related=[], value_pln=10, confidence=0.8, urgency=1, score=1,
                        on_shortlist=True, status=st, dismiss_reason=reason, fingerprint=f"fp-test-{i}"))
        db.commit()
    r = client.get("/api/admin/rule-stats?account=xkom", headers=h).json()
    s = next(x for x in r["rules"] if x["rule_id"] == "REC-TEST-01")
    assert s["shown"] == 4 and s["precision"] == round(2 / 3, 2) and s["reasons"] == {"bad_rule": 1, "intended": 1}
    with SessionLocal() as db:
        db.query(Card).filter_by(rule_id="REC-TEST-01").delete()
        db.commit()


def test_calibration_promo_ranges_and_margins(client):
    h = login(client)
    before = client.get("/api/rules/account/xkom", headers=h).json()
    r = client.patch("/api/rules/account/xkom", headers=h,
                     json={"promo_days": ["2026-11-27..2026-11-30", "2026-12-24"], "category_margins": {" Laptopy ": 0.07}})
    assert r.status_code == 200, r.text
    assert r.json()["promo_days"] == ["2026-11-27", "2026-11-28", "2026-11-29", "2026-11-30", "2026-12-24"]
    assert r.json()["category_margins"] == {"laptopy": 0.07}
    assert client.patch("/api/rules/account/xkom", headers=h, json={"category_margins": {"x": 8}}).status_code == 422
    hints = client.get("/api/rules/account/xkom/hints", headers=h)
    assert hints.status_code == 200 and "totals" in hints.json()
    client.patch("/api/rules/account/xkom", headers=h,
                 json={"promo_days": before["promo_days"], "category_margins": before["category_margins"]})
