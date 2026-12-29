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
            assert s.get_bind(AdsCampaignDaily).dialect.name == "sqlite"
            s.add(AuditLog(action="x" * 100))        # licznik id po kopii + przycięcie do długości kolumny
            s.commit()
            assert s.scalar(select(func.max(func.length(AuditLog.action)))) == 64
        assert state_db.connect(url)["used_existing"]
        with D.state_engine().begin() as c:
            assert not c.execute(text("select 1 from information_schema.tables where table_name='ads_product_daily'")).first()
    finally:
        D.use_state_engine(prev)
