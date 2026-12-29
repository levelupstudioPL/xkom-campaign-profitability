"""Etap 2: stan we wspólnym Postgresie, surowe dane w SQLite. Część z bazą działa, gdy jest TEST_PG_EMPTY_URL."""
import os

import pytest
from sqlalchemy import func, select, text

from app import state_db


def test_parse_neon_url():
    url, tls = state_db.parse_url("psql 'postgresql://neondb_owner:p%40ss@ep-cool-1-pooler.eu-central-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require'")
    assert (url.host, url.password, url.database, tls) == ("ep-cool-1.eu-central-1.aws.neon.tech", "p@ss", "neondb", True)
    for bad in ("", "https://console.neon.tech/x", "postgresql://user@host/db"):
        with pytest.raises(ValueError):
            state_db.parse_url(bad)


def test_errors_never_contain_password():
    msg = state_db.friendly_error(RuntimeError("boom postgresql://u:tajne@h/db"))
    assert "tajne" not in msg


def test_nan_cleaned_for_postgres_json():
    assert state_db._clean({"a": float("nan"), "b": [1.5, float("inf")], "c": "x\x00y"}) == {"a": None, "b": [1.5, None], "c": "xy"}


@pytest.mark.skipif(not os.environ.get("TEST_PG_EMPTY_URL"), reason="brak Postgresa")
def test_connect_copies_state_once_and_splits_tables(client):
    from app import db as D
    from app.models import AdsCampaignDaily, AuditLog, User
    url = os.environ["TEST_PG_EMPTY_URL"]
    prev = D._state_engine
    try:
        with D.SessionLocal() as s:
            users = s.scalar(select(func.count(User.id)))
        res = state_db.connect(url)
        assert not res["used_existing"] and res["copied"]["users"] == users
        with D.SessionLocal() as s:
            assert s.get_bind(User).dialect.name == "postgresql"
            assert not s.scalar(text("select count(*) from cards where verify_result::text = 'null'"), bind_arguments={"mapper": User})
            assert s.get_bind(AdsCampaignDaily).dialect.name == "sqlite"
            s.add(AuditLog(action="x" * 100))        # licznik id po kopii + przycięcie do długości kolumny
            s.commit()
            assert s.scalar(select(func.max(func.length(AuditLog.action)))) == 64
        assert state_db.connect(url)["used_existing"]
        with D.state_engine().begin() as c:
            assert not c.execute(text("select 1 from information_schema.tables where table_name='ads_product_daily'")).first()
    finally:
        D.use_state_engine(prev)


def test_gap_is_filled_and_status_prefers_newer_cloud_data(client):
    import datetime as dt

    from app.db import SessionLocal
    from app.models import ImportBatch, PipelineRun
    from app.pipeline.api_sync import _fill_gap
    from tests.conftest import login
    login(client)
    today = dt.date.today()
    with SessionLocal() as s:
        s.query(ImportBatch).filter_by(account="neonet", source="ga4_campaign").delete()
        s.add(ImportBatch(account="neonet", source="ga4_campaign", filename="t", rows=1, date_min=today - dt.timedelta(days=20),
                          date_max=today - dt.timedelta(days=14), warnings=[]))
        run = PipelineRun(run_date=today - dt.timedelta(days=1), account="neonet", status="ok", log=[], data_quality={"sources": {
            "ga4_campaign": {"date_max": (today - dt.timedelta(days=1)).isoformat(), "imported_at": dt.datetime.now(dt.UTC).isoformat(), "rows": 7}}})
        s.add(run)
        s.commit()
        d_to, d_from = today - dt.timedelta(days=1), today - dt.timedelta(days=3)
        assert _fill_gap(s, "neonet", "ga4_campaign", d_from, d_to) == today - dt.timedelta(days=14)
        assert _fill_gap(s, "neonet", "nie_ma", d_from, d_to) == d_from
        try:
            acc = next(a for a in client.get("/api/status").json()["accounts"] if a["account"] == "neonet")
            assert acc["data"]["imports"]["ga4_campaign"]["rows"] == 7
            assert acc["data"]["ga4"]["level"] == "ok"
        finally:
            s.delete(run)
            s.query(ImportBatch).filter_by(account="neonet", source="ga4_campaign", filename="t").delete()
            s.commit()


def test_second_computer_leaves_lists_to_cloud(client, monkeypatch):
    import server
    from app.config import settings
    from app.db import SessionLocal
    from app.models import DailyCycle
    monkeypatch.setattr(settings, "cloud", False)
    monkeypatch.setattr(settings, "state_database_url", "")
    assert not server._cloud_makes_lists(SessionLocal)
    monkeypatch.setattr(settings, "state_database_url", "postgresql://x")
    with SessionLocal() as s:
        c = DailyCycle(status="ok", problems=[], details={"cloud": True})
        s.add(c)
        s.commit()
        try:
            assert server._cloud_makes_lists(SessionLocal)
            c.status = "error"
            s.commit()
            assert not server._cloud_makes_lists(SessionLocal)
        finally:
            s.delete(c)
            s.commit()
