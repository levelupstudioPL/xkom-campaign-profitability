"""P2-2: sekrety w magazynie systemowym — migracja z .env i pliku tokenu, zapis z ustawień, odczyt tokenu."""
import json

import keyring
import pytest
from conftest import login
from keyring.backend import KeyringBackend

from app import secret_store
from app.config import settings


class MemKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.d = {}

    def get_password(self, service, username):
        return self.d.get((service, username))

    def set_password(self, service, username, password):
        self.d[(service, username)] = password

    def delete_password(self, service, username):
        self.d.pop((service, username), None)


@pytest.fixture
def mem(monkeypatch):
    kr = MemKeyring()
    old = keyring.get_keyring()
    keyring.set_keyring(kr)
    monkeypatch.setenv("PERFO_KEYRING", "1")
    monkeypatch.setattr(secret_store, "_backend_ok", None)
    yield kr
    keyring.set_keyring(old)
    secret_store._backend_ok = None


def test_migration_from_env_and_token_file(mem, monkeypatch):
    env = settings.data_dir / ".env"
    env.write_text("ANTHROPIC_API_KEY=sk-ant-test\nWEB_URL=https://x\n", encoding="utf-8")
    tok = settings.data_dir / "google_token.json"
    tok.write_text(json.dumps({"refresh_token": "r1", "email": "a@b.pl"}), encoding="utf-8")
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-test")
    secret_store.load_into(settings)
    assert mem.d[("PerfoDaily", "ANTHROPIC_API_KEY")] == "sk-ant-test"
    assert "ANTHROPIC_API_KEY" not in env.read_text(encoding="utf-8") and "WEB_URL" in env.read_text(encoding="utf-8")
    assert not tok.exists() and json.loads(mem.d[("PerfoDaily", "GOOGLE_TOKEN_JSON")])["refresh_token"] == "r1"
    from app.connectors import google_auth
    assert google_auth.refresh_token_value() == "r1" and settings.google_token_present
    google_auth.disconnect()
    assert ("PerfoDaily", "GOOGLE_TOKEN_JSON") not in mem.d


def test_settings_save_goes_to_store(mem, client):
    h = login(client)
    r = client.patch("/api/google/settings", headers=h, json={"smtp_password": "tajne123", "smtp_host": "smtp.example.com"})
    assert r.status_code == 200, r.text
    env = (settings.data_dir / ".env").read_text(encoding="utf-8")
    assert "tajne123" not in env and "SMTP_HOST=smtp.example.com" in env
    assert mem.d[("PerfoDaily", "SMTP_PASSWORD")] == "tajne123"
    assert r.json()["secrets_storage"] != "" and settings.smtp_password == "tajne123"
    client.patch("/api/google/settings", headers=h, json={"smtp_password": "", "smtp_host": ""})


def test_disabled_falls_back_to_env(monkeypatch):
    monkeypatch.setenv("PERFO_KEYRING", "0")
    assert secret_store.enabled() is False and secret_store.put("X", "y") is False
    assert "plik .env" in secret_store.storage_name()
