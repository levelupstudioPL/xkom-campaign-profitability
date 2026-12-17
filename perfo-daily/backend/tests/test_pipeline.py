import datetime as dt

from app.models import Account, AdsCampaignDaily, Card, Ga4CampaignDaily
from app.pipeline.csv_import import import_csv, map_columns, parse_number
from app.pipeline.synthetic import generate
from app.rules.engine import load_catalog, run_account, verify_due
from conftest import ORIGIN, login

from app.db import SessionLocal

ADS_CSV_PL = """Raport kampanii
15 lis 2026 - 16 lis 2026
Dzień,Kampania,Identyfikator kampanii,Typ kampanii,Stan kampanii,Koszt,Wyświetlenia,Kliknięcia,Konwersje,Wart. konw.,Udział w wyśw. w sieci wyszukiwania,Utrac. udz. w wyśw. (budżet)
2026-11-15,Search | Laptopy,101,Sieć wyszukiwania,Włączona,"2 345,67",12000,540,"12,5","52 000,00",45%,38%
2026-11-16,Search | Laptopy,101,Sieć wyszukiwania,Włączona,"2 100,10",11000,500,"10,0","41 000,00",46%,35%
Łącznie: kampania,,,,,"4 445,77",23000,1040,"22,5","93 000,00",,
"""

GA4_CSV_EN = """# ----------------------------------------
# All Users
# Date range: 20261115-20261116
# ----------------------------------------
Date,Session campaign ID,Session campaign,Sessions,Engaged sessions,Add to carts,Ecommerce purchases,Total revenue
20261115,101,Search | Laptopy,480,310,30,9,38000.5
20261116,101,Search | Laptopy,450,290,28,8,33000
"""


def test_map_columns_pl_en():
    m = map_columns(["Dzień", "Identyfikator kampanii", "Koszt", "Utrac. udz. w wyśw. (budżet)"])
    assert m["Dzień"] == "date" and m["Identyfikator kampanii"] == "campaign_id"
    assert m["Utrac. udz. w wyśw. (budżet)"] == "lost_is_budget"
    m = map_columns(["Day", "Campaign ID", "Cost", "Search lost IS (budget)", "Ad group ID"])
    assert m["Search lost IS (budget)"] == "lost_is_budget" and m["Ad group ID"] == "ad_group_id"


def test_parse_number_formats():
    assert parse_number("2 345,67") == 2345.67
    assert parse_number("1,234.56") == 1234.56
    assert parse_number("45%") == 45.0
    assert parse_number("--") is None
    assert parse_number("12,5") == 12.5


def test_import_ads_and_ga4_csv():
    with SessionLocal() as db:
        if db.get(Account, "xkom") is None:
            db.add(Account(key="xkom", name="x-kom"))
            db.commit()
        r = import_csv(db, ADS_CSV_PL.encode("utf-8"), "ads_campaign", "xkom", "ads.csv")
        assert r.rows == 2 and r.date_min == dt.date(2026, 11, 15)
        row = db.query(AdsCampaignDaily).filter_by(account="xkom", campaign_id="101", date=dt.date(2026, 11, 15)).one()
        assert abs(row.cost - 2345.67) < 0.01 and abs(row.lost_is_budget - 0.38) < 1e-6 and row.impressions == 12000
        r2 = import_csv(db, GA4_CSV_EN.encode("utf-8"), "ga4_campaign", "xkom", "ga4.csv")
        assert r2.rows == 2
        g = db.query(Ga4CampaignDaily).filter_by(account="xkom", campaign_id="101", date=dt.date(2026, 11, 16)).one()
        assert g.sessions == 450 and g.purchases == 8 and g.revenue == 33000
        # re-import tych samych dat nadpisuje, nie duplikuje
        import_csv(db, ADS_CSV_PL.encode("utf-8"), "ads_campaign", "xkom", "ads.csv")
        assert db.query(AdsCampaignDaily).filter_by(account="xkom", campaign_id="101").count() == 2


def test_catalog_loads_and_rules_have_required_fields():
    rules = load_catalog()
    assert len(rules) >= 24
    ids = [r.id for r in rules]
    assert len(ids) == len(set(ids))
    for r in rules:
        assert r.level in ("account", "campaign", "adgroup", "landing", "device", "search_term", "keyword", "product", "asset_group")
        assert r.severity in ("low", "medium", "high", "critical")
        assert r.verify.get("metric") if r.enabled else True


def test_engine_on_synthetic_data_fires_planted_problems():
    run_date = dt.date(2026, 12, 14)
    with SessionLocal() as db:
        from app.pipeline.accounts import sync_accounts_from_yaml
        sync_accounts_from_yaml(db)
        generate(db, run_date, days=45)
        acc = db.get(Account, "xkom")
        run = run_account(db, acc, run_date)
        assert run.status == "ok" and run.cards_created > 5
        cards = db.query(Card).filter_by(account="xkom", run_date=run_date).all()
        fired = {c.rule_id for c in cards}
        for expected in ("REC-KOSZT-01", "REC-STRAT-01", "REC-FEED-02", "REC-TRK-01", "REC-CONT-04", "REC-KW-01"):
            assert expected in fired, f"{expected} nie odpaliła; odpaliły: {sorted(fired)}"
        shortlist = [c for c in cards if c.on_shortlist]
        criticals = [c for c in cards if c.severity == "critical"]
        assert all(c.on_shortlist for c in criticals)
        assert len([c for c in shortlist if c.severity != "critical"]) <= 10
        # jeden obiekt = jedna karta
        keys = [(c.object_level, c.object_id) for c in cards]
        assert len(keys) == len(set(keys))
        # hierarchia: kampania 109 (brak GA4) ma kartę TRK, a nie KOSZT
        c109 = [c for c in cards if c.campaign_id == "109"]
        assert all(c.category != "KOSZT" for c in c109)


