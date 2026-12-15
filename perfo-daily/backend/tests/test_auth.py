from conftest import ADMIN, ORIGIN, login


def test_login_and_me(client):
    h = login(client)
    r = client.get("/api/auth/me")
    assert r.status_code == 200 and r.json()["role"] == "admin"
    assert client.cookies.get("perfo_session")
    r = client.post("/api/auth/logout", headers=h)
    assert r.status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_wrong_password_generic_message(client):
    r = client.post("/api/auth/login", json={"email": ADMIN["email"], "password": "zle-haslo-123"}, headers=ORIGIN)
    assert r.status_code == 401 and "Nieprawidłowy" in r.json()["detail"]
    r = client.post("/api/auth/login", json={"email": "nikt@test.pl", "password": "zle-haslo-123"}, headers=ORIGIN)
    assert r.status_code == 401 and "Nieprawidłowy" in r.json()["detail"]


def test_csrf_and_origin_required(client):
    login(client)
    # bez nagłówka CSRF
    r = client.post("/api/cards/x/status", json={"status": "done"}, headers=ORIGIN)
    assert r.status_code == 403
    # zły Origin
    h = login(client)
    r = client.post("/api/cards/x/status", json={"status": "done"}, headers={**h, "Origin": "http://evil.example"})
    assert r.status_code == 403


def test_role_enforced(client):
    h = login(client, "spec@test.pl", "Spec123456789")
    assert client.get("/api/auth/users").status_code == 403
    r = client.patch("/api/rules/REC-KOSZT-01?account=xkom", json={"enabled": False}, headers=h)
    assert r.status_code == 403
    # dostęp tylko do konta xkom
    assert client.get("/api/cards/today?account=neonet").status_code == 403
    assert client.get("/api/cards/today?account=xkom").status_code == 200


def test_lockout_after_failures(client):
    for _ in range(5):
        client.post("/api/auth/login", json={"email": "spec@test.pl", "password": "zle-haslo-123"}, headers=ORIGIN)
    r = client.post("/api/auth/login", json={"email": "spec@test.pl", "password": "Spec123456789"}, headers=ORIGIN)
    assert r.status_code in (423, 429)


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_password_policy(client):
    h = login(client)
    r = client.post("/api/auth/users", json={"email": "slaby@test.pl", "name": "S", "password": "krotkie", "role": "specialist", "accounts": []}, headers=h)
    assert r.status_code == 422
