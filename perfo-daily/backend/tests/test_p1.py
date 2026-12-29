"""P1-1 PMax, P1-3 historia zmian, P2-4 grupa kontrolna w weryfikacji."""
import datetime as dt

import pytest
from app.models import Account, AdsChangeEvent, Card
from app.pipeline.accounts import sync_accounts_from_yaml
from app.pipeline.synthetic import generate
from app.rules.engine import _control_ratio, run_account, verify_due

from app.db import SessionLocal


@pytest.fixture(autouse=True)
def _cleanup():
    """Dane demo z tych testów nie mogą przeciec do kolejnych plików testów."""
    yield
    from app.models import AdsAssetGroupDaily, CompetitorPrice, PipelineRun
    from app.routers.admin import DAILY_MODELS
    with SessionLocal() as db:
        for m in (*DAILY_MODELS, AdsAssetGroupDaily, AdsChangeEvent):
            db.query(m).filter(m.batch_id.is_(None)).delete(synchronize_session=False)
        db.query(Card).delete()
        db.query(PipelineRun).delete()
        db.query(CompetitorPrice).delete()
        db.commit()


def test_control_ratio_median_and_minimum():
    before = {str(i): 100.0 for i in range(6)}
    after = {str(i): 80.0 for i in range(6)}           # cały rynek -20% (np. po świętach)
    r, n = _control_ratio(before, after, exclude={"0"})
    assert n == 5 and abs(r - 0.8) < 1e-9
    r, n = _control_ratio({"a": 1.0}, {"a": 2.0}, exclude=set())
    assert r is None and n == 1


def _demo(day):
    with SessionLocal() as db:
        sync_accounts_from_yaml(db)
        generate(db, day, days=60)
        for k in ("xkom", "neonet"):
            run_account(db, db.get(Account, k), day)


def test_pmax_and_change_rules_fire_on_demo():
    day = dt.date(2026, 10, 14)   # stała data poza kalendarzem promocji (Black Friday tłumi reguły i test był zależny od dnia)
    _demo(day)
    with SessionLocal() as db:
        x = {c.rule_id for c in db.query(Card).filter_by(account="xkom", run_date=day)}
        n = {c.rule_id for c in db.query(Card).filter_by(account="neonet", run_date=day)}
    assert {"REC-PMAX-02", "REC-PMAX-03"} <= x
    assert "REC-PMAX-02" in n and "REC-STRAT-CHG-01" in n


def test_verification_uses_control_group_and_reports_change():
    day = dt.date.today() - dt.timedelta(days=20)
    _demo(day)
    with SessionLocal() as db:
        card = db.query(Card).filter_by(account="xkom", run_date=day, object_level="campaign").filter(
            Card.campaign_id.is_not(None), ~Card.object_id.startswith("group:")).first()
        assert card is not None
        card.status, card.status_at = "done", dt.datetime.combine(day, dt.time(12), tzinfo=dt.UTC)
        card.verify_due = day + dt.timedelta(days=7)
        db.add(AdsChangeEvent(date=day + dt.timedelta(days=1), account="xkom", change_id=f"test-{card.id}",
                              changed_at=f"{day + dt.timedelta(days=1)} 10:00:00", campaign_id=card.campaign_id,
                              resource_type="CAMPAIGN", operation="UPDATE", changed_fields="campaign.budget",
                              user_email="junior@example.com", client_type="GOOGLE_ADS_WEB_CLIENT"))
        db.commit()
        cid = card.id
        verify_due(db, day + dt.timedelta(days=8))
        res = db.get(Card, cid).verify_result
    assert res["status"] in ("improved", "no_change", "worse", "no_data")
    assert res["change"]["found"] is True and res["change"]["users"] == ["junior@example.com"]
    if res["status"] != "no_data":
        assert "control" in res and res["control"]["objects"] >= 0


def test_price_monitor_sync_and_rule(monkeypatch):
    from app.models import AdsProductDaily, CompetitorPrice

    from app.config import settings
    from app.connectors import price_monitor

    class R:
        def __init__(self, data, js=None):
            self.status_code, self.content, self._js = 200, data, js

        def json(self):
            return self._js

        def raise_for_status(self):
            pass

    day = dt.date.today() - dt.timedelta(days=10)
    _demo(day)
    with SessionLocal() as db:
        items = sorted({r.item_id for r in db.query(AdsProductDaily).filter_by(account="xkom")})
    lines = ["sku_xkom,warianty_xkom,ean,nazwa,kategoria,cena_xkom,najtanszy_konkurent,cena_najtanszego,promocja,roznica_zl,roznica_proc,url_najtanszego"]
    lines += [f"{i},1,59,Produkt {i},Laptopy,1000.00,mediaexpert,850.00,false,150.00,17.65,https://x" for i in items]
    lines.append(",0,60,Bez SKU,X,1,,,,,,")
    csv = ("\n".join(lines)).encode()

    class S:
        def get(self, url, **kw):
            if url.endswith("meta.json"):
                return R(b"", {"generated_at": "2026-12-17T00:00:00+00:00", "wazne_do": "2999-01-01T00:00:00+00:00"})
            return R(csv)
    monkeypatch.setattr(settings, "price_monitor_user", "u")
    monkeypatch.setattr(settings, "price_monitor_password", "p")
    with SessionLocal() as db:
        r = price_monitor.sync(db, "xkom", session=S())
        assert r["rows"] == len(items) and r["stale"] is False
        again = price_monitor.sync(db, "xkom", session=S())
        assert again["rows"] == 0                          # te same dane — bez ponownego pobierania
        assert db.query(CompetitorPrice).filter_by(account="xkom").first().diff_pct == 0.1765
        run = run_account(db, db.get(Account, "xkom"), day, dry_run=True)
        hits = [c for c in run._cards if c.rule_id == "REC-CENA-01" or any(x["rule_id"] == "REC-CENA-01" for x in c.related)]
        assert hits, "reguła cenowa powinna odpalić"
        db.query(CompetitorPrice).delete()
        db.commit()