def test_status_flow_and_verification(client):
    h = login(client)
    run_date = dt.date(2026, 12, 14)
    with SessionLocal() as db:
        generate(db, run_date, days=45)
        acc = db.get(Account, "xkom")
        run_account(db, acc, run_date)
    r = client.get("/api/cards/today?account=xkom")
    assert r.status_code == 200
    card = r.json()["cards"][0]
    r = client.post(f"/api/cards/{card['id']}/status", json={"status": "done", "comment": "ok"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "done" and r.json()["verify_due"]
    r = client.post(f"/api/cards/{card['id']}/status", json={"status": "dismissed", "dismiss_reason": "zly"}, headers=h)
    assert r.status_code == 422
    # weryfikacja po terminie: ustawiamy verify_due w przeszłości i uruchamiamy
    with SessionLocal() as db:
        c = db.get(Card, card["id"])
        c.verify_due = dt.date(2026, 12, 20)
        db.commit()
        n = verify_due(db, dt.date(2026, 12, 21))
        assert n >= 1
        c = db.get(Card, card["id"])
        assert c.verify_result and c.verify_result["status"] in ("improved", "no_change", "worse", "no_data")
    r = client.get("/api/history?account=xkom")
    assert r.status_code == 200 and r.json()["counts"]["done"] >= 1


def test_status_endpoint(client):
    login(client)
    r = client.get("/api/status?days=7")
    assert r.status_code == 200
    accs = r.json()["accounts"]
    assert accs and {"account", "level", "data", "run", "list", "team", "verification"} <= set(accs[0])
    assert accs[0]["level"] in ("ok", "warn", "bad")


def test_google_settings_and_auth_flow(client):
    h = login(client)
    r = client.get("/api/google/status")
    assert r.status_code == 200 and r.json()["connected"] is False
    r = client.post("/api/google/auth", headers=h)
    assert r.status_code == 400  # brak klienta OAuth
    r = client.patch("/api/google/settings", json={"google_oauth_client_id": "abc.apps.googleusercontent.com",
                                                   "google_oauth_client_secret": "sekret-testowy", "google_ads_login_customer_id": "123-456-7890"}, headers=h)
    assert r.status_code == 200 and r.json()["client_configured"] is True
    assert r.json()["settings"]["google_ads_login_customer_id"] == "1234567890"
    assert "sekret-testowy" not in r.text  # sekret maskowany
    r = client.post("/api/google/auth", headers=h)
    assert r.status_code == 200 and "accounts.google.com" in r.json()["auth_url"] and "/api/google/callback" in r.json()["redirect_uri"]
    r = client.get("/api/google/callback?state=zly&code=x")
    assert r.status_code == 400


def test_local_password_reset(client):
    from app.routers.setup import create_reset_token
    token = create_reset_token()
    assert client.get("/api/setup/reset/zly-token").status_code == 404
    r = client.get(f"/api/setup/reset/{token}")
    assert r.status_code == 200 and any(u["email"] == "spec@test.pl" for u in r.json()["users"])
    r = client.post("/api/setup/reset", json={"token": token, "email": "spec@test.pl", "new_password": "NoweHaslo12345"}, headers=ORIGIN)
    assert r.status_code == 200 and r.json()["role"] == "admin"
    assert client.get(f"/api/setup/reset/{token}").status_code == 404  # jednorazowy
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"email": "spec@test.pl", "password": "NoweHaslo12345"}, headers=ORIGIN).status_code == 200


def test_llm_endpoints_without_key(client):
    h = login(client)
    r = client.get("/api/cards/today?account=xkom")
    card = r.json()["cards"][0]
    r = client.post(f"/api/cards/{card['id']}/suggest?kind=explain", headers=h)
    assert r.status_code == 503
    r = client.post(f"/api/cards/{card['id']}/ask", json={"question": "dlaczego?"}, headers=h)
    assert r.status_code == 503


def test_llm_context_has_no_pii():
    from types import SimpleNamespace

    from app import llm
    card = SimpleNamespace(account="xkom", rule_id="REC-KW-01", category="KW", severity="high", object_level="search_term",
                           object_name="napisz do jan.kowalski@firma.pl tel 500 600 700", campaign_name="Search", title="t",
                           summary="s", evidence=[], action={"steps": [], "copy_items": ["laptop jan@x.pl"]}, value_pln=1.0, related=[])
    ctx = llm.card_context(card)
    assert "jan.kowalski@firma.pl" not in ctx["obiekt"] and "500 600 700" not in ctx["obiekt"]
    assert ctx["elementy"] == ["laptop [email]"]


def test_update_check_handles_offline(client):
    login(client)
    r = client.get("/api/update/check")
    assert r.status_code == 200 and r.json()["current"]
    assert "available" in r.json()
