"""Aktualizacje serwera: sprawdzanie najnowszego wydania w publicznym repo i (Windows) cicha instalacja.

Źródło: https://github.com/levelupstudioPL/performance-app-public/releases (tylko pliki instalacyjne, bez kodu).
Windows: pobranie PerfoDaily-Setup-<wersja>.exe → uruchomienie /VERYSILENT (Inno Setup zamyka serwer, podmienia
pliki i uruchamia go ponownie). macOS: pobranie DMG do ~/Downloads i otwarcie — podmiana ręczna (Gatekeeper).
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import subprocess
import sys
import threading

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from .. import __version__
from ..config import FROZEN, settings
from ..db import get_db
from ..deps import current_user, require_role
from ..models import User
from ..security import audit

router = APIRouter(prefix="/api/update", tags=["update"])
log = logging.getLogger("perfo.update")

RELEASES_API = "https://api.github.com/repos/levelupstudioPL/performance-app-public/releases/latest"
RELEASES_PAGE = "https://github.com/levelupstudioPL/performance-app-public/releases/latest"
_cache: dict = {"at": None, "data": None}
_state: dict = {"status": "idle", "detail": ""}   # idle | downloading | installing | error


def _ver_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


def _platform_asset(assets: list[dict]) -> dict | None:
    if sys.platform == "win32":
        pat = re.compile(r"^PerfoDaily-Setup-[\d.]+\.exe$")
    elif sys.platform == "darwin":
        import platform
        arch = "arm64" if platform.machine() == "arm64" else "x64"
        pat = re.compile(rf"^PerfoDaily-[\d.]+-mac-{arch}\.dmg$")
    else:
        return None
    return next((a for a in assets if pat.match(a.get("name", ""))), None)


def fetch_latest(force: bool = False) -> dict:
    now = dt.datetime.now(dt.UTC)
    if not force and _cache["at"] and now - _cache["at"] < dt.timedelta(hours=6) and _cache["data"]:
        return _cache["data"]
    import requests
    r = requests.get(RELEASES_API, headers={"Accept": "application/vnd.github+json", "User-Agent": "PerfoDaily"}, timeout=15)
    r.raise_for_status()
    rel = r.json()
    latest = (rel.get("tag_name") or "").replace("perfo-v", "")
    asset = _platform_asset(rel.get("assets", []))
    data = {"current": __version__, "latest": latest, "available": _ver_tuple(latest) > _ver_tuple(__version__),
            "page": rel.get("html_url") or RELEASES_PAGE, "notes": (rel.get("body") or "")[:2000],
            "asset": {"name": asset["name"], "url": asset["browser_download_url"], "size": asset.get("size")} if asset else None,
            "published_at": rel.get("published_at"), "checked_at": now.isoformat(timespec="seconds")}
    _cache.update({"at": now, "data": data})
    return data


@router.get("/check")
def check(force: bool = False, user: User = Depends(current_user)):
    try:
        data = fetch_latest(force)
    except Exception as e:
        return {"current": __version__, "latest": None, "available": False, "error": f"Nie udało się sprawdzić wydań: {e}", "page": RELEASES_PAGE}
    return {**data, "installed": FROZEN, "platform": sys.platform, "state": _state, "can_apply": FROZEN and sys.platform in ("win32", "darwin")}


@router.post("/apply")
def apply(request: Request, user: User = Depends(require_role("admin")), db: Session = Depends(get_db)):
    if not FROZEN:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Aktualizacja automatyczna działa tylko w wersji zainstalowanej")
    host = (request.client.host if request.client else "") or ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Aktualizację uruchamia się z komputera, na którym działa serwer")
    data = fetch_latest(True)
    if not data["available"] or not data["asset"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "Brak nowszej wersji dla tej platformy")
    if _state["status"] in ("downloading", "installing"):
        return {"state": _state}
    audit(db, request, user.id, "server_update_started", detail={"from": __version__, "to": data["latest"]})
    db.commit()
    threading.Thread(target=_download_and_run, args=(data["asset"],), daemon=True).start()
    return {"state": {"status": "downloading", "detail": data["asset"]["name"]}}


def self_update() -> str:
    """Nocna aktualizacja serwera (zadanie PerfoDaily-Update o 6:30, przed cyklem o 7:00).

    Windows: pobiera instalator i uruchamia go cicho w osobnym procesie (Inno zamyka serwer, podmienia pliki,
    uruchamia serwer ponownie); ten proces od razu się kończy. macOS: tylko informacja (bez podpisu Apple
    nie da się podmienić aplikacji bez udziału użytkownika).
    """
    if not settings.auto_update:
        return "Automatyczna aktualizacja wyłączona (AUTO_UPDATE=false)"
    if not FROZEN:
        return "Aktualizacja automatyczna działa tylko w wersji zainstalowanej"
    data = fetch_latest(True)
    if not data["available"]:
        return f"Aktualna wersja {__version__} — nic do zrobienia"
    if not data["asset"]:
        return f"Jest wersja {data['latest']}, ale brak pliku dla tej platformy"
    if sys.platform != "win32":
        return f"Jest wersja {data['latest']} — na macOS zainstaluj ją ręcznie z {data['page']}"
    _download_and_run(data["asset"])
    if _state["status"] == "error":
        raise RuntimeError(_state["detail"])
    return f"Instaluję {data['latest']} (było {__version__})"


def _download_and_run(asset: dict) -> None:
    import requests
    _state.update({"status": "downloading", "detail": asset["name"]})
    try:
        target = settings.data_dir / "updates"
        target.mkdir(parents=True, exist_ok=True)
        path = target / asset["name"]
        with requests.get(asset["url"], stream=True, timeout=60, headers={"User-Agent": "PerfoDaily"}) as r:
            r.raise_for_status()
            with open(path, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
        if asset.get("size") and path.stat().st_size != asset["size"]:
            raise RuntimeError("Pobrany plik ma inny rozmiar niż w wydaniu")
        _state.update({"status": "installing", "detail": asset["name"]})
        if sys.platform == "win32":
            # Inno Setup: cicho, zamyka serwer (InitializeSetup), podmienia pliki i uruchamia serwer ponownie (Check: WizardSilent)
            subprocess.Popen([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/UPDATE"],
                             close_fds=True, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        else:
            subprocess.Popen(["open", str(path)])
            _state.update({"status": "idle", "detail": "Obraz DMG otwarty — przeciągnij aplikacje do Applications i uruchom serwer ponownie"})
    except Exception as e:
        log.exception("aktualizacja")
        _state.update({"status": "error", "detail": str(e)})
