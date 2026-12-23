"""Wersja bez serwera: poranny cykl w GitHub Actions w PRYWATNYM repo (np. levelupstudioPL/perfo-daily-cloud).

Kod aplikacji jest w publicznym repo i jest pobierany przy każdym przebiegu; dane i logi zostają w prywatnym:
- sekrety repo: PERFO_ENV (ustawienia + klucze), GOOGLE_TOKEN_JSON, PERFO_STATE_SEED (użytkownicy, konta,
  kalibracja, lista mailingowa — wczytywane tylko do pustej bazy),
- baza (SQLite, skompresowana zstd) jako plik wydania „data" tego repo, podmieniany po każdym przebiegu.

`setup()` robi wszystko z działającego serwera lokalnego: sprawdza, że repo jest prywatne, zapisuje zaszyfrowane
sekrety, workflow i README, a potem uruchamia pierwszy przebieg (90 dni historii).
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import time
from pathlib import Path

import requests
from sqlalchemy import Date, DateTime, select
from sqlalchemy.orm import Session

from . import __version__
from .config import settings

log = logging.getLogger("perfo.cloud")
API = "https://api.github.com"
WORKFLOW_PATH = ".github/workflows/perfo-cycle.yml"
CODE_REPO = "levelupstudioPL/xkom-campaign-profitability"
SEED_TABLES = ("users", "accounts", "rule_overrides", "rule_mutes", "mail_recipients")

# Ustawienia, których nie przenosimy: zależne od komputera albo ustawiane przez sam przebieg w chmurze.
_SKIP = {"app_name", "env", "debug", "host", "port", "database_url", "secret_key", "data_dir", "imports_dir",
         "rules_catalog", "accounts_config", "frontend_dist", "open_browser", "backup_copy_dir", "auto_update",
         "cloud", "cloud_repo", "cloud_token", "cors_origins", "trusted_origins", "cookie_secure",
         "google_ads_json_key_file", "google_application_credentials"}

WORKFLOW = r"""# Perfo Daily — poranny cykl bez serwera (plik zapisany przez aplikację: Ustawienia → Chmura)
name: Perfo Daily — cykl

on:
  schedule:
    - cron: "40 4 * * *"     # 4:40 UTC = 5:40 zimą / 6:40 latem; GitHub bywa opóźniony do ~1 h, gotowe przed 8:00
  workflow_dispatch:
    inputs:
      days:
        description: "Ile dni pobrać (puste = standardowo, 90 = pełna historia)"
        required: false
        default: ""

concurrency:
  group: perfo-cycle
  cancel-in-progress: false

permissions:
  contents: write

jobs:
  cycle:
    runs-on: ubuntu-latest
    timeout-minutes: 150
    env:
      CLOUD: "true"
      ENV: "dev"
      OPEN_BROWSER: "false"
      AUTO_UPDATE: "false"
      PERFO_DATA_DIR: ${{ github.workspace }}/data
      TZ: Europe/Warsaw
      GH_TOKEN: ${{ github.token }}
    steps:
      - name: Kod aplikacji (publiczne repo)
        uses: actions/checkout@v4
        with:
          repository: __CODE_REPO__
          path: code
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip
          cache-dependency-path: code/perfo-daily/backend/requirements.txt
      - name: Zależności
        run: pip install -q -r code/perfo-daily/backend/requirements.txt
      - name: Dane z poprzedniego przebiegu
        run: |
          mkdir -p data
          if gh release download data -R "$GITHUB_REPOSITORY" -p perfo.db.zst -D data 2>/dev/null; then
            zstd -d -q --rm data/perfo.db.zst -o data/perfo.db && ls -la data
          else
            echo "Pierwszy przebieg — pusta baza"
          fi
      - name: Ustawienia i token Google
        env:
          PERFO_ENV: ${{ secrets.PERFO_ENV }}
          GOOGLE_TOKEN_JSON: ${{ secrets.GOOGLE_TOKEN_JSON }}
          PERFO_STATE_SEED: ${{ secrets.PERFO_STATE_SEED }}
        run: |
          umask 077
          printf '%s\n' "$PERFO_ENV" > data/.env
          printf '%s' "$GOOGLE_TOKEN_JSON" > data/google_token.json
          printf '%s' "$PERFO_STATE_SEED" > data/state_seed.json
      - name: Cykl (pobranie, przeliczenie, weryfikacja, raport)
        working-directory: code/perfo-daily/backend
        env:
          DAYS: ${{ github.event.inputs.days }}
        run: |
          python -m app.cli seed-state --file "$PERFO_DATA_DIR/state_seed.json"
          if [ -n "$DAYS" ]; then python -m app.cli sync --days "$DAYS"; fi
          python server.py --run-daily
          python -m app.cli prune-raw --keep-days 120
      - name: Log przebiegu
        if: always()
        run: tail -n 80 data/server.log || true
      - name: Zapis danych
        if: always()
        run: |
          rm -f data/google_token.json data/.env data/state_seed.json
          [ -f data/perfo.db ] || exit 0
          python - <<'PY'
          import sqlite3; c = sqlite3.connect("data/perfo.db"); c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); c.close()
          PY
          zstd -q -T0 -12 data/perfo.db -o perfo.db.zst
          ls -la perfo.db.zst
          gh release view data -R "$GITHUB_REPOSITORY" >/dev/null 2>&1 || \
            gh release create data -R "$GITHUB_REPOSITORY" --title "Dane Perfo Daily" --notes "Baza po ostatnim przebiegu (nie usuwać)." --prerelease
          gh release upload data perfo.db.zst -R "$GITHUB_REPOSITORY" --clobber
