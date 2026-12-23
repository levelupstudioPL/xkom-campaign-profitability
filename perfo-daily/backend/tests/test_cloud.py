"""Wersja bez serwera: przygotowanie prywatnego repo (sekrety, workflow, pierwszy przebieg)."""
import base64
import json

import pytest

from app import cloud


class _R:
    def __init__(self, code, body=None):
        self.status_code, self._b, self.text = code, body or {}, json.dumps(body or {})

    def json(self):
        return self._b

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class _GH:
    def __init__(self, private=True):
        from nacl import public
        self.private, self.key = private, public.PrivateKey.generate()
        self.secrets, self.files, self.dispatched = {}, {}, []

    def get(self, url, headers=None, **kw):
        if url.endswith("/repos/o/cloud"):
            return _R(200, {"private": self.private, "default_branch": "main"})
        if "/contents/" in url:
            return _R(404)
        return _R(404)

    def request(self, method, url, headers=None, json=None, **kw):
        from nacl import encoding
        if url.endswith("/actions/secrets/public-key"):
            return _R(200, {"key_id": "k1", "key": self.key.public_key.encode(encoding.Base64Encoder()).decode()})
        if "/actions/secrets/" in url and method == "PUT":
            self.secrets[url.rsplit("/", 1)[1]] = json["encrypted_value"]
            return _R(201)
        if "/contents/" in url and method == "PUT":
            self.files[url.split("/contents/", 1)[1]] = base64.b64decode(json["content"]).decode()
            return _R(201)
        if url.endswith("/dispatches"):
            self.dispatched.append(json)
            return _R(204)
        return _R(404)

    def decrypt(self, name):
        from nacl import public
        return public.SealedBox(self.key).decrypt(base64.b64decode(self.secrets[name])).decode()


def test_setup_writes_secrets_workflow_and_starts(client, monkeypatch):
    from app.db import SessionLocal
    monkeypatch.setattr(cloud, "google_token_text", lambda: '{"refresh_token": "rt"}')
    gh = _GH()
    with SessionLocal() as db:
        res = cloud.setup(db, "o/cloud", "tok", session=gh)
    assert res["started"] and gh.dispatched[0]["inputs"]["days"] == "90"
    assert set(gh.secrets) == {"PERFO_ENV", "GOOGLE_TOKEN_JSON", "PERFO_STATE_SEED"}
    assert gh.decrypt("GOOGLE_TOKEN_JSON") == '{"refresh_token": "rt"}'
    seed = json.loads(gh.decrypt("PERFO_STATE_SEED"))
    assert "users" in seed["tables"]
    assert "SECRET_KEY" not in gh.decrypt("PERFO_ENV")
    wf = gh.files[cloud.WORKFLOW_PATH]
    assert "levelupstudioPL/xkom-campaign-profitability" in wf and "gh release upload data" in wf


def test_setup_refuses_public_repo(client, monkeypatch):
    from app.db import SessionLocal
    monkeypatch.setattr(cloud, "google_token_text", lambda: "{}")
    gh = _GH(private=False)
    with SessionLocal() as db, pytest.raises(RuntimeError, match="publiczne"):
        cloud.setup(db, "o/cloud", "tok", session=gh)
    assert not gh.secrets and not gh.files


def test_state_roundtrip_only_into_empty_db(client):
    from app.db import SessionLocal
    with SessionLocal() as db:
        data = cloud.export_state(db)
        assert cloud.import_state(db, data) == {"skipped": "baza ma już użytkowników"}
