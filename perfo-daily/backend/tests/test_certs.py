"""Plik certyfikatów: certifi + systemowe, zmienne środowiskowe dla requests/httpx/gRPC."""
import os

from app import certs


def test_bundle_contains_certifi_and_system(tmp_path, monkeypatch):
    for v in certs.ENV_VARS:
        monkeypatch.setenv(v, "x")   # rejestruje stan sprzed testu, żeby go przywrócić
        monkeypatch.delenv(v)
    fake = "-----BEGIN CERTIFICATE-----\nFIRMOWYCA\n-----END CERTIFICATE-----\n"
    monkeypatch.setattr(certs, "_system_pems", lambda: [fake, fake])
    path = certs.install_bundle(tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "FIRMOWYCA" in text and text.count("FIRMOWYCA") == 1
    assert text.count("BEGIN CERTIFICATE") > 100          # certifi też jest
    assert all(os.environ[v] == str(path) for v in certs.ENV_VARS)


def test_bundle_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("PERFO_SYSTEM_CERTS", "0")
    assert certs.install_bundle(tmp_path) is None