""".replace("__CODE_REPO__", CODE_REPO)

README = """# Perfo Daily — chmura (prywatne)

Repo zarządzane przez aplikację Perfo Daily (Ustawienia → Chmura). Poranny cykl działa tu w GitHub Actions:
pobiera dane z Google Ads / GA4, przelicza listy, weryfikuje poprawki i wysyła raport.

- **Nie upubliczniaj tego repo** — logi przebiegów i wydanie „data" zawierają dane kont.
- Ręczne uruchomienie: zakładka *Actions* → *Perfo Daily — cykl* → *Run workflow* (pole *days*: 90 = pełna historia).
- Sekrety (PERFO_ENV, GOOGLE_TOKEN_JSON, PERFO_STATE_SEED) ustawia aplikacja; zmiana ustawień = ponowne „Wyślij do chmury”.
"""


# ---------------------------------------------------------------- eksport ustawień i stanu

def env_text() -> str:
    """Ustawienia różne od domyślnych (z kluczami) w formacie .env dla przebiegu w chmurze."""
    from .config import Settings
    lines = [f"# Perfo Daily {__version__} — ustawienia z {dt.datetime.now():%Y-%m-%d %H:%M}"]
    for name, field in Settings.model_fields.items():
        if name in _SKIP:
            continue
        val = getattr(settings, name)
        if val == field.default or val in ("", None):
            continue
        if isinstance(val, bool):
            out = "true" if val else "false"
        elif isinstance(val, list | dict):
            out = json.dumps(val, ensure_ascii=False)
        else:
            out = str(val).replace("\n", " ")
        lines.append(f"{name.upper()}={out}")
    return "\n".join(lines) + "\n"


def _jsonable(v):
    if isinstance(v, dt.datetime | dt.date):
        return v.isoformat()
    return v


def export_state(db: Session) -> dict:
    from . import models  # noqa: F401 — rejestracja tabel
    from .db import Base
    out: dict = {"version": __version__, "exported_at": dt.datetime.now(dt.UTC).isoformat(), "tables": {}}
    for name in SEED_TABLES:
        t = Base.metadata.tables[name]
        out["tables"][name] = [{k: _jsonable(v) for k, v in row._mapping.items()} for row in db.execute(select(t))]
    return out


def import_state(db: Session, data: dict) -> dict:
    """Wczytuje stan tylko do pustej bazy (pierwszy przebieg) — nigdy nie nadpisuje danych z chmury."""
    from . import models  # noqa: F401 — rejestracja tabel
    from .db import Base
    from .models import User
    if db.scalar(select(User.id).limit(1)):
        return {"skipped": "baza ma już użytkowników"}
    counts = {}
    for name in SEED_TABLES:
        t = Base.metadata.tables[name]
        rows = []
        for r in (data.get("tables") or {}).get(name, []):
            row = {}
            for c in t.columns:
                if c.name not in r:
                    continue
                v = r[c.name]
                if v is not None and isinstance(c.type, DateTime):
                    v = dt.datetime.fromisoformat(v)
                elif v is not None and isinstance(c.type, Date):
                    v = dt.date.fromisoformat(v)
                row[c.name] = v
            rows.append(row)
        if rows:
            db.execute(t.delete())
            db.execute(t.insert(), rows)
        counts[name] = len(rows)
    db.commit()
    return counts


def google_token_text() -> str | None:
    from .connectors import google_auth
    data = google_auth._read_token()
    return json.dumps(data) if data else None


# ---------------------------------------------------------------- GitHub

class GitHub:
    def __init__(self, repo: str, token: str, session: requests.Session | None = None):
        self.repo, self.s = repo.strip().strip("/"), session or requests.Session()
        self.h = {"Authorization": f"Bearer {token.strip()}", "Accept": "application/vnd.github+json",
                  "X-GitHub-Api-Version": "2022-11-28", "User-Agent": f"perfo-daily/{__version__}"}

    def req(self, method: str, path: str, ok=(200, 201, 204), **kw):
        r = self.s.request(method, f"{API}/repos/{self.repo}{path}", headers=self.h, timeout=60, **kw)
        if r.status_code not in ok:
            raise RuntimeError(f"GitHub {method} {path or '/'}: {r.status_code} {r.text[:200]}")
        return r

    def check_private(self) -> dict:
        r = self.s.get(f"{API}/repos/{self.repo}", headers=self.h, timeout=30)
        if r.status_code == 404:
            raise RuntimeError(f"Nie widzę repo {self.repo} — sprawdź nazwę i czy token ma do niego dostęp")
        if r.status_code in (401, 403):
            raise RuntimeError("Token GitHub jest nieprawidłowy albo nie ma dostępu do tego repo")
        r.raise_for_status()
        j = r.json()
        if not j.get("private"):
            raise RuntimeError(f"Repo {self.repo} jest publiczne — dane kont mogą trafić tylko do prywatnego repo")
        return j

    def put_secret(self, name: str, value: str) -> None:
        from nacl import encoding, public
        key = self.req("GET", "/actions/secrets/public-key").json()
        box = public.SealedBox(public.PublicKey(key["key"].encode(), encoding.Base64Encoder()))
        enc = base64.b64encode(box.encrypt(value.encode("utf-8"))).decode()
        self.req("PUT", f"/actions/secrets/{name}", json={"encrypted_value": enc, "key_id": key["key_id"]})

    def put_file(self, path: str, content: str, message: str, branch: str) -> None:
        sha = None
        r = self.s.get(f"{API}/repos/{self.repo}/contents/{path}", headers=self.h, params={"ref": branch}, timeout=30)
        if r.status_code == 200:
            if base64.b64decode(r.json().get("content", "")).decode("utf-8", "replace") == content:
                return
            sha = r.json().get("sha")
        body = {"message": message, "content": base64.b64encode(content.encode()).decode(), "branch": branch}
        if sha:
            body["sha"] = sha
        self.req("PUT", f"/contents/{path}", json=body)

    def dispatch(self, branch: str, days: str = "") -> None:
        last = None
        for _ in range(6):   # świeżo zapisany workflow GitHub widzi po kilku sekundach
            try:
                self.req("POST", f"/actions/workflows/{Path(WORKFLOW_PATH).name}/dispatches",
                         json={"ref": branch, "inputs": {"days": days}})
                return
            except RuntimeError as e:
                last = e
                time.sleep(5)
        raise last  # type: ignore[misc]

    def last_runs(self, n: int = 5) -> list[dict]:
        j = self.req("GET", f"/actions/workflows/{Path(WORKFLOW_PATH).name}/runs", params={"per_page": n}).json()
        return [{"id": r["id"], "status": r["status"], "conclusion": r.get("conclusion"), "event": r["event"],
                 "started_at": r.get("run_started_at"), "updated_at": r.get("updated_at"), "url": r["html_url"]}
                for r in j.get("workflow_runs", [])]


def setup(db: Session, repo: str, token: str, *, first_days: str = "90", session: requests.Session | None = None) -> dict:
    gh = GitHub(repo, token, session)
    info = gh.check_private()
    tok = google_token_text()
    if not tok:
        raise RuntimeError("Najpierw połącz konto Google (Ustawienia → Google) — chmura używa tego samego połączenia")
    branch = info.get("default_branch") or "main"
    gh.put_file("README.md", README, "Perfo Daily: README", branch)          # pierwszy commit w pustym repo
    branch = gh.check_private().get("default_branch") or branch
    seed = json.dumps(export_state(db), ensure_ascii=False)
    if len(seed) > 45_000:
        raise RuntimeError("Za dużo danych stanu do przeniesienia sekretem (limit GitHub 48 KB)")
    gh.put_secret("PERFO_ENV", env_text())
    gh.put_secret("GOOGLE_TOKEN_JSON", tok)
    gh.put_secret("PERFO_STATE_SEED", seed)
    gh.put_file(WORKFLOW_PATH, WORKFLOW, f"Perfo Daily {__version__}: workflow cyklu", branch)
    started = False
    if first_days is not None:
        gh.dispatch(branch, first_days)
        started = True
    return {"repo": gh.repo, "branch": branch, "secrets": ["PERFO_ENV", "GOOGLE_TOKEN_JSON", "PERFO_STATE_SEED"],
            "workflow": WORKFLOW_PATH, "started": started,
            "actions_url": f"https://github.com/{gh.repo}/actions"}


def status(session: requests.Session | None = None) -> dict:
    if not (settings.cloud_repo and settings.cloud_token):
        return {"configured": False}
    try:
        runs = GitHub(settings.cloud_repo, settings.cloud_token, session).last_runs()
        return {"configured": True, "repo": settings.cloud_repo, "runs": runs,
                "actions_url": f"https://github.com/{settings.cloud_repo}/actions"}
    except Exception as e:  # noqa: BLE001
        return {"configured": True, "repo": settings.cloud_repo, "error": str(e)[:300]}


def remember(repo: str, token: str) -> None:
    """Zapamiętuje repo i token chmury (token: Menedżer poświadczeń, gdy dostępny; inaczej .env)."""
    from . import secret_store
    settings.cloud_repo, settings.cloud_token = repo.strip(), token.strip()
    env_path = settings.data_dir / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    lines = [ln for ln in lines if not ln.startswith(("CLOUD_REPO=", "CLOUD_TOKEN="))]
    lines.append(f"CLOUD_REPO={settings.cloud_repo}")
    if not secret_store.put("CLOUD_TOKEN", settings.cloud_token):
        lines.append(f"CLOUD_TOKEN={settings.cloud_token}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    secret_store.protect(env_path)
