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
    day = dt.date.today() - dt.timedelta(days=30)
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
