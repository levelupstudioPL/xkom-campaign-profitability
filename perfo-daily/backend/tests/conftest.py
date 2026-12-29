import os
import tempfile

import pytest

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["PERFO_DATA_DIR"] = _tmp
os.environ["SECRET_KEY"] = "test-secret-key-for-pytest-only"
os.environ["ENV"] = "dev"
if os.environ.get("TEST_STATE_DATABASE_URL"):      # ten sam zestaw testów na wspólnej bazie Postgres
    os.environ["STATE_DATABASE_URL"] = os.environ["TEST_STATE_DATABASE_URL"]

from app.models import User  # noqa: E402
from app.security import hash_password  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402

ADMIN = {"email": "admin@test.pl", "password": "Admin12345678!"}
ORIGIN = {"Origin": "http://localhost:5173"}


@pytest.fixture(scope="session", autouse=True)
def _db():
    init_db()
    with SessionLocal() as db:
        if not db.query(User).filter_by(email=ADMIN["email"]).first():
            db.add(User(email=ADMIN["email"], name="Admin", password_hash=hash_password(ADMIN["password"]), role="admin"))
            db.add(User(email="spec@test.pl", name="Spec", password_hash=hash_password("Spec123456789"), role="specialist", accounts=["xkom"]))
            db.commit()
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def login(client, email=ADMIN["email"], password=ADMIN["password"]):
    r = client.post("/api/auth/login", json={"email": email, "password": password}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    csrf = r.json()["csrf_token"]
    return {**ORIGIN, "X-CSRF-Token": csrf}
