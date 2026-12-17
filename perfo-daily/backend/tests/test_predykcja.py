import datetime as dt

from app.models import Account, AdsProductDaily, AdsSearchTermDaily

from app import predykcja_export as pe
from app.db import SessionLocal


def test_linia_i_akcesoria():
    assert pe.linia("Apple iPhone 18 Pro Max 256GB Cosmic Orange") == "iPhone 18 Pro Max"
    assert pe.linia("iphone 18 pro cena") == "iPhone 18 Pro"
    assert pe.linia("ajfon 17e") == "iPhone 17e"
    assert pe.linia("apple-iphone-fold-512gb") == "iPhone Duo"
    assert pe.linia("iphone air 2") == "iPhone Air 2"
    assert pe.linia("samsung galaxy s26") is None
    assert pe.czy_akcesorium("Etui Spigen do iPhone 18 Pro")
    assert pe.czy_akcesorium("Szkło hartowane iPhone 18 Pro Max")
    assert not pe.czy_akcesorium("Apple iPhone 18 Pro 256GB")


def test_eksport_z_bazy(tmp_path, monkeypatch):
    monkeypatch.setattr(pe, "_cache_path", lambda: tmp_path / "cache.json")
    d = dt.date(2026, 9, 18)
    with SessionLocal() as db:
        if not db.get(Account, "xkom"):
            db.add(Account(key="xkom", name="x-kom"))
        db.add_all([
            AdsProductDaily(date=d, account="xkom", campaign_id="1", item_id="a", product_title="Apple iPhone 18 Pro 256GB",
                            impressions=1000, clicks=50, cost=40.0, conversions=2.0),
            AdsProductDaily(date=d, account="xkom", campaign_id="1", item_id="b", product_title="Etui do iPhone 18 Pro",
                            impressions=300, clicks=9, cost=3.0, conversions=1.0),
            AdsProductDaily(date=d, account="xkom", campaign_id="1", item_id="c", product_title="Samsung Galaxy S26",
                            impressions=999, clicks=99, cost=9.0, conversions=9.0),
            AdsSearchTermDaily(date=d, account="xkom", campaign_id="1", ad_group_id="g", search_term="iphone 18 pro",
                               impressions=400, clicks=30),
        ])
        db.commit()
        out = pe.eksportuj(db, d, d, bez_api=True)
        # drugie uruchomienie na tym samym zakresie nie może podwajać wartości
        out = pe.eksportuj(db, d, d, bez_api=True)
    i = {k: n for n, k in enumerate(out["pola"])}
    urz = out["linie"]["iPhone 18 Pro"]["urz"]["2026-09-18"]["xkom"]
    akc = out["linie"]["iPhone 18 Pro"]["akc"]["2026-09-18"]["xkom"]
    assert urz[i["ads_wysw"]] == 1000 and urz[i["szuk_wysw"]] == 400
    assert akc[i["ads_klik"]] == 9
    assert out["linie"]["iPhone 18 Pro"]["frazy"][0][:2] == ["iphone 18 pro", 400]
    assert "Samsung" not in str(out["linie"])