def test_merchant_sync_and_feed_rules(monkeypatch):
    from app.models import AdsProductDaily, MerchantProduct

    from app.connectors import google_auth, merchant

    day = dt.date.today() - dt.timedelta(days=12)
    _demo(day)
    with SessionLocal() as db:
        items = sorted({r.item_id for r in db.query(AdsProductDaily).filter_by(account="xkom")})
        acc = db.get(Account, "xkom")
        acc.merchant_id = "123456"
        db.commit()

    class R:
        def __init__(self, js, code=200):
            self._js, self.status_code, self.ok, self.text = js, code, code < 400, ""

        def json(self):
            return self._js
    pages = [
        {"results": [{"productView": {"offerId": i.upper(), "title": f"P {i}", "availability": "IN_STOCK",
                                      "aggregatedReportingContextStatus": "NOT_ELIGIBLE_OR_DISAPPROVED",
                                      "itemIssues": [{"description": "Nieprawidłowy GTIN"}]}} for i in items[:3]],
         "nextPageToken": "p2"},
        {"results": [{"productView": {"offerId": i, "availability": "OUT_OF_STOCK", "aggregatedReportingContextStatus": "ELIGIBLE"}}
                     for i in items[3:5]]},
    ]

    class S:
        calls = 0

        def post(self, url, headers=None, json=None, timeout=None):
            assert "/accounts/123456/reports:search" in url and "product_view" in json["query"]
            S.calls += 1
            return R(pages[S.calls - 1])
    monkeypatch.setattr(merchant, "_token", lambda: "t")
    monkeypatch.setattr(google_auth, "status", lambda: {"scopes": [google_auth.MERCHANT_SCOPE]})
    with SessionLocal() as db:
        res = merchant.sync(db, db.get(Account, "xkom"), session=S())
        assert res["rows"] == 5 and res["disapproved"] == 3 and res["out_of_stock"] == 2
        assert db.query(MerchantProduct).filter_by(account="xkom").count() == 5
        run = run_account(db, db.get(Account, "xkom"), day, dry_run=True)
        feed = {c.rule_id for c in run._cards} | {r["rule_id"] for c in run._cards for r in c.related}
        assert feed & {"REC-FEED-02", "REC-FEED-04"}, feed
        db.query(MerchantProduct).delete()
        db.get(Account, "xkom").merchant_id = None
        db.commit()


def test_migration_adds_missing_column(tmp_path):
    import sqlalchemy as sa

    from app import db as dbmod
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as c:
        c.execute(sa.text("CREATE TABLE accounts (key VARCHAR(32) PRIMARY KEY, name VARCHAR(120))"))
    old = dbmod.engine
    dbmod.engine = eng
    try:
        dbmod._add_missing_columns(eng)
        cols = {x["name"] for x in sa.inspect(eng).get_columns("accounts")}
        assert {"merchant_id", "target_roas", "default_margin"} <= cols
    finally:
        dbmod.engine = old


def test_rerun_same_day_replaces_open_cards_and_keeps_handled():
    day = dt.date(2026, 10, 14)
    _demo(day)
    with SessionLocal() as db:
        q = db.query(Card).filter_by(account="xkom", run_date=day)
        card = q.filter_by(status="open").first()
        fp, cid = card.fingerprint, card.id
        card.status = "done"
        db.commit()
        run_account(db, db.get(Account, "xkom"), day)
        fps = [c.fingerprint for c in db.query(Card).filter_by(account="xkom", run_date=day)]
        assert len(fps) == len(set(fps))
        assert [c.id for c in db.query(Card).filter_by(account="xkom", run_date=day, fingerprint=fp)] == [cid]


def test_feed03_needs_real_sales():
    """Produkt bez konwersji nie może być „najlepiej konwertujący” (percentyl 90 = 0 przy tysiącach produktów)."""
    import pandas as pd

    from app.rules.engine import evaluate_rule, load_catalog
    rule = next(r for r in load_catalog() if r.id == "REC-FEED-03")
    base = {"account": "xkom", "campaign_id": "1", "campaign_name": "K", "clicks_w": 60.0, "impression_share_in_campaign": 0.01,
            "campaign_cr_w": 0.01, "campaign_products_roas_w": 12.0, "break_even_roas": 10.0}
    good = {**base, "item_id": "a", "product_title": "A", "conversions_w": 6.0, "cr_w": 0.1, "roas_w": 40.0,
            "conv_value_w": 6000.0, "conv_value_share": 0.05, "value_vs_impressions": 5.0}
    zero = {**base, "item_id": "b", "product_title": "B", "conversions_w": 0.0, "cr_w": 0.0, "roas_w": 0.0,
            "conv_value_w": 0.0, "conv_value_share": 0.0, "value_vs_impressions": 0.0}
    out = evaluate_rule(rule, {"product": pd.DataFrame([good, zero])})
    assert len(out) == 1 and [m["object_id"] for m in out[0].members] == ["a"]
