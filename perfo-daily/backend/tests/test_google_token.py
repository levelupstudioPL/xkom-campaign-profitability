"""Zapisany token dostępu (ważny 1 h) nie może być używany po czasie — GA4 zwracało 401 zamiast odświeżyć."""
from app.connectors import google_auth


def test_credentials_refresh_instead_of_reusing_stored_token(monkeypatch):
    monkeypatch.setattr(google_auth, "_read_token", lambda: {"refresh_token": "rt", "token": "stary", "scopes": ["a"]})
    monkeypatch.setattr(google_auth, "client_config", lambda: {"installed": {
        "client_id": "c", "client_secret": "s", "token_uri": "https://oauth2.googleapis.com/token"}})
    sent = {}

    class R:
        status = 200
        headers = {}
        data = b'{"access_token": "nowy", "expires_in": 3600}'

    def request(url, method="GET", body=None, headers=None, **kw):
        sent["body"] = body
        return R()

    creds = google_auth.credentials()
    assert not creds.valid
    headers = {}
    creds.before_request(request, "POST", "https://analyticsdata.googleapis.com/x", headers)
    assert headers["authorization"] == "Bearer nowy"
    assert b"refresh_token=rt" in sent["body"]
