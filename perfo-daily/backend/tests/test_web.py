"""Podgląd web: eksport JSON, push do GitHuba (zamockowany), endpoint publikacji, PKCE w OAuth."""
import base64
import datetime as dt
import json
from urllib.parse import parse_qs, urlparse

from app.pipeline.accounts import sync_accounts_from_yaml
from app.pipeline.synthetic import generate
from app.rules.engine import run_account
from conftest import login

from app import web_export
from app.config import settings
from app.db import SessionLocal


def _seed():
    from app.models import Account
    with SessionLocal() as db:
        sync_accounts_from_yaml(db)
        run_date = dt.date.today() - dt.timedelta(days=1)
        generate(db, run_date, days=40)
        for acc in db.query(Account).all():
            run_account(db, acc, run_date)
        db.commit()


def test_export_structure_and_no_secrets():
    _seed()
    with SessionLocal() as db:
        raw = web_export.export_json(db)
    d = json.loads(raw)
    assert {a["key"] for a in d["accounts"]} >= {"xkom", "neonet"}
    acc = d["accounts"][0]
    assert {"today", "history", "verification", "run"} <= acc.keys()
    assert acc["today"]["cards"], "lista dnia powinna mieć karty na danych demo"
    text = raw.decode()
    for forbidden in ("password_hash", "refresh_token", "secret", "@test.pl"):
        assert forbidden not in text


class _Resp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body
        self.text = json.dumps(body)

    def json(self):
        return self._b


class _FakeGitHub:
    def __init__(self, exists=True):
        self.exists, self.put_body = exists, None

    def get(self, url, **kw):
        return _Resp(200, {"sha": "old"}) if self.exists else _Resp(404, {})

    def put(self, url, headers=None, json=None, **kw):
        assert headers["Authorization"] == "Bearer tok"
        assert url.endswith("/repos/o/r/contents/" + web_export.EXPORT_PATH)
        self.put_body = json
        return _Resp(200, {"content": {"sha": "new", "html_url": "u"}, "commit": {"sha": "c0ffee"}})


def test_push_updates_with_sha_and_creates_without():
    s = _FakeGitHub(exists=True)
    r = web_export.push_to_github(b'{"a":1}', repo="o/r", token="tok", branch="main", session=s)
    assert r["commit"] == "c0ffee" and s.put_body["sha"] == "old"
    assert base64.b64decode(s.put_body["content"]) == b'{"a":1}'
    s2 = _FakeGitHub(exists=False)
    web_export.push_to_github(b"{}", repo="o/r", token="tok", session=s2)
    assert "sha" not in s2.put_body


def test_publish_endpoint_requires_config_and_role(client):
    settings.github_web_repo = ""
    settings.github_web_token = ""
    r = client.post("/api/google/web/publish", headers=login(client))
    assert r.status_code == 400
    st = client.get("/api/google/status").json()
    assert st["web_configured"] is False and "github_web_repo" in st["settings"]
    from app.models import User
    from app.security import hash_password
    with SessionLocal() as db:
        if not db.query(User).filter_by(email="webspec@test.pl").first():
            db.add(User(email="webspec@test.pl", name="W", password_hash=hash_password("WebSpec123456"), role="specialist", accounts=["xkom"]))
            db.commit()
    r = client.post("/api/google/web/publish", headers=login(client, "webspec@test.pl", "WebSpec123456"))
    assert r.status_code == 403


def test_oauth_pkce_verifier_survives_callback(monkeypatch):
    from app.connectors import google_auth as g
    settings.google_oauth_client_id = "x.apps.googleusercontent.com"
    settings.google_oauth_client_secret = "s"
    url = g.start_flow("http://127.0.0.1:8000/api/google/callback")
    q = parse_qs(urlparse(url).query)
    assert q["code_challenge_method"] == ["S256"]
    sent = {}

    def fake_fetch(self, token_url, **kw):
        sent.update(kw)
        raise RuntimeError("stop")

    import requests_oauthlib.oauth2_session as o
    monkeypatch.setattr(o.OAuth2Session, "fetch_token", fake_fetch)
    try:
        g.finish_flow(q["state"][0], "code")
    except RuntimeError:
        pass
    import hashlib
    v = sent["code_verifier"]
    assert base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode() == q["code_challenge"][0]
